"""
ClickHouse adapter for dd-db.

Requires: ``pip install dd-db[clickhouse]``  (clickhouse-connect)

ClickHouse is a columnar OLAP database — excellent for time-series and
analytical queries over large datasets.

Parameterised query style: named ``{name:Type}`` ClickHouse-style,
or pass ``params`` dict which is forwarded to clickhouse-connect.

Example::

    from dd_db.adapters.clickhouse import ClickHouseDB

    with ClickHouseDB(host="localhost", database="default") as db:
        df = db.run_query("SELECT toDate(event_time) AS day, count() AS cnt "
                          "FROM events GROUP BY day ORDER BY day DESC LIMIT 30")
        print(db.list_tables())
"""

from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, TableSchema


class ClickHouseDB(BaseDB):
    """
    ClickHouse adapter using clickhouse-connect.

    Args:
        host:     ClickHouse host (default ``"localhost"``).
        port:     HTTP/HTTPS port (default ``8123``).
        database: Default database (default ``"default"``).
        user:     Login user (default ``"default"``).
        password: Login password.
        secure:   Use HTTPS (default ``False``).
        **kwargs: Extra kwargs forwarded to ``clickhouse_connect.get_client()``.
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = 8123,
        database: str = "default",
        user: str = "default",
        password: str = "",
        secure: bool = False,
        **kwargs: Any,
    ) -> None:
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self._password = password
        self.secure = secure
        self._extra = kwargs
        self._client = None

    def connect(self) -> None:
        try:
            import clickhouse_connect
        except ImportError:
            raise ImportError(
                "clickhouse-connect is required for ClickHouseDB. "
                "Install with: pip install dd-db[clickhouse]"
            )
        self._client = clickhouse_connect.get_client(
            host=self.host,
            port=self.port,
            database=self.database,
            username=self.user,
            password=self._password,
            secure=self.secure,
            **self._extra,
        )

    def disconnect(self) -> None:
        if self._client:
            self._client.close()
            self._client = None

    def _ensure_connected(self):
        if self._client is None:
            self.connect()
        return self._client

    def run_query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> pd.DataFrame:
        client = self._ensure_connected()
        verb = sql.strip().upper().split()[0]
        if verb in ("SELECT", "WITH", "SHOW", "DESCRIBE", "EXPLAIN"):
            result = client.query_df(sql, parameters=params or {})
            return result
        else:
            client.command(sql, parameters=params or {})
            return pd.DataFrame({"rows_affected": [0]})

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        db = schema or self.database
        client = self._ensure_connected()
        result = client.query(
            "SELECT name FROM system.tables WHERE database = {db:String} ORDER BY name",
            parameters={"db": db},
        )
        return [r[0] for r in result.result_rows]

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        db = schema or self.database
        client = self._ensure_connected()
        result = client.query(
            "SELECT name, type, default_expression, is_in_primary_key "
            "FROM system.columns "
            "WHERE database = {db:String} AND table = {tbl:String} "
            "ORDER BY position",
            parameters={"db": db, "tbl": table_name},
        )
        rows = result.result_rows
        if not rows:
            raise ValueError(f"Table '{db}.{table_name}' not found.")
        columns = [
            ColumnInfo(
                name=r[0],
                data_type=r[1],
                nullable="Nullable" in r[1],
                default=r[2] or None,
                primary_key=bool(r[3]),
            )
            for r in rows
        ]
        return TableSchema(table_name=table_name, schema_name=db, columns=columns)

    def test_connection(self) -> bool:
        try:
            client = self._ensure_connected()
            client.query("SELECT 1")
            return True
        except Exception:
            return False

    def connection_info(self) -> ConnectionInfo:
        return ConnectionInfo(
            adapter="ClickHouse",
            host=self.host,
            port=self.port,
            database=self.database,
            username=self.user,
        )
