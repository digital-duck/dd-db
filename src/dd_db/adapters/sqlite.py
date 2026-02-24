"""
SQLite adapter for dd-db.

No extra dependencies — uses Python's stdlib sqlite3.

Parameterised query style: named placeholders  ``':name'``
or positional ``'?'`` (both supported by sqlite3).

Example::

    from dd_db.adapters.sqlite import SQLiteDB

    db = SQLiteDB(":memory:")          # in-memory for tests/notebooks
    db = SQLiteDB("/path/to/app.db")   # persistent file

    with SQLiteDB(":memory:") as db:
        db.run_query("CREATE TABLE t (id INTEGER, val TEXT)")
        db.run_query("INSERT INTO t VALUES (1, 'hello')")
        df = db.run_query("SELECT * FROM t")
"""

import sqlite3
import time
from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, TableSchema


class SQLiteDB(BaseDB):
    """
    SQLite adapter.

    Args:
        database: Path to the ``.db`` file, or ``":memory:"`` for an
                  in-memory database (destroyed when the connection closes).
        timeout:  Busy-timeout in seconds (default 5).
    """

    def __init__(self, database: str = ":memory:", timeout: float = 5.0) -> None:
        self.database = database
        self.timeout = timeout
        self._conn: Optional[sqlite3.Connection] = None

    # ------------------------------------------------------------------ #
    # BaseDB interface                                                      #
    # ------------------------------------------------------------------ #

    def connect(self) -> None:
        self._conn = sqlite3.connect(
            self.database, timeout=self.timeout, check_same_thread=False
        )
        self._conn.row_factory = sqlite3.Row

    def disconnect(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def _ensure_connected(self) -> sqlite3.Connection:
        if self._conn is None:
            self.connect()
        return self._conn  # type: ignore[return-value]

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
            if verb == "SELECT" or verb == "WITH":
                rows = cursor.fetchall()
                if not rows:
                    # Preserve column names even for empty result sets
                    cols = [d[0] for d in cursor.description] if cursor.description else []
                    return pd.DataFrame(columns=cols)
                return pd.DataFrame([dict(r) for r in rows])
            else:
                conn.commit()
                return pd.DataFrame({"rows_affected": [cursor.rowcount]})
        finally:
            cursor.close()

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        conn = self._ensure_connected()
        sql = "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        cursor = conn.execute(sql)
        return [row[0] for row in cursor.fetchall()]

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        conn = self._ensure_connected()
        cursor = conn.execute(f"PRAGMA table_info({table_name})")
        rows = cursor.fetchall()
        if not rows:
            raise ValueError(f"Table '{table_name}' not found.")
        columns = [
            ColumnInfo(
                name=r["name"],
                data_type=r["type"] or "TEXT",
                nullable=not r["notnull"],
                default=r["dflt_value"],
                primary_key=bool(r["pk"]),
            )
            for r in rows
        ]
        # Try to get row count
        try:
            count_row = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
            row_count = count_row[0] if count_row else None
        except Exception:
            row_count = None

        return TableSchema(
            table_name=table_name,
            schema_name=None,
            columns=columns,
            row_count=row_count,
        )

    def test_connection(self) -> bool:
        try:
            conn = self._ensure_connected()
            conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def connection_info(self) -> ConnectionInfo:
        return ConnectionInfo(
            adapter="SQLite",
            database=self.database,
        )
