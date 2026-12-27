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

    db = SQLiteDB(":memory:")          # in-memory for tests/notebooks (each call gets a fresh, empty database)
    db = SQLiteDB("/path/to/app.db")   # persistent file

    with SQLiteDB("/path/to/app.db") as db:     # ":memory:" is fresh and empty on every call
        db.run_query("CREATE TABLE t (id INTEGER, val TEXT)")
        db.run_query("INSERT INTO t VALUES (1, 'hello')")
        df = db.run_query("SELECT * FROM t")
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, ForeignKeyInfo, QueryLimitExceeded, SelectResult, TableSchema


def _quote(name: str) -> str:
    """A SQLite identifier, double-quoted."""
    return '"' + name.replace('"', '""') + '"'


_PROGRESS_OPS = 1000      # SQLite VM instructions between two limit checks
_DISK_EVERY_S = 0.1       # free space is looked up at most this often


def temp_dir() -> str:
    """The folder SQLite writes temporary files to (sorts, temp b-trees): the first usable of $SQLITE_TMPDIR,
    $TMPDIR, /var/tmp, /usr/tmp, /tmp, ``.`` on Unix, as SQLite itself picks it."""
    if sys.platform == "win32":
        return tempfile.gettempdir()
    for d in (os.environ.get("SQLITE_TMPDIR"), os.environ.get("TMPDIR"), "/var/tmp", "/usr/tmp", "/tmp"):
        if d and os.path.isdir(d) and os.access(d, os.W_OK | os.X_OK):
            return d
    return "."


def _gib(n: float) -> str:
    return f"{n / 2**30:.1f} GiB"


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
                  in-memory database (destroyed when the call's connection closes).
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

    def run_select(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        max_rows: int,
        timeout_s: Optional[float] = None,
        min_free_bytes: Optional[int] = None,
    ) -> SelectResult:
        """Run a SELECT fetching at most *max_rows* rows (one more is read to set ``truncated``).

        A progress handler stops the query once it runs past *timeout_s* seconds, or once free space in
        :func:`temp_dir` falls below *min_free_bytes*; either raises :class:`QueryLimitExceeded`. Nothing is
        committed. Open the database with ``read_only=True`` to be sure the SQL cannot change it.
        """
        if max_rows < 0:
            raise ValueError("max_rows must be >= 0")
        tmp = temp_dir() if min_free_bytes is not None else None
        deadline = time.monotonic() + timeout_s if timeout_s is not None else None
        stopped: List[QueryLimitExceeded] = []
        next_disk = 0.0

        def over_limit() -> int:
            nonlocal next_disk
            now = time.monotonic()
            if deadline is not None and now > deadline:
                stopped.append(QueryLimitExceeded("timeout", f"query stopped after {timeout_s:g} s (its time limit)"))
                return 1
            if tmp is not None and now >= next_disk:
                next_disk = now + _DISK_EVERY_S
                free = shutil.disk_usage(tmp).free
                if free < min_free_bytes:
                    stopped.append(QueryLimitExceeded(
                        "disk",
                        f"query stopped: {_gib(free)} free in {tmp} (where SQLite writes temporary files), "
                        f"less than the {_gib(min_free_bytes)} it must leave free",
                    ))
                    return 1
            return 0

        if over_limit():
            raise stopped[0]
        with self._conn() as conn:
            conn.set_progress_handler(over_limit, _PROGRESS_OPS)
            cursor = conn.cursor()
            try:
                cursor.execute(sql, params or {})
                rows = cursor.fetchmany(max_rows + 1)
                cols = [d[0] for d in cursor.description] if cursor.description else []
            except sqlite3.OperationalError:
                if stopped:
                    raise stopped[0] from None
                raise
            finally:
                cursor.close()
                conn.set_progress_handler(None, 0)
        truncated = len(rows) > max_rows
        return SelectResult(rows=pd.DataFrame([tuple(r) for r in rows[:max_rows]], columns=cols), truncated=truncated)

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
