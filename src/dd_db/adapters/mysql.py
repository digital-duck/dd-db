"""
MySQL / MariaDB adapter for dd-db.

Requires: ``pip install dd-db[mysql]``  (PyMySQL)

Parameterised query style: ``%(name)s``

Example::

    from dd_db.adapters.mysql import MySQLDB

    with MySQLDB(host="localhost", database="shop", user="root", password="pw") as db:
        df = db.run_query("SELECT * FROM products WHERE price < %(max_price)s",
                          params={"max_price": 50})
        print(db.list_tables())
"""

from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, TableSchema


class MySQLDB(BaseDB):
    """
    MySQL / MariaDB adapter using PyMySQL.

    Args:
        host:     Database host (default ``"localhost"``).
        port:     Port (default ``3306``).
        database: Schema / database name.
        user:     Login user.
        password: Login password.
        charset:  Connection charset (default ``"utf8mb4"``).
        **kwargs: Extra kwargs forwarded to ``pymysql.connect()``.
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = 3306,
        database: str = "",
        user: str = "",
        password: str = "",
        charset: str = "utf8mb4",
        **kwargs: Any,
    ) -> None:
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self._password = password
        self.charset = charset
        self._extra = kwargs
        self._conn = None

    def connect(self) -> None:
        try:
            import pymysql
            import pymysql.cursors
        except ImportError:
            raise ImportError(
                "PyMySQL is required for MySQLDB. "
                "Install with: pip install dd-db[mysql]"
            )
        self._conn = pymysql.connect(
            host=self.host,
            port=self.port,
            database=self.database,
            user=self.user,
            password=self._password,
            charset=self.charset,
            cursorclass=pymysql.cursors.DictCursor,
            **self._extra,
        )

    def disconnect(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def _ensure_connected(self):
        if self._conn is None:
            self.connect()
        # Reconnect if the connection was dropped (e.g. MySQL wait_timeout)
        try:
            self._conn.ping(reconnect=True)
        except Exception:
            self.connect()
        return self._conn

    def run_query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> pd.DataFrame:
        conn = self._ensure_connected()
        with conn.cursor() as cur:
            cur.execute(sql, params or {})
            verb = sql.strip().upper().split()[0]
            if verb in ("SELECT", "WITH", "SHOW", "EXPLAIN"):
                rows = cur.fetchall()
                return pd.DataFrame(rows)
            else:
                conn.commit()
                return pd.DataFrame({"rows_affected": [cur.rowcount]})

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        db = schema or self.database
        conn = self._ensure_connected()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = %(db)s ORDER BY table_name",
                {"db": db},
            )
            return [r["table_name"] for r in cur.fetchall()]

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        db = schema or self.database
        conn = self._ensure_connected()
        sql = """
            SELECT column_name, column_type, is_nullable,
                   column_default, column_key
            FROM information_schema.columns
            WHERE table_schema = %(db)s AND table_name = %(tbl)s
            ORDER BY ordinal_position
        """
        with conn.cursor() as cur:
            cur.execute(sql, {"db": db, "tbl": table_name})
            rows = cur.fetchall()
        if not rows:
            raise ValueError(f"Table '{db}.{table_name}' not found.")
        columns = [
            ColumnInfo(
                name=r["column_name"],
                data_type=r["column_type"],
                nullable=(r["is_nullable"] == "YES"),
                default=r["column_default"],
                primary_key=(r["column_key"] == "PRI"),
            )
            for r in rows
        ]
        return TableSchema(table_name=table_name, schema_name=db, columns=columns)

    def test_connection(self) -> bool:
        try:
            conn = self._ensure_connected()
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
            return True
        except Exception:
            return False

    def connection_info(self) -> ConnectionInfo:
        return ConnectionInfo(
            adapter="MySQL",
            host=self.host,
            port=self.port,
            database=self.database,
            username=self.user,
        )
