"""
Cookbook 01 — SQLite Basics
============================
Demonstrates core dd-db operations using SQLite (stdlib, zero extra deps).

Run:
    python cookbook/01_sqlite_basics.py
"""

from dd_db import SQLiteDB

# ------------------------------------------------------------------
# 1. Connect with a context manager (auto-closes on exit)
# ------------------------------------------------------------------
with SQLiteDB(":memory:") as db:

    print("=== 1. Connection info ===")
    print(db.connection_info())
    print("Connected:", db.test_connection())

    # ------------------------------------------------------------------
    # 2. DDL — create tables
    # ------------------------------------------------------------------
    print("\n=== 2. Create tables ===")
    db.run_query("""
        CREATE TABLE departments (
            id    INTEGER PRIMARY KEY,
            name  TEXT NOT NULL
        )
    """)
    db.run_query("""
        CREATE TABLE employees (
            id        INTEGER PRIMARY KEY,
            name      TEXT NOT NULL,
            dept_id   INTEGER REFERENCES departments(id),
            salary    REAL
        )
    """)
    print("Tables created:", db.list_tables())

    # ------------------------------------------------------------------
    # 3. DML — insert rows
    # ------------------------------------------------------------------
    print("\n=== 3. Insert rows ===")
    db.run_query("INSERT INTO departments VALUES (1, 'Engineering')")
    db.run_query("INSERT INTO departments VALUES (2, 'Marketing')")

    result = db.run_query(
        "INSERT INTO employees VALUES (:id, :name, :dept_id, :salary)",
        params={"id": 1, "name": "Alice", "dept_id": 1, "salary": 95000},
    )
    print("Rows affected:", result["rows_affected"].iloc[0])

    db.run_query("INSERT INTO employees VALUES (2, 'Bob',   2, 72000)")
    db.run_query("INSERT INTO employees VALUES (3, 'Carol', 1, 105000)")

    # ------------------------------------------------------------------
    # 4. SELECT — returns a pandas DataFrame
    # ------------------------------------------------------------------
    print("\n=== 4. SELECT all employees ===")
    df = db.run_query("SELECT * FROM employees")
    print(df)
    print("Shape:", df.shape)

    # ------------------------------------------------------------------
    # 5. Parameterised query
    # ------------------------------------------------------------------
    print("\n=== 5. Filtered SELECT ===")
    eng = db.run_query(
        "SELECT name, salary FROM employees WHERE dept_id = :dept",
        params={"dept": 1},
    )
    print(eng)

    # ------------------------------------------------------------------
    # 6. JOIN
    # ------------------------------------------------------------------
    print("\n=== 6. JOIN ===")
    joined = db.run_query("""
        SELECT e.name, d.name AS department, e.salary
        FROM employees e
        JOIN departments d ON e.dept_id = d.id
        ORDER BY e.salary DESC
    """)
    print(joined)

    # ------------------------------------------------------------------
    # 7. UPDATE / DELETE
    # ------------------------------------------------------------------
    print("\n=== 7. UPDATE ===")
    upd = db.run_query(
        "UPDATE employees SET salary = salary * 1.1 WHERE dept_id = :dept",
        params={"dept": 1},
    )
    print("Rows updated:", upd["rows_affected"].iloc[0])

    # ------------------------------------------------------------------
    # 8. Schema inspection
    # ------------------------------------------------------------------
    print("\n=== 8. Schema inspection ===")
    schema = db.get_schema("employees")
    print(f"Table: {schema.table_name}  rows: {schema.row_count}")
    for col in schema.columns:
        pk_marker = " [PK]" if col.primary_key else ""
        print(f"  {col.name:<12} {col.data_type:<10} nullable={col.nullable}{pk_marker}")

    print("\nDescribe (DataFrame view):")
    print(db.describe("employees"))

    # ------------------------------------------------------------------
    # 9. All tables as DataFrame
    # ------------------------------------------------------------------
    print("\n=== 9. tables() ===")
    print(db.tables())

    # ------------------------------------------------------------------
    # 10. Timed query — returns (DataFrame, QueryResult)
    # ------------------------------------------------------------------
    print("\n=== 10. Timed query ===")
    df2, meta = db.timed_query("SELECT AVG(salary) AS avg_salary FROM employees")
    print(df2)
    print(f"Execution: {meta.execution_time_ms:.2f} ms, rows: {meta.rows_returned}, ok={meta.success}")

print("\nConnection closed automatically by context manager.")
