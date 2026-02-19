"""
PostgreSQL adapter for dd-db.

Requires: ``pip install dd-db[postgres]``  (psycopg2-binary)

Parameterised query style: ``%(name)s``

Example::

    from dd_db.adapters.postgres import PostgresDB

    db = PostgresDB(
        host="localhost", port=5432,
        database="mydb", user="alice", password="secret"
    )
    with db:
        df = db.run_query("SELECT * FROM orders WHERE status = %(status)s",
                          params={"status": "open"})
        print(db.list_tables())
"""

from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, TableSchema


class PostgresDB(BaseDB):
    """
    PostgreSQL adapter using psycopg2.

    Args:
        host:     Database host (default ``"localhost"``).
        port:     Port (default ``5432``).
        database: Database name.
        user:     Login user.
        password: Login password.
        **kwargs: Any additional keyword args forwarded to ``psycopg2.connect()``.
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = 5432,
        database: str = "",
        user: str = "",
        password: str = "",
        **kwargs: Any,
    ) -> None:
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self._password = password
        self._extra = kwargs
        self._conn = None

    def connect(self) -> None:
        try:
            import psycopg2
        except ImportError:
            raise ImportError(
                "psycopg2-binary is required for PostgresDB. "
                "Install with: pip install dd-db[postgres]"
            )
        self._conn = psycopg2.connect(
            host=self.host,
            port=self.port,
            dbname=self.database,
            user=self.user,
            password=self._password,
            **self._extra,
        )

    def disconnect(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def _ensure_connected(self):
        if self._conn is None:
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
            if verb in ("SELECT", "WITH", "EXPLAIN"):
                rows = cur.fetchall()
                cols = [d.name for d in cur.description] if cur.description else []
                return pd.DataFrame(rows, columns=cols)
            else:
                conn.commit()
                return pd.DataFrame({"rows_affected": [cur.rowcount]})

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        schema_filter = schema or "public"
        sql = """
            SELECT tablename FROM pg_tables
            WHERE schemaname = %(schema)s
            ORDER BY tablename
        """
        conn = self._ensure_connected()
        with conn.cursor() as cur:
            cur.execute(sql, {"schema": schema_filter})
            return [r[0] for r in cur.fetchall()]

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        schema_name = schema or "public"
        sql = """
            SELECT
                column_name,
                data_type,
                is_nullable,
                column_default
            FROM information_schema.columns
            WHERE table_schema = %(schema)s
              AND table_name   = %(table)s
            ORDER BY ordinal_position
        """
        conn = self._ensure_connected()
        with conn.cursor() as cur:
            cur.execute(sql, {"schema": schema_name, "table": table_name})
            rows = cur.fetchall()
        if not rows:
            raise ValueError(f"Table '{schema_name}.{table_name}' not found.")

        # Identify primary key columns
        pk_sql = """
            SELECT kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.table_schema    = kcu.table_schema
            WHERE tc.constraint_type = 'PRIMARY KEY'
              AND tc.table_schema    = %(schema)s
              AND tc.table_name      = %(table)s
        """
        with conn.cursor() as cur:
            cur.execute(pk_sql, {"schema": schema_name, "table": table_name})
            pk_cols = {r[0] for r in cur.fetchall()}

        columns = [
            ColumnInfo(
                name=r[0],
                data_type=r[1],
                nullable=(r[2] == "YES"),
                default=r[3],
                primary_key=(r[0] in pk_cols),
            )
            for r in rows
        ]
        return TableSchema(
            table_name=table_name,
            schema_name=schema_name,
            columns=columns,
        )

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
            adapter="PostgreSQL",
            host=self.host,
            port=self.port,
            database=self.database,
            username=self.user,
        )
