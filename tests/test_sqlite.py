"""
Tests for SQLiteDB adapter — no external dependencies required.
Uses a temporary file-based database so state persists across per-call
connections (the adapter opens/closes a fresh connection per method call).
"""

import threading

import pytest
import pandas as pd

from dd_db import SQLiteDB, TableSchema, QueryResult


@pytest.fixture
def db(tmp_path):
    """File-based SQLite database for each test (auto-cleaned by pytest)."""
    db_file = str(tmp_path / "test.db")
    db = SQLiteDB(db_file)
    db.run_query("""
        CREATE TABLE employees (
            id      INTEGER PRIMARY KEY,
            name    TEXT NOT NULL,
            dept    TEXT,
            salary  REAL
        )
    """)
    db.run_query("INSERT INTO employees VALUES (1, 'Alice', 'Engineering', 95000)")
    db.run_query("INSERT INTO employees VALUES (2, 'Bob',   'Marketing',   72000)")
    db.run_query("INSERT INTO employees VALUES (3, 'Carol', 'Engineering', 105000)")
    yield db


# ------------------------------------------------------------------ #
# Basic connectivity                                                    #
# ------------------------------------------------------------------ #

def test_connection(db):
    assert db.test_connection() is True


def test_connection_info(db):
    info = db.connection_info()
    assert info.adapter == "SQLite"
    assert "test.db" in info.database


def test_repr(db):
    assert "SQLiteDB" in repr(db)


# ------------------------------------------------------------------ #
# run_query                                                             #
# ------------------------------------------------------------------ #

def test_select_returns_dataframe(db):
    df = db.run_query("SELECT * FROM employees")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 3
    assert "name" in df.columns


def test_select_with_params(db):
    df = db.run_query(
        "SELECT * FROM employees WHERE dept = :dept",
        params={"dept": "Engineering"},
    )
    assert len(df) == 2
    assert set(df["name"]) == {"Alice", "Carol"}


def test_select_empty_result(db):
    df = db.run_query("SELECT * FROM employees WHERE dept = :dept",
                      params={"dept": "Nonexistent"})
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 0
    assert "name" in df.columns   # columns preserved on empty result


def test_insert_returns_rows_affected(db):
    df = db.run_query(
        "INSERT INTO employees VALUES (4, 'Dave', 'Finance', 80000)"
    )
    assert "rows_affected" in df.columns
    assert df["rows_affected"].iloc[0] == 1


def test_update_returns_rows_affected(db):
    df = db.run_query(
        "UPDATE employees SET salary = :sal WHERE dept = :dept",
        params={"sal": 100000, "dept": "Marketing"},
    )
    assert df["rows_affected"].iloc[0] == 1


def test_delete_returns_rows_affected(db):
    df = db.run_query("DELETE FROM employees WHERE id = 1")
    assert df["rows_affected"].iloc[0] == 1


# ------------------------------------------------------------------ #
# list_tables / describe                                               #
# ------------------------------------------------------------------ #

def test_list_tables(db):
    tables = db.list_tables()
    assert "employees" in tables


def test_tables_returns_dataframe(db):
    df = db.tables()
    assert "table_name" in df.columns
    assert "employees" in df["table_name"].values


def test_get_schema(db):
    schema = db.get_schema("employees")
    assert isinstance(schema, TableSchema)
    assert schema.table_name == "employees"
    col_names = [c.name for c in schema.columns]
    assert "id" in col_names
    assert "salary" in col_names
    pk_cols = [c.name for c in schema.columns if c.primary_key]
    assert "id" in pk_cols


def test_describe(db):
    df = db.describe("employees")
    assert isinstance(df, pd.DataFrame)
    assert "column" in df.columns
    assert "type" in df.columns


def test_row_count_in_schema(db):
    schema = db.get_schema("employees")
    assert schema.row_count == 3


# ------------------------------------------------------------------ #
# timed_query                                                          #
# ------------------------------------------------------------------ #

def test_timed_query(db):
    df, meta = db.timed_query("SELECT * FROM employees")
    assert isinstance(meta, QueryResult)
    assert meta.rows_returned == 3
    assert meta.execution_time_ms is not None
    assert meta.execution_time_ms >= 0
    assert meta.success is True


def test_timed_query_error(db):
    with pytest.raises(RuntimeError):
        db.timed_query("SELECT * FROM nonexistent_table")


# ------------------------------------------------------------------ #
# Context manager (connect/disconnect are no-ops for per-call)         #
# ------------------------------------------------------------------ #

def test_context_manager_auto_connects(tmp_path):
    db_file = str(tmp_path / "ctx.db")
    with SQLiteDB(db_file) as db:
        assert db.test_connection() is True


def test_context_manager_works(tmp_path):
    db_file = str(tmp_path / "ctx2.db")
    db = SQLiteDB(db_file)
    with db:
        db.run_query("CREATE TABLE t (x INT)")
        db.run_query("INSERT INTO t VALUES (1)")
    # After __exit__, per-call adapter still works (no persistent state)
    df = db.run_query("SELECT * FROM t")
    assert len(df) == 1


# ------------------------------------------------------------------ #
# Multiple tables                                                       #
# ------------------------------------------------------------------ #

def test_multiple_tables(db):
    db.run_query("CREATE TABLE projects (id INT, name TEXT)")
    tables = db.list_tables()
    assert "employees" in tables
    assert "projects" in tables


# ------------------------------------------------------------------ #
# Thread safety                                                         #
# ------------------------------------------------------------------ #

def test_concurrent_reads(db):
    """Multiple threads can read from the same SQLiteDB instance."""
    results = {}
    errors = []

    def read_employees(thread_id):
        try:
            df = db.run_query("SELECT * FROM employees")
            results[thread_id] = len(df)
        except Exception as exc:
            errors.append((thread_id, exc))

    threads = [threading.Thread(target=read_employees, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"Thread errors: {errors}"
    assert all(v == 3 for v in results.values())


def test_concurrent_reads_and_writes(db):
    """Threads can read and write without thread-affinity errors."""
    errors = []

    def writer(thread_id):
        try:
            db.run_query(
                f"INSERT INTO employees VALUES ({100 + thread_id}, 'T{thread_id}', 'Test', 50000)"
            )
        except Exception as exc:
            errors.append(("write", thread_id, exc))

    def reader(thread_id):
        try:
            db.run_query("SELECT * FROM employees")
        except Exception as exc:
            errors.append(("read", thread_id, exc))

    threads = []
    for i in range(5):
        threads.append(threading.Thread(target=writer, args=(i,)))
        threads.append(threading.Thread(target=reader, args=(i,)))

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"Thread errors: {errors}"
    # All 5 inserts should have succeeded
    df = db.run_query("SELECT * FROM employees")
    assert len(df) == 8  # 3 original + 5 inserted


# ------------------------------------------------------------------ #
# In-memory database (single-call scope)                                #
# ------------------------------------------------------------------ #

def test_in_memory_single_call():
    """In-memory DB works for single self-contained calls."""
    db = SQLiteDB(":memory:")
    # Each call gets a fresh empty DB, so DDL + query must be one call
    # For multi-step workflows use a file-based DB
    assert db.test_connection() is True


# ------------------------------------------------------------------ #
# read_only (0.1.3)                                                     #
# ------------------------------------------------------------------ #

def test_read_only_reads(db):
    ro = SQLiteDB(db.database, read_only=True)
    assert len(ro.run_query("SELECT * FROM employees")) == 3
    assert ro.list_tables() == ["employees"]
    assert ro.connection_info().extra == {"read_only": True}


@pytest.mark.parametrize("sql", [
    "INSERT INTO employees VALUES (9, 'Eve', 'Sales', 1)",
    "DELETE FROM employees",
    "DROP TABLE employees",
    "CREATE TABLE t (x INT)",
])
def test_read_only_refuses_writes(db, sql):
    import sqlite3
    ro = SQLiteDB(db.database, read_only=True)
    with pytest.raises(sqlite3.OperationalError):
        ro.run_query(sql)
    assert len(db.run_query("SELECT * FROM employees")) == 3


def test_read_only_needs_an_existing_file(tmp_path):
    import sqlite3
    ro = SQLiteDB(str(tmp_path / "missing.db"), read_only=True)
    with pytest.raises(sqlite3.OperationalError):
        ro.list_tables()
    assert not (tmp_path / "missing.db").exists()


def test_default_is_read_write(db):
    assert db.read_only is False
    db.run_query("INSERT INTO employees VALUES (4, 'Dan', 'Ops', 1)")
    assert len(db.run_query("SELECT * FROM employees")) == 4


# ------------------------------------------------------------------ #
# foreign keys and quoting (0.1.3)                                      #
# ------------------------------------------------------------------ #

def test_foreign_keys(tmp_path):
    db = SQLiteDB(str(tmp_path / "fk.db"))
    db.run_query("CREATE TABLE dept (id INTEGER PRIMARY KEY, a INT, b INT, UNIQUE (a, b))")
    db.run_query("""CREATE TABLE emp (id INTEGER PRIMARY KEY, dept_id INT REFERENCES dept(id),
                    boss INT REFERENCES emp, x INT, y INT, FOREIGN KEY (x, y) REFERENCES dept(a, b))""")
    fks = {tuple(f.columns): f for f in db.get_schema("emp").foreign_keys}
    assert (fks[("dept_id",)].ref_table, fks[("dept_id",)].ref_columns) == ("dept", ["id"])
    assert (fks[("boss",)].ref_table, fks[("boss",)].ref_columns) == ("emp", [])     # the target's primary key
    assert fks[("x", "y")].ref_columns == ["a", "b"]
    assert db.get_schema("dept").foreign_keys == []


def test_schema_of_an_awkward_table_name(tmp_path):
    db = SQLiteDB(str(tmp_path / "q.db"))
    db.run_query('CREATE TABLE "order items" (id INT, "my col" TEXT)')
    s = db.get_schema("order items")
    assert [c.name for c in s.columns] == ["id", "my col"]
    assert s.row_count == 0


# ── run_select: bounded queries ─────────────────────────────────────────────────

import time as _time

from dd_db import QueryLimitExceeded, SelectResult
from dd_db.adapters import sqlite as _sqlite_mod

_COUNT_TO = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < {n}) SELECT x FROM c"
_ENDLESS = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x > 0) SELECT COUNT(*) FROM c"


def test_run_select_fetches_at_most_max_rows(tmp_path):
    db = SQLiteDB(str(tmp_path / "s.db"))
    r = db.run_select(_COUNT_TO.format(n=5000), max_rows=3)
    assert isinstance(r, SelectResult) and r.truncated
    assert r.rows["x"].tolist() == [1, 2, 3]


def test_run_select_not_truncated_when_it_fits(tmp_path):
    db = SQLiteDB(str(tmp_path / "s.db"))
    r = db.run_select(_COUNT_TO.format(n=3), max_rows=3)
    assert not r.truncated and r.rows["x"].tolist() == [1, 2, 3]


def test_run_select_keeps_columns_of_an_empty_result(db):
    r = db.run_select("SELECT id, name FROM employees WHERE id < 0", max_rows=10)
    assert list(r.rows.columns) == ["id", "name"] and r.rows.empty and not r.truncated


def test_run_select_keeps_duplicate_column_names(tmp_path):
    db = SQLiteDB(str(tmp_path / "s.db"))
    r = db.run_select("SELECT 1 AS a, 2 AS a", max_rows=1)
    assert list(r.rows.columns) == ["a", "a"] and r.rows.iloc[0].tolist() == [1, 2]


def test_run_select_stops_at_the_time_limit(tmp_path):
    db = SQLiteDB(str(tmp_path / "s.db"))
    t0 = _time.monotonic()
    with pytest.raises(QueryLimitExceeded) as e:
        db.run_select(_ENDLESS, max_rows=1, timeout_s=0.3)
    assert e.value.kind == "timeout" and "0.3 s" in str(e.value)
    assert _time.monotonic() - t0 < 3


def test_run_select_stops_when_disk_is_low(tmp_path):
    db = SQLiteDB(str(tmp_path / "s.db"))
    with pytest.raises(QueryLimitExceeded) as e:
        db.run_select("SELECT 1", max_rows=1, min_free_bytes=2**62)
    assert e.value.kind == "disk" and "GiB free" in str(e.value)


def test_run_select_reports_the_databases_own_errors(tmp_path):
    db = SQLiteDB(str(tmp_path / "s.db"))
    with pytest.raises(sqlite3_error()):
        db.run_select("SELECT * FROM missing", max_rows=1, timeout_s=5)


def sqlite3_error():
    import sqlite3
    return sqlite3.OperationalError


def test_temp_dir_follows_sqlite_tmpdir(tmp_path, monkeypatch):
    monkeypatch.setenv("SQLITE_TMPDIR", str(tmp_path))
    assert _sqlite_mod.temp_dir() == str(tmp_path)


def test_the_default_run_select_refuses_limits_it_cannot_enforce():
    from dd_db import BaseDB

    class Plain(SQLiteDB):
        run_select = BaseDB.run_select

    db = Plain(":memory:")
    r = db.run_select("SELECT 1 AS x UNION ALL SELECT 2", max_rows=1)
    assert r.truncated and r.rows["x"].tolist() == [1]
    with pytest.raises(NotImplementedError):
        db.run_select("SELECT 1", max_rows=1, timeout_s=1)
