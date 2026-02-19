"""
Tests for DuckDB adapter — requires duckdb package (pip install dd-db[duckdb]).
Uses :memory: so tests are fast and self-contained.

DuckDB-specific behaviours tested beyond the SQLite baseline:
- $name parameterised queries
- Aggregation / window functions
- DESCRIBE returns DuckDB type names (INTEGER, VARCHAR, DOUBLE, etc.)
- Query from in-memory pandas DataFrame
- Persistent file database (tmp file)
"""

import os
import tempfile

import pandas as pd
import pytest

from dd_db import DuckDB, TableSchema, QueryResult


# ------------------------------------------------------------------ #
# Fixture                                                              #
# ------------------------------------------------------------------ #

@pytest.fixture
def db():
    """Fresh in-memory DuckDB for each test."""
    with DuckDB(":memory:") as db:
        db.run_query("""
            CREATE TABLE employees (
                id      INTEGER,
                name    VARCHAR NOT NULL,
                dept    VARCHAR,
                salary  DOUBLE
            )
        """)
        db.run_query("""
            INSERT INTO employees VALUES
                (1, 'Alice', 'Engineering', 95000),
                (2, 'Bob',   'Marketing',   72000),
                (3, 'Carol', 'Engineering', 105000)
        """)
        yield db


# ------------------------------------------------------------------ #
# Basic connectivity                                                    #
# ------------------------------------------------------------------ #

def test_connection(db):
    assert db.test_connection() is True


def test_connection_info(db):
    info = db.connection_info()
    assert info.adapter == "DuckDB"
    assert info.database == ":memory:"


def test_repr(db):
    assert "DuckDB" in repr(db)


# ------------------------------------------------------------------ #
# run_query — SELECT                                                    #
# ------------------------------------------------------------------ #

def test_select_returns_dataframe(db):
    df = db.run_query("SELECT * FROM employees")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 3
    assert "name" in df.columns


def test_select_with_named_params(db):
    """DuckDB uses $name style for named parameters."""
    df = db.run_query(
        "SELECT * FROM employees WHERE dept = $dept",
        params={"dept": "Engineering"},
    )
    assert len(df) == 2
    assert set(df["name"]) == {"Alice", "Carol"}


def test_select_with_multiple_params(db):
    df = db.run_query(
        "SELECT * FROM employees WHERE dept = $dept AND salary > $min_sal",
        params={"dept": "Engineering", "min_sal": 100000},
    )
    assert len(df) == 1
    assert df["name"].iloc[0] == "Carol"


def test_select_empty_result(db):
    df = db.run_query(
        "SELECT * FROM employees WHERE dept = $dept",
        params={"dept": "Nonexistent"},
    )
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 0
    assert "name" in df.columns   # columns preserved on empty result


def test_select_no_params(db):
    df = db.run_query("SELECT COUNT(*) AS n FROM employees")
    assert df["n"].iloc[0] == 3


# ------------------------------------------------------------------ #
# run_query — DML                                                       #
# ------------------------------------------------------------------ #

def test_insert_returns_rows_affected(db):
    result = db.run_query(
        "INSERT INTO employees VALUES (4, 'Dave', 'Finance', 80000)"
    )
    assert "rows_affected" in result.columns
    assert result["rows_affected"].iloc[0] == 1


def test_update_returns_rows_affected(db):
    result = db.run_query(
        "UPDATE employees SET salary = $sal WHERE dept = $dept",
        params={"sal": 100000, "dept": "Marketing"},
    )
    assert result["rows_affected"].iloc[0] == 1


def test_delete_returns_rows_affected(db):
    result = db.run_query("DELETE FROM employees WHERE id = 1")
    assert result["rows_affected"].iloc[0] == 1


# ------------------------------------------------------------------ #
# Aggregation and analytics                                            #
# ------------------------------------------------------------------ #

def test_aggregation(db):
    df = db.run_query("""
        SELECT dept,
               COUNT(*)      AS headcount,
               AVG(salary)   AS avg_salary
        FROM employees
        GROUP BY dept
        ORDER BY dept
    """)
    assert len(df) == 2
    assert "headcount" in df.columns
    eng = df[df["dept"] == "Engineering"].iloc[0]
    assert eng["headcount"] == 2


def test_window_function(db):
    df = db.run_query("""
        SELECT name, salary,
               RANK() OVER (ORDER BY salary DESC) AS rnk
        FROM employees
    """)
    assert "rnk" in df.columns
    assert df["rnk"].min() == 1


def test_cte(db):
    df = db.run_query("""
        WITH top AS (
            SELECT * FROM employees ORDER BY salary DESC LIMIT 1
        )
        SELECT name FROM top
    """)
    assert df["name"].iloc[0] == "Carol"


# ------------------------------------------------------------------ #
# Query from pandas DataFrame (DuckDB superpower)                      #
# ------------------------------------------------------------------ #

def test_query_from_dataframe(db):
    """DuckDB can directly query an in-scope pandas DataFrame."""
    bonuses = pd.DataFrame({
        "dept": ["Engineering", "Marketing"],
        "bonus": [5000.0, 3000.0],
    })
    df = db.run_query("""
        SELECT e.name, e.salary, b.bonus, e.salary + b.bonus AS total
        FROM employees e
        JOIN bonuses b ON e.dept = b.dept
        ORDER BY total DESC
    """)
    assert len(df) == 3
    assert "total" in df.columns
    assert df["total"].iloc[0] == 105000 + 5000


# ------------------------------------------------------------------ #
# list_tables / describe / schema                                       #
# ------------------------------------------------------------------ #

def test_list_tables(db):
    assert "employees" in db.list_tables()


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


def test_get_schema_column_types(db):
    schema = db.get_schema("employees")
    type_map = {c.name: c.data_type for c in schema.columns}
    assert "INTEGER" in type_map["id"]
    assert "VARCHAR" in type_map["name"]
    assert "DOUBLE" in type_map["salary"]


def test_describe(db):
    df = db.describe("employees")
    assert isinstance(df, pd.DataFrame)
    assert "column" in df.columns
    assert "type" in df.columns


def test_row_count_in_schema(db):
    schema = db.get_schema("employees")
    assert schema.row_count == 3


def test_multiple_tables(db):
    db.run_query("CREATE TABLE projects (id INT, name VARCHAR)")
    tables = db.list_tables()
    assert "employees" in tables
    assert "projects" in tables


# ------------------------------------------------------------------ #
# timed_query                                                          #
# ------------------------------------------------------------------ #

def test_timed_query(db):
    df, meta = db.timed_query("SELECT * FROM employees")
    assert isinstance(meta, QueryResult)
    assert meta.rows_returned == 3
    assert meta.execution_time_ms >= 0
    assert meta.success is True


def test_timed_query_error(db):
    with pytest.raises(RuntimeError):
        db.timed_query("SELECT * FROM nonexistent_table")


# ------------------------------------------------------------------ #
# Context manager                                                       #
# ------------------------------------------------------------------ #

def test_context_manager_auto_connects():
    with DuckDB(":memory:") as db:
        assert db.test_connection() is True


def test_context_manager_disconnects():
    db = DuckDB(":memory:")
    with db:
        db.run_query("CREATE TABLE t (x INT)")
    assert db._conn is None


# ------------------------------------------------------------------ #
# Persistent file database                                             #
# ------------------------------------------------------------------ #

def test_persistent_file_database():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, "test.duckdb")

        # Write
        with DuckDB(path) as db:
            db.run_query("CREATE TABLE t (x INT)")
            db.run_query("INSERT INTO t VALUES (42)")

        # Re-open and read back
        with DuckDB(path) as db:
            df = db.run_query("SELECT x FROM t")
            assert df["x"].iloc[0] == 42
