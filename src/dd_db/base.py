"""
Abstract base class for all dd-db relational database adapters.

Design goals vs. vanna's SqlRunner:
- Synchronous-first (easier for notebooks, REPL, Data Copilot workflows)
- Richer metadata API: list_tables, get_schema, test_connection
- Context-manager support: `with SQLiteDB(...) as db:`
- Parameterized queries with explicit params dict
- Connection info summary (no secrets) for logging/debugging
"""

from __future__ import annotations

import os
import shutil
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional, Any

import pandas as pd

from .models import ColumnInfo, ConnectionInfo, QueryResult, SelectResult, TableSchema


class QueryLimitExceeded(RuntimeError):
    """A bounded query (:meth:`BaseDB.run_select`) was stopped by one of its limits.

    ``kind`` is ``"timeout"`` (it ran longer than ``timeout_s``) or ``"disk"`` (free space where the
    database writes its temporary files fell below ``min_free_bytes``).
    """

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class SelectResult:
    """What :meth:`BaseDB.run_select` returns: at most ``max_rows`` rows, and whether more were left unread."""
    rows: pd.DataFrame
    truncated: bool
    elapsed_ms: float


def free_bytes(path: str) -> int:
    """Free space, in bytes, on the file system holding *path* (its nearest existing folder).

    The same number ``df`` prints as "Avail": ``statvfs`` blocks available to an unprivileged user.
    """
    p = os.path.abspath(path)
    while not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return shutil.disk_usage(p).free


class BaseDB(ABC):
    """
    Abstract base class for all relational database adapters.

    Subclasses implement the five abstract methods; everything else
    (context manager, timed_query, etc.) is provided here.

    Minimal subclass example::

        class MyDB(BaseDB):
            def connect(self): ...
            def disconnect(self): ...
            def run_query(self, sql, params=None): ...
            def list_tables(self, schema=None): ...
            def get_schema(self, table_name, schema=None): ...
            def test_connection(self): ...
            def connection_info(self): ...
    """

    # ------------------------------------------------------------------ #
    # Abstract interface — subclasses must implement all of these          #
    # ------------------------------------------------------------------ #

    @abstractmethod
    def connect(self) -> None:
        """Open / initialise the database connection."""

    @abstractmethod
    def disconnect(self) -> None:
        """Close the database connection cleanly."""

    @abstractmethod
    def run_query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> pd.DataFrame:
        """
        Execute a SQL statement and return results as a DataFrame.

        For SELECT statements: returns the result rows.
        For DML (INSERT/UPDATE/DELETE): returns a single-row DataFrame
          with column ``rows_affected``.
        For DDL (CREATE/DROP/ALTER): returns an empty DataFrame.

        Args:
            sql:    SQL statement to execute.
            params: Optional parameter dict for parameterised queries.
                    Adapter implementations decide the placeholder style
                    (e.g. :name, %(name)s, ?) and document it in their
                    class docstring.

        Returns:
            pandas DataFrame.

        Raises:
            Exception: propagated from the underlying driver on failure.
        """

    @abstractmethod
    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        """
        Return a list of table names visible to the current user.

        Args:
            schema: Optional schema/database name filter.

        Returns:
            Sorted list of table names.
        """

    @abstractmethod
    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        """
        Introspect column metadata for *table_name*.

        Args:
            table_name: Unqualified table name.
            schema:     Optional schema/database name.

        Returns:
            TableSchema with column details.
        """

    @abstractmethod
    def test_connection(self) -> bool:
        """
        Run a lightweight probe query to verify the connection is alive.

        Returns:
            True if the connection is healthy, False otherwise.
        """

    @abstractmethod
    def connection_info(self) -> ConnectionInfo:
        """
        Return a human-readable summary of the connection (no passwords).
        """

    # ------------------------------------------------------------------ #
    # Concrete helpers — available to all subclasses / callers             #
    # ------------------------------------------------------------------ #

    def timed_query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> tuple[pd.DataFrame, QueryResult]:
        """
        Execute *sql* and return ``(DataFrame, QueryResult)`` with timing.

        Useful for benchmarking and EXPLAIN-style reporting.

        Example::

            df, meta = db.timed_query("SELECT * FROM orders LIMIT 100")
            print(f"{meta.rows_returned} rows in {meta.execution_time_ms:.1f} ms")
        """
        t0 = time.perf_counter()
        error: Optional[str] = None
        df = pd.DataFrame()
        try:
            df = self.run_query(sql, params)
        except Exception as exc:
            error = str(exc)
        elapsed_ms = (time.perf_counter() - t0) * 1000

        result = QueryResult(
            sql=sql,
            rows_returned=len(df),
            columns=list(df.columns),
            execution_time_ms=round(elapsed_ms, 2),
            error=error,
        )
        if error:
            raise RuntimeError(error)
        return df, result

    def run_select(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        max_rows: int,
        timeout_s: Optional[float] = None,
        min_free_bytes: Optional[int] = None,
    ) -> SelectResult:
        """
<<<<<<< HEAD
        Run a query that may be expensive (one written by a model, or by someone else) with limits.

        - at most ``max_rows`` rows are fetched; ``truncated`` says whether more were left unread,
          so a query returning millions of rows never fills memory;
        - the query is stopped after ``timeout_s`` seconds;
        - the query is stopped when free space where the database spills temporary files
          (sorts, materialised subqueries) falls below ``min_free_bytes``.

        A stopped query raises :class:`QueryLimitExceeded`. Adapters that cannot enforce the limits do not
        implement this method, so a caller never believes a query was bounded when it was not.
        """
        raise NotImplementedError(f"{type(self).__name__} does not support bounded queries (run_select) yet")
=======
        Run a SELECT under limits, for SQL you did not write (a model's, a user's).

        Returns at most *max_rows* rows (``truncated`` says whether there were more). An adapter that can stop
        a running query also honours *timeout_s* (seconds) and *min_free_bytes* (free space that must remain
        where the database writes temporary files), raising :class:`QueryLimitExceeded` when one is crossed.

        This default fetches the whole result through :meth:`run_query` and keeps the first *max_rows*, so it
        does not bound memory, and it refuses a time or disk limit rather than ignore it. SQLiteDB overrides it.
        """
        if max_rows < 0:
            raise ValueError("max_rows must be >= 0")
        if timeout_s is not None or min_free_bytes is not None:
            raise NotImplementedError(
                f"{type(self).__name__}.run_select cannot enforce timeout_s or min_free_bytes yet"
            )
        df = self.run_query(sql, params)
        return SelectResult(rows=df.head(max_rows).reset_index(drop=True), truncated=len(df) > max_rows)
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff

    def describe(self, table_name: str, schema: Optional[str] = None) -> pd.DataFrame:
        """
        Return the schema of *table_name* as a printable DataFrame.

        Convenience wrapper around :meth:`get_schema` for interactive use::

            db.describe("orders")
        """
        ts = self.get_schema(table_name, schema)
        rows = [
            {
                "column": c.name,
                "type": c.data_type,
                "nullable": c.nullable,
                "pk": c.primary_key,
                "default": c.default or "",
            }
            for c in ts.columns
        ]
        return pd.DataFrame(rows)

    def tables(self, schema: Optional[str] = None) -> pd.DataFrame:
        """
        Return :meth:`list_tables` as a single-column DataFrame.

        Handy for notebook display::

            db.tables()
        """
        names = self.list_tables(schema)
        return pd.DataFrame({"table_name": names})

    # ------------------------------------------------------------------ #
    # Context-manager support                                               #
    # ------------------------------------------------------------------ #

    def __enter__(self) -> "BaseDB":
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.disconnect()

    def __repr__(self) -> str:
        try:
            info = self.connection_info()
            return f"<{self.__class__.__name__} {info}>"
        except Exception:
            return f"<{self.__class__.__name__}>"
