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

    db = SQLiteDB(":memory:")          # in-memory for tests/notebooks (kept until disconnect())
    db = SQLiteDB("/path/to/app.db")   # persistent file

    with SQLiteDB(":memory:") as db:
        db.run_query("CREATE TABLE t (id INTEGER, val TEXT)")
        db.run_query("INSERT INTO t VALUES (1, 'hello')")
        df = db.run_query("SELECT * FROM t")
"""

import os
<<<<<<< HEAD
=======
import shutil
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
import sqlite3
import sys
import tempfile
import time
<<<<<<< HEAD
import uuid
=======
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

<<<<<<< HEAD
from dd_db.base import BaseDB, QueryLimitExceeded, SelectResult, free_bytes
from dd_db.models import ColumnInfo, ConnectionInfo, ForeignKeyInfo, TableSchema


# How often (in SQLite virtual-machine instructions) the limits of run_select are checked, and how often (in seconds)
# the free disk space is read; a few thousand instructions take well under a millisecond.
_PROGRESS_STEPS = 10_000
_DISK_EVERY_S = 0.5


def sqlite_temp_dir() -> str:
    """The folder SQLite's unix VFS writes temporary files to: $SQLITE_TMPDIR, $TMPDIR, /var/tmp, /usr/tmp, /tmp, or '.'."""
    for cand in (os.environ.get("SQLITE_TMPDIR"), os.environ.get("TMPDIR"), "/var/tmp", "/usr/tmp", "/tmp"):
        if cand and os.path.isdir(cand) and os.access(cand, os.W_OK | os.X_OK):
            return cand
    return "."
=======
from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, ForeignKeyInfo, QueryLimitExceeded, SelectResult, TableSchema
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff


def _quote(name: str) -> str:
    """A SQLite identifier, double-quoted."""
    return '"' + name.replace('"', '""') + '"'


<<<<<<< HEAD
=======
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


>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
class _SQLiteConn:
    """Context manager that creates a fresh SQLite connection per use.

    Each ``with`` block gets its own connection, avoiding the
    thread-affinity errors that occur when a persistent connection is
    shared across worker threads (e.g. in Streamlit).
    """

<<<<<<< HEAD
    def __init__(self, database: str, timeout: float, read_only: bool = False, memory_uri: Optional[str] = None) -> None:
        self.database = database
        self.timeout = timeout
        self.read_only = read_only
        self.memory_uri = memory_uri
        self.conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> sqlite3.Connection:
        if self.memory_uri:
            # ":memory:" is one shared in-memory database per SQLiteDB, kept alive by its keeper connection
            self.conn = sqlite3.connect(self.memory_uri, timeout=self.timeout, uri=True, check_same_thread=False)
        elif self.read_only and self.database != ":memory:":
=======
    def __init__(self, database: str, timeout: float, read_only: bool = False) -> None:
        self.database = database
        self.timeout = timeout
        self.read_only = read_only
        self.conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> sqlite3.Connection:
        if self.read_only and self.database != ":memory:":
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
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
                  in-memory database. It is shared by every call of this instance
                  and destroyed by :meth:`disconnect` (or the end of a ``with`` block).
        timeout:  Busy-timeout in seconds (default 5).
        read_only: Open the file read-only (``mode=ro``) with ``PRAGMA query_only``,
                  so no statement can change it (default ``False``). The file must exist.
    """

    def __init__(self, database: str = ":memory:", timeout: float = 5.0, read_only: bool = False) -> None:
        self.database = database
        self.timeout = timeout
        self.read_only = read_only
<<<<<<< HEAD
        # ":memory:" only: the connection that keeps the in-memory database alive between calls (per-call connections
        # would each get a new, empty database), and the shared-cache URI the per-call connections open.
        self._conn: Optional[sqlite3.Connection] = None
        self._memory_uri: Optional[str] = None
=======
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff

    # ------------------------------------------------------------------ #
    # Internal helper                                                       #
    # ------------------------------------------------------------------ #

<<<<<<< HEAD
    def _connection(self) -> _SQLiteConn:
        """Return a context manager for a fresh connection."""
        if self.database == ":memory:" and self._conn is None:
            self.connect()
        return _SQLiteConn(self.database, self.timeout, self.read_only, self._memory_uri)
=======
    def _conn(self) -> _SQLiteConn:
        """Return a context manager for a fresh connection."""
        return _SQLiteConn(self.database, self.timeout, self.read_only)
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff

    # ------------------------------------------------------------------ #
    # BaseDB interface                                                      #
    # ------------------------------------------------------------------ #

    def connect(self) -> None:
<<<<<<< HEAD
        # A file needs nothing here: connections are created per call. ":memory:" opens its keeper connection.
        if self.database == ":memory:" and self._conn is None:
            self._memory_uri = f"file:dd_db_{uuid.uuid4().hex}?mode=memory&cache=shared"
            self._conn = sqlite3.connect(self._memory_uri, uri=True, check_same_thread=False)

    def disconnect(self) -> None:
        # A file: nothing to close. ":memory:": closing the keeper destroys the database.
        if self._conn is not None:
            self._conn.close()
            self._conn = None
            self._memory_uri = None
=======
        # No-op: connections are created per call.
        pass

    def disconnect(self) -> None:
        # No-op: nothing to close (connections close after each call).
        pass
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff

    def run_query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> pd.DataFrame:
<<<<<<< HEAD
        with self._connection() as conn:
=======
        with self._conn() as conn:
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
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
<<<<<<< HEAD
        """A query with limits (see :meth:`BaseDB.run_select`). SQLite checks them from inside the query, through a
        progress handler, so even a query that never returns a row (an endless recursive CTE under COUNT(*)) stops."""
        max_rows = max(0, int(max_rows))
        temp_dir = sqlite_temp_dir()

        def low_disk() -> Optional[str]:
            if min_free_bytes is None:
                return None
            free = free_bytes(temp_dir)
            if free < min_free_bytes:
                return (f"query stopped: only {free / 2**30:.2f} GiB free in {temp_dir}, where SQLite writes temporary "
                        f"files (the limit is {min_free_bytes / 2**30:.2f} GiB)")
            return None

        why = low_disk()
        if why:
            raise QueryLimitExceeded("disk", why)
        t0 = time.monotonic()
        stop: Dict[str, Any] = {"kind": None, "why": "", "disk_at": t0 + _DISK_EVERY_S}

        def guard() -> int:
            now = time.monotonic()
            if timeout_s is not None and now - t0 > timeout_s:
                stop.update(kind="timeout", why=f"query stopped after {timeout_s:g} s (its time limit)")
                return 1
            if min_free_bytes is not None and now >= stop["disk_at"]:
                stop["disk_at"] = now + _DISK_EVERY_S
                msg = low_disk()
                if msg:
                    stop.update(kind="disk", why=msg)
                    return 1
            return 0

        with self._connection() as conn:
            conn.set_progress_handler(guard, _PROGRESS_STEPS)
=======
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
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
            cursor = conn.cursor()
            try:
                cursor.execute(sql, params or {})
                rows = cursor.fetchmany(max_rows + 1)
                cols = [d[0] for d in cursor.description] if cursor.description else []
            except sqlite3.OperationalError:
<<<<<<< HEAD
                if stop["kind"]:
                    raise QueryLimitExceeded(stop["kind"], stop["why"]) from None
=======
                if stopped:
                    raise stopped[0] from None
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
                raise
            finally:
                cursor.close()
                conn.set_progress_handler(None, 0)
        truncated = len(rows) > max_rows
<<<<<<< HEAD
        rows = rows[:max_rows]
        df = pd.DataFrame([tuple(r) for r in rows], columns=cols) if rows else pd.DataFrame(columns=cols)
        return SelectResult(rows=df, truncated=truncated, elapsed_ms=round((time.monotonic() - t0) * 1000, 2))

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        with self._connection() as conn:
=======
        return SelectResult(rows=pd.DataFrame([tuple(r) for r in rows[:max_rows]], columns=cols), truncated=truncated)

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        with self._conn() as conn:
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
            return [row[0] for row in cursor.fetchall()]

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
<<<<<<< HEAD
        with self._connection() as conn:
=======
        with self._conn() as conn:
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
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
<<<<<<< HEAD
            with self._connection() as conn:
=======
            with self._conn() as conn:
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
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
