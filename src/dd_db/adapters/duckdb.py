"""
DuckDB adapter for dd-db.

Requires: ``pip install dd-db[duckdb]``

DuckDB is an in-process analytical database — excellent for local analytics,
reading Parquet/CSV files, and testing without a server.

Parameterised query style: positional ``?`` or named ``$name``

Example::

    from dd_db.adapters.duckdb import DuckDB

    # In-memory (default) — great for notebooks and quick analysis
    with DuckDB() as db:
        db.run_query("CREATE TABLE sales AS SELECT * FROM 'sales.parquet'")
        df = db.run_query("SELECT region, SUM(amount) FROM sales GROUP BY 1")

    # Persistent file
    db = DuckDB("/path/to/analytics.duckdb")
"""

import os
import shutil
import threading
import time
from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, QueryLimitExceeded, SelectResult, TableSchema


def _existing_dir(path: str) -> str:
    """*path*, or its nearest existing parent folder (a DuckDB temp_directory may not exist yet)."""
    p = os.path.abspath(path)
    while not os.path.exists(p) and os.path.dirname(p) != p:
        p = os.path.dirname(p)
    return p


class DuckDB(BaseDB):
    """
    DuckDB adapter.

    Args:
        database: Path to a ``.duckdb`` file, or ``":memory:"`` (default).
        read_only: Open in read-only mode (default ``False``).
    """

    def __init__(
        self,
        database: str = ":memory:",
        read_only: bool = False,
    ) -> None:
        self.database = database
        self.read_only = read_only
        self._conn = None

    def connect(self) -> None:
        try:
            import duckdb
        except ImportError:
            raise ImportError(
                "duckdb is required for DuckDB. "
                "Install with: pip install dd-db[duckdb]"
            )
        self._conn = duckdb.connect(database=self.database, read_only=self.read_only)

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
        # DuckDB: pass dict directly for $name style; no params → no second arg
        if params:
            result = conn.execute(sql, params)
        else:
            result = conn.execute(sql)
        verb = sql.strip().upper().split()[0]
        if verb in ("SELECT", "WITH", "SHOW", "DESCRIBE", "EXPLAIN", "PRAGMA"):
            return result.df()
        else:
            # DuckDB returns affected-row count as fetchall() → [(n,)]
            # (.rowcount is always -1 in DuckDB Python ≤ 1.x)
            fetched = result.fetchall()
            affected = fetched[0][0] if fetched else 0
            return pd.DataFrame({"rows_affected": [affected]})

    def run_select(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        max_rows: int,
        timeout_s: Optional[float] = None,
        min_free_bytes: Optional[int] = None,
    ) -> SelectResult:
        """A query with limits (see :meth:`BaseDB.run_select`). The query is wrapped in ``LIMIT max_rows + 1``, so DuckDB
        never materialises more; a watchdog thread interrupts it on a timeout or when free space in DuckDB's
        ``temp_directory`` runs low. *sql* must be a single query (SELECT or WITH ... SELECT)."""
        conn = self._ensure_connected()
        max_rows = max(0, int(max_rows))
        temp_dir = conn.execute("SELECT current_setting('temp_directory')").fetchone()[0] or "."

        def low_disk() -> Optional[str]:
            if min_free_bytes is None:
                return None
            free = shutil.disk_usage(_existing_dir(temp_dir)).free
            if free < min_free_bytes:
                return (f"query stopped: only {free / 2**30:.2f} GiB free in {temp_dir}, where DuckDB writes temporary "
                        f"files (the limit is {min_free_bytes / 2**30:.2f} GiB)")
            return None

        why = low_disk()
        if why:
            raise QueryLimitExceeded("disk", why)
        stop: Dict[str, Any] = {"kind": None, "why": ""}
        done = threading.Event()
        t0 = time.monotonic()

        def watchdog() -> None:
            while not done.wait(0.1):
                if timeout_s is not None and time.monotonic() - t0 > timeout_s:
                    stop.update(kind="timeout", why=f"query stopped after {timeout_s:g} s (its time limit)")
                elif (msg := low_disk()):
                    stop.update(kind="disk", why=msg)
                else:
                    continue
                conn.interrupt()
                return

        watcher = threading.Thread(target=watchdog, daemon=True)
        watcher.start()
        bounded = f"SELECT * FROM ({sql.strip().rstrip(';')}) AS dd_db_bounded LIMIT {max_rows + 1}"
        try:
            df = (conn.execute(bounded, params) if params else conn.execute(bounded)).df()
        except Exception:
            if stop["kind"]:
                raise QueryLimitExceeded(stop["kind"], stop["why"]) from None
            raise
        finally:
            done.set()
            watcher.join()
        truncated = len(df) > max_rows
        return SelectResult(rows=df.head(max_rows), truncated=truncated)

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        conn = self._ensure_connected()
        rows = conn.execute("SHOW TABLES").fetchall()
        return sorted(r[0] for r in rows)

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        conn = self._ensure_connected()
        rows = conn.execute(f"DESCRIBE {table_name}").fetchall()
        if not rows:
            raise ValueError(f"Table '{table_name}' not found.")
        # DESCRIBE returns: column_name, column_type, null, key, default, extra
        columns = [
            ColumnInfo(
                name=r[0],
                data_type=r[1],
                nullable=(r[2] == "YES"),
                primary_key=(r[3] == "PRI" if r[3] else False),
                default=str(r[4]) if r[4] is not None else None,
            )
            for r in rows
        ]
        # Row count via COUNT(*)
        try:
            count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
            row_count = count[0] if count else None
        except Exception:
            row_count = None

        return TableSchema(
            table_name=table_name,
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
            adapter="DuckDB",
            database=self.database,
        )
