"""
SQLite adapter for dd-db.

No extra dependencies — uses Python's stdlib sqlite3.

Uses **per-call connections** (open → execute → close) following the
data-copilot ``DBConn`` pattern.  This is inherently thread-safe because
no connection object is ever shared across threads.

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
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, ForeignKeyInfo, TableSchema


def _quote(name: str) -> str:
    """A SQLite identifier, double-quoted."""
    return '"' + name.replace('"', '""') + '"'


class _SQLiteConn:
    """Context manager that creates a fresh SQLite connection per use.

    Each ``with`` block gets its own connection, avoiding the
    thread-affinity errors that occur when a persistent connection is
    shared across worker threads (e.g. in Streamlit).
    """

    def __init__(self, database: str, timeout: float, read_only: bool = False) -> None:
        self.database = database
        self.timeout = timeout
        self.read_only = read_only
        self.conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> sqlite3.Connection:
        if self.read_only and self.database != ":memory:":
            # mode=ro: the file is opened read-only (and must exist); query_only refuses writes on top of that
            uri = Path(self.database).resolve().as_uri() + "?mode=ro"
            self.conn = sqlite3.connect(uri, timeout=self.timeout, uri=True)
        else:
            self.conn = sqlite3.connect(self.database, timeout=self.timeout)
        if self.read_only:
            self.conn.execute("PRAGMA query_only = ON")
        self.conn.row_factory = sqlite3.Row
        return self.conn

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self.conn:
            self.conn.close()
            self.conn = None


class SQLiteDB(BaseDB):
    """
    SQLite adapter with per-call connections.

    Every public method opens and closes its own ``sqlite3.Connection``,
    so instances are safe to share across threads and safe to cache with
    ``@st.cache_resource`` in Streamlit.

    Args:
        database: Path to the ``.db`` file, or ``":memory:"`` for an
                  in-memory database (destroyed when the connection closes).
        timeout:  Busy-timeout in seconds (default 5).
        read_only: Open the file read-only (``mode=ro``) with ``PRAGMA query_only``,
                  so no statement can change it (default ``False``). The file must exist.
    """

    def __init__(self, database: str = ":memory:", timeout: float = 5.0, read_only: bool = False) -> None:
        self.database = database
        self.timeout = timeout
        self.read_only = read_only

    # ------------------------------------------------------------------ #
    # Internal helper                                                       #
    # ------------------------------------------------------------------ #

    def _conn(self) -> _SQLiteConn:
        """Return a context manager for a fresh connection."""
        return _SQLiteConn(self.database, self.timeout, self.read_only)

    # ------------------------------------------------------------------ #
    # BaseDB interface                                                      #
    # ------------------------------------------------------------------ #

    def connect(self) -> None:
        # No-op: connections are created per call.
        pass

    def disconnect(self) -> None:
        # No-op: nothing to close (connections close after each call).
        pass

    def run_query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> pd.DataFrame:
        with self._conn() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(sql, params or {})
                verb = sql.strip().upper().split()[0]
                if verb in ("SELECT", "WITH", "PRAGMA"):
                    rows = cursor.fetchall()
                    if not rows:
                        cols = [d[0] for d in cursor.description] if cursor.description else []
                        return pd.DataFrame(columns=cols)
                    return pd.DataFrame([dict(r) for r in rows])
                else:
                    conn.commit()
                    return pd.DataFrame({"rows_affected": [cursor.rowcount]})
            finally:
                cursor.close()

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        with self._conn() as conn:
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
            return [row[0] for row in cursor.fetchall()]

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        with self._conn() as conn:
            cursor = conn.execute(f"PRAGMA table_info({_quote(table_name)})")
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
            try:
                count_row = conn.execute(
                    f"SELECT COUNT(*) FROM {_quote(table_name)}"
                ).fetchone()
                row_count = count_row[0] if count_row else None
            except Exception:
                row_count = None
            grouped: Dict[int, list] = {}
            for r in conn.execute(f"PRAGMA foreign_key_list({_quote(table_name)})").fetchall():
                grouped.setdefault(r["id"], []).append(r)
            foreign_keys = []
            for rows_ in grouped.values():
                rows_.sort(key=lambda r: r["seq"])
                refs = [r["to"] for r in rows_]
                foreign_keys.append(ForeignKeyInfo(
                    columns=[r["from"] for r in rows_],
                    ref_table=rows_[0]["table"],
                    ref_columns=[] if any(c is None for c in refs) else refs,
                ))

        return TableSchema(
            table_name=table_name,
            schema_name=None,
            columns=columns,
            row_count=row_count,
            foreign_keys=foreign_keys,
        )

    def test_connection(self) -> bool:
        try:
            with self._conn() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def connection_info(self) -> ConnectionInfo:
        return ConnectionInfo(
            adapter="SQLite",
            database=self.database,
            extra={"read_only": True} if self.read_only else {},
        )
