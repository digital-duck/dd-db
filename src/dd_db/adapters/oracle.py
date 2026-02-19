"""
Oracle Database adapter for dd-db.

Requires: ``pip install dd-db[oracle]``  (oracledb — thin mode, no Oracle Client needed)

Parameterised query style: named ``:name``

Example::

    from dd_db.adapters.oracle import OracleDB

    db = OracleDB(
        host="localhost", port=1521,
        service_name="ORCLPDB1",
        user="hr", password="hr_password",
    )
    with db:
        df = db.run_query("SELECT * FROM employees WHERE department_id = :dept",
                          params={"dept": 90})
        print(db.list_tables())
"""

from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, TableSchema


class OracleDB(BaseDB):
    """
    Oracle Database adapter using python-oracledb (thin mode — no Oracle Client needed).

    Args:
        host:         Oracle host.
        port:         Listener port (default ``1521``).
        service_name: Oracle service name (preferred over SID).
        sid:          Oracle SID (use service_name if possible).
        user:         Login user.
        password:     Login password.
        **kwargs:     Extra kwargs forwarded to ``oracledb.connect()``.
    """

    def __init__(
        self,
        host: str,
        port: int = 1521,
        service_name: str = "",
        sid: str = "",
        user: str = "",
        password: str = "",
        **kwargs: Any,
    ) -> None:
        self.host = host
        self.port = port
        self.service_name = service_name
        self.sid = sid
        self.user = user
        self._password = password
        self._extra = kwargs
        self._conn = None

    def connect(self) -> None:
        try:
            import oracledb
        except ImportError:
            raise ImportError(
                "oracledb is required for OracleDB. "
                "Install with: pip install dd-db[oracle]"
            )
        if self.service_name:
            dsn = oracledb.makedsn(self.host, self.port, service_name=self.service_name)
        elif self.sid:
            dsn = oracledb.makedsn(self.host, self.port, sid=self.sid)
        else:
            dsn = f"{self.host}:{self.port}"
        self._conn = oracledb.connect(
            user=self.user, password=self._password, dsn=dsn, **self._extra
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
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params or {})
            verb = sql.strip().upper().split()[0]
            if verb in ("SELECT", "WITH"):
                cols = [d[0].lower() for d in cursor.description] if cursor.description else []
                rows = cursor.fetchall()
                return pd.DataFrame(rows, columns=cols)
            else:
                conn.commit()
                return pd.DataFrame({"rows_affected": [cursor.rowcount]})
        finally:
            cursor.close()

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        if schema:
            sql = ("SELECT table_name FROM all_tables "
                   "WHERE owner = :owner ORDER BY table_name")
            params = {"owner": schema.upper()}
        else:
            sql = "SELECT table_name FROM user_tables ORDER BY table_name"
            params = {}
        conn = self._ensure_connected()
        cursor = conn.cursor()
        cursor.execute(sql, params)
        result = [r[0] for r in cursor.fetchall()]
        cursor.close()
        return result

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        owner = schema.upper() if schema else self.user.upper()
        sql = """
            SELECT c.column_name, c.data_type, c.nullable, c.data_default,
                   CASE WHEN pk.column_name IS NOT NULL THEN 1 ELSE 0 END AS is_pk
            FROM all_tab_columns c
            LEFT JOIN (
                SELECT cc.column_name
                FROM all_constraints con
                JOIN all_cons_columns cc
                  ON con.constraint_name = cc.constraint_name
                 AND con.owner = cc.owner
                WHERE con.constraint_type = 'P'
                  AND con.owner = :owner AND con.table_name = :tbl
            ) pk ON c.column_name = pk.column_name
            WHERE c.owner = :owner AND c.table_name = :tbl
            ORDER BY c.column_id
        """
        conn = self._ensure_connected()
        cursor = conn.cursor()
        cursor.execute(sql, {"owner": owner, "tbl": table_name.upper()})
        rows = cursor.fetchall()
        cursor.close()
        if not rows:
            raise ValueError(f"Table '{owner}.{table_name}' not found.")
        columns = [
            ColumnInfo(
                name=r[0].lower(),
                data_type=r[1],
                nullable=(r[2] == "Y"),
                default=str(r[3]).strip() if r[3] else None,
                primary_key=bool(r[4]),
            )
            for r in rows
        ]
        return TableSchema(table_name=table_name, schema_name=owner, columns=columns)

    def test_connection(self) -> bool:
        try:
            conn = self._ensure_connected()
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM DUAL")
            cursor.close()
            return True
        except Exception:
            return False

    def connection_info(self) -> ConnectionInfo:
        return ConnectionInfo(
            adapter="Oracle",
            host=self.host,
            port=self.port,
            database=self.service_name or self.sid,
            username=self.user,
        )
