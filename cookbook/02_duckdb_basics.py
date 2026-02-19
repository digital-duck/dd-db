"""
Cookbook 02 — DuckDB Basics
=============================
Demonstrates dd-db with DuckDB — an in-process analytical database.
DuckDB excels at aggregations, window functions, and reading Parquet/CSV.

Install:
    pip install "dd-db[duckdb]"

Run:
    python cookbook/02_duckdb_basics.py
"""

import pandas as pd
from dd_db import DuckDB

# ------------------------------------------------------------------
# 1. In-memory DuckDB (default — no file path needed)
# ------------------------------------------------------------------
with DuckDB() as db:

    print("=== 1. Connection info ===")
    print(db.connection_info())
    print("Connected:", db.test_connection())

    # ------------------------------------------------------------------
    # 2. Create and populate a table
    # ------------------------------------------------------------------
    print("\n=== 2. Create table + insert ===")
    db.run_query("""
        CREATE TABLE sales (
            id         INTEGER,
            region     VARCHAR,
            product    VARCHAR,
            amount     DOUBLE,
            sale_date  DATE
        )
    """)

    db.run_query("""
        INSERT INTO sales VALUES
            (1, 'North', 'Widget A', 1200.0, '2024-01-15'),
            (2, 'South', 'Widget B',  850.0, '2024-01-20'),
            (3, 'North', 'Widget A', 1350.0, '2024-02-05'),
            (4, 'East',  'Widget C',  920.0, '2024-02-10'),
            (5, 'South', 'Widget A', 1100.0, '2024-02-18'),
            (6, 'North', 'Widget B',  780.0, '2024-03-01'),
            (7, 'East',  'Widget A', 1450.0, '2024-03-12'),
            (8, 'West',  'Widget C',  600.0, '2024-03-22')
    """)

    print("Tables:", db.list_tables())

    # ------------------------------------------------------------------
    # 3. DuckDB-style SELECT — returns DataFrame via result.df()
    # ------------------------------------------------------------------
    print("\n=== 3. SELECT all ===")
    df = db.run_query("SELECT * FROM sales ORDER BY sale_date")
    print(df.to_string(index=False))

    # ------------------------------------------------------------------
    # 3b. Parameterised query — DuckDB uses $name style
    # ------------------------------------------------------------------
    print("\n=== 3b. Parameterised SELECT ===")
    filtered = db.run_query(
        "SELECT * FROM sales WHERE region = $region AND amount > $min_amount",
        params={"region": "North", "min_amount": 1000.0},
    )
    print(filtered)

    # ------------------------------------------------------------------
    # 4. Aggregation — DuckDB is optimised for this
    # ------------------------------------------------------------------
    print("\n=== 4. Aggregation by region ===")
    agg = db.run_query("""
        SELECT region,
               COUNT(*)         AS deals,
               SUM(amount)      AS total,
               AVG(amount)      AS avg_deal
        FROM sales
        GROUP BY region
        ORDER BY total DESC
    """)
    print(agg)

    # ------------------------------------------------------------------
    # 5. Window function
    # ------------------------------------------------------------------
    print("\n=== 5. Running total (window function) ===")
    win = db.run_query("""
        SELECT sale_date, region, amount,
               SUM(amount) OVER (ORDER BY sale_date) AS running_total
        FROM sales
        ORDER BY sale_date
    """)
    print(win)

    # ------------------------------------------------------------------
    # 6. Query from an in-memory pandas DataFrame (DuckDB feature)
    # ------------------------------------------------------------------
    print("\n=== 6. Query from pandas DataFrame ===")
    targets = pd.DataFrame({
        "region": ["North", "South", "East", "West"],
        "target": [4000.0, 3000.0, 2500.0, 2000.0],
    })
    result = db.run_query("""
        SELECT s.region,
               SUM(s.amount)  AS actual,
               t.target,
               ROUND(SUM(s.amount) / t.target * 100, 1) AS pct_target
        FROM sales s
        JOIN targets t USING (region)
        GROUP BY s.region, t.target
        ORDER BY pct_target DESC
    """)
    print(result)

    # ------------------------------------------------------------------
    # 7. Schema inspection
    # ------------------------------------------------------------------
    print("\n=== 7. Schema ===")
    schema = db.get_schema("sales")
    print(f"Table: {schema.table_name}  rows: {schema.row_count}")
    for col in schema.columns:
        print(f"  {col.name:<12} {col.data_type}")

    print("\nDescribe:")
    print(db.describe("sales"))

    # ------------------------------------------------------------------
    # 8. Timed query
    # ------------------------------------------------------------------
    print("\n=== 8. Timed query ===")
    df2, meta = db.timed_query("SELECT product, SUM(amount) FROM sales GROUP BY product")
    print(df2)
    print(f"Execution: {meta.execution_time_ms:.3f} ms")

print("\nDuckDB connection closed.")
