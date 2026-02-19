"""
Tests for SQLiteDB adapter — no external dependencies required.
Uses :memory: so tests are fast and self-contained.
"""

import pytest
import pandas as pd

from dd_db import SQLiteDB, TableSchema, QueryResult


@pytest.fixture
def db():
    """Fresh in-memory SQLite database for each test."""
    with SQLiteDB(":memory:") as db:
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
    assert info.database == ":memory:"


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
# Context manager                                                       #
# ------------------------------------------------------------------ #

def test_context_manager_auto_connects():
    with SQLiteDB(":memory:") as db:
        assert db.test_connection() is True


def test_context_manager_disconnects():
    db = SQLiteDB(":memory:")
    with db:
        db.run_query("CREATE TABLE t (x INT)")
    # After __exit__, _conn should be None
    assert db._conn is None


# ------------------------------------------------------------------ #
# Multiple tables                                                       #
# ------------------------------------------------------------------ #

def test_multiple_tables(db):
    db.run_query("CREATE TABLE projects (id INT, name TEXT)")
    tables = db.list_tables()
    assert "employees" in tables
    assert "projects" in tables
