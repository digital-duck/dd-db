"""
Microsoft SQL Server adapter for dd-db.

Requires: ``pip install dd-db[mssql]``  (pyodbc)
Also requires the appropriate ODBC driver installed on the OS:
  - Linux: ``msodbcsql18`` from Microsoft
  - macOS: ``msodbcsql18`` via Homebrew
  - Windows: built-in

Parameterised query style: positional ``?``

Example::

    from dd_db.adapters.mssql import MSSQLDB

    db = MSSQLDB(
        server="myserver.database.windows.net",
        database="AdventureWorks",
        user="alice",
        password="secret",
        driver="ODBC Driver 18 for SQL Server",
    )
    with db:
        df = db.run_query("SELECT TOP 100 * FROM Sales.Orders")
        print(db.list_tables(schema="Sales"))
"""

from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, TableSchema


class MSSQLDB(BaseDB):
    """
    SQL Server adapter using pyodbc.

    Args:
        server:   Server hostname or DSN.
        database: Database name.
        user:     Login user (omit for Windows auth).
        password: Login password (omit for Windows auth).
        driver:   ODBC driver name (default ``"ODBC Driver 18 for SQL Server"``).
        port:     Port (default ``1433``).
        trusted_connection: Use Windows integrated auth (default ``False``).
        **kwargs: Extra connection-string key=value pairs.
    """

    def __init__(
        self,
        server: str,
        database: str,
        user: str = "",
        password: str = "",
        driver: str = "ODBC Driver 18 for SQL Server",
        port: int = 1433,
        trusted_connection: bool = False,
        **kwargs: Any,
    ) -> None:
        self.server = server
        self.database = database
        self.user = user
        self._password = password
        self.driver = driver
        self.port = port
        self.trusted_connection = trusted_connection
        self._extra = kwargs
        self._conn = None

    def _build_connection_string(self) -> str:
        parts = [
            f"DRIVER={{{self.driver}}}",
            f"SERVER={self.server},{self.port}",
            f"DATABASE={self.database}",
        ]
        if self.trusted_connection:
            parts.append("Trusted_Connection=yes")
        else:
            parts.extend([f"UID={self.user}", f"PWD={self._password}"])
        for k, v in self._extra.items():
            parts.append(f"{k}={v}")
        return ";".join(parts)

    def connect(self) -> None:
        try:
            import pyodbc
        except ImportError:
            raise ImportError(
                "pyodbc is required for MSSQLDB. "
                "Install with: pip install dd-db[mssql]"
            )
        conn_str = self._build_connection_string()
        self._conn = pyodbc.connect(conn_str, autocommit=False)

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
            # pyodbc uses positional ? placeholders; pass values as list
            param_values = list(params.values()) if params else []
            cursor.execute(sql, param_values)
            verb = sql.strip().upper().split()[0]
            if verb in ("SELECT", "WITH", "EXEC", "EXECUTE"):
                cols = [d[0] for d in cursor.description] if cursor.description else []
                rows = cursor.fetchall()
                return pd.DataFrame([list(r) for r in rows], columns=cols)
            else:
                conn.commit()
                return pd.DataFrame({"rows_affected": [cursor.rowcount]})
        finally:
            cursor.close()

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        sch_filter = f"AND TABLE_SCHEMA = '{schema}'" if schema else ""
        sql = f"""
            SELECT TABLE_SCHEMA + '.' + TABLE_NAME AS full_name
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_TYPE = 'BASE TABLE' {sch_filter}
            ORDER BY TABLE_SCHEMA, TABLE_NAME
        """
        conn = self._ensure_connected()
        cursor = conn.cursor()
        cursor.execute(sql)
        result = [r[0] for r in cursor.fetchall()]
        cursor.close()
        return result

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        sch = schema or "dbo"
        # Strip schema prefix if included in table_name
        if "." in table_name:
            sch, table_name = table_name.split(".", 1)
        sql = """
            SELECT c.COLUMN_NAME, c.DATA_TYPE, c.IS_NULLABLE, c.COLUMN_DEFAULT,
                   CASE WHEN pk.COLUMN_NAME IS NOT NULL THEN 1 ELSE 0 END AS is_pk
            FROM INFORMATION_SCHEMA.COLUMNS c
            LEFT JOIN (
                SELECT ku.COLUMN_NAME
                FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
                JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE ku
                  ON tc.CONSTRAINT_NAME = ku.CONSTRAINT_NAME
                WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
                  AND tc.TABLE_SCHEMA = ? AND tc.TABLE_NAME = ?
            ) pk ON c.COLUMN_NAME = pk.COLUMN_NAME
            WHERE c.TABLE_SCHEMA = ? AND c.TABLE_NAME = ?
            ORDER BY c.ORDINAL_POSITION
        """
        conn = self._ensure_connected()
        cursor = conn.cursor()
        cursor.execute(sql, [sch, table_name, sch, table_name])
        rows = cursor.fetchall()
        cursor.close()
        if not rows:
            raise ValueError(f"Table '{sch}.{table_name}' not found.")
        columns = [
            ColumnInfo(
                name=r[0],
                data_type=r[1],
                nullable=(r[2] == "YES"),
                default=r[3],
                primary_key=bool(r[4]),
            )
            for r in rows
        ]
        return TableSchema(table_name=table_name, schema_name=sch, columns=columns)

    def test_connection(self) -> bool:
        try:
            conn = self._ensure_connected()
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.close()
            return True
        except Exception:
            return False

    def connection_info(self) -> ConnectionInfo:
        return ConnectionInfo(
            adapter="MSSQL",
            host=self.server,
            port=self.port,
            database=self.database,
            username=self.user,
        )
