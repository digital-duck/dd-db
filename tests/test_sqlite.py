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
