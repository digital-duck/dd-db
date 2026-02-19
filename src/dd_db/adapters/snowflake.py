"""
Snowflake adapter for dd-db.

Requires: ``pip install dd-db[snowflake]``

Parameterised query style: ``%(name)s`` (pyformat) or positional ``%s``

Example::

    from dd_db.adapters.snowflake import SnowflakeDB

    db = SnowflakeDB(
        account="xy12345.us-east-1",
        user="alice",
        password="secret",
        database="ANALYTICS",
        schema="PUBLIC",
        warehouse="COMPUTE_WH",
    )
    with db:
        df = db.run_query("SELECT * FROM ORDERS LIMIT 1000")
"""

from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, TableSchema


class SnowflakeDB(BaseDB):
    """
    Snowflake adapter using snowflake-connector-python.

    Args:
        account:   Snowflake account identifier (e.g. ``"xy12345.us-east-1"``).
        user:      Login user.
        password:  Login password (omit if using key-pair auth).
        database:  Default database.
        schema:    Default schema (default ``"PUBLIC"``).
        warehouse: Virtual warehouse to use.
        role:      Optional role to adopt on connect.
        private_key_path: Path to private key file (for key-pair auth).
        **kwargs:  Extra kwargs forwarded to ``snowflake.connector.connect()``.
    """

    def __init__(
        self,
        account: str,
        user: str,
        password: str = "",
        database: str = "",
        schema: str = "PUBLIC",
        warehouse: str = "",
        role: str = "",
        private_key_path: str = "",
        **kwargs: Any,
    ) -> None:
        self.account = account
        self.user = user
        self._password = password
        self.database = database
        self.schema = schema
        self.warehouse = warehouse
        self.role = role
        self._private_key_path = private_key_path
        self._extra = kwargs
        self._conn = None

    def connect(self) -> None:
        try:
            import snowflake.connector
        except ImportError:
            raise ImportError(
                "snowflake-connector-python is required for SnowflakeDB. "
                "Install with: pip install dd-db[snowflake]"
            )
        kw: Dict[str, Any] = dict(
            account=self.account,
            user=self.user,
            database=self.database,
            schema=self.schema,
            **self._extra,
        )
        if self.warehouse:
            kw["warehouse"] = self.warehouse
        if self.role:
            kw["role"] = self.role
        if self._private_key_path:
            from cryptography.hazmat.backends import default_backend
            from cryptography.hazmat.primitives import serialization
            with open(self._private_key_path, "rb") as f:
                kw["private_key"] = serialization.load_pem_private_key(
                    f.read(), password=None, backend=default_backend()
                ).private_bytes(
                    serialization.Encoding.DER,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
        else:
            kw["password"] = self._password
        self._conn = snowflake.connector.connect(**kw)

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
        cur = conn.cursor()
        try:
            cur.execute(sql, params or {})
            verb = sql.strip().upper().split()[0]
            if verb in ("SELECT", "WITH", "SHOW", "EXPLAIN"):
                return cur.fetch_pandas_all()
            else:
                return pd.DataFrame({"rows_affected": [cur.rowcount]})
        finally:
            cur.close()

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        sch = schema or self.schema
        df = self.run_query(f"SHOW TABLES IN SCHEMA {self.database}.{sch}")
        if "name" in df.columns:
            return sorted(df["name"].tolist())
        return []

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        sch = schema or self.schema
        sql = f"""
            SELECT column_name, data_type, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema = '{sch.upper()}'
              AND table_name   = '{table_name.upper()}'
            ORDER BY ordinal_position
        """
        conn = self._ensure_connected()
        cur = conn.cursor()
        try:
            cur.execute(sql)
            rows = cur.fetchall()
        finally:
            cur.close()
        if not rows:
            raise ValueError(f"Table '{sch}.{table_name}' not found.")
        columns = [
            ColumnInfo(
                name=r[0],
                data_type=r[1],
                nullable=(r[2] == "YES"),
                default=r[3],
            )
            for r in rows
        ]
        return TableSchema(table_name=table_name, schema_name=sch, columns=columns)

    def test_connection(self) -> bool:
        try:
            conn = self._ensure_connected()
            cur = conn.cursor()
            cur.execute("SELECT CURRENT_TIMESTAMP")
            cur.close()
            return True
        except Exception:
            return False

    def connection_info(self) -> ConnectionInfo:
        return ConnectionInfo(
            adapter="Snowflake",
            host=self.account,
            database=self.database,
            username=self.user,
            extra={"schema": self.schema, "warehouse": self.warehouse},
        )
