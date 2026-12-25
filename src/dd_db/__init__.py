"""
dd-db — Unified Relational DB abstraction layer.

Quick start::

    # Zero-dependency (stdlib sqlite3)
    from dd_db import SQLiteDB, DuckDB

    with SQLiteDB(":memory:") as db:
        db.run_query("CREATE TABLE t (id INT, val TEXT)")
        db.run_query("INSERT INTO t VALUES (1, 'hello')")
        df = db.run_query("SELECT * FROM t")
        print(df)
        print(db.list_tables())
        print(db.describe("t"))

    # Analytics (requires: pip install dd-db[duckdb])
    from dd_db import DuckDB
    with DuckDB() as db:
        df = db.run_query("SELECT 42 AS answer")

Public API
----------
- :class:`BaseDB`        — abstract base, subclass to add new adapters
- :class:`SQLiteDB`      — SQLite (stdlib, zero extra deps)
- :class:`DuckDB`        — DuckDB in-process analytics DB
- :class:`PostgresDB`    — PostgreSQL (requires psycopg2-binary)
- :class:`MySQLDB`       — MySQL / MariaDB (requires PyMySQL)
- :class:`SnowflakeDB`   — Snowflake (requires snowflake-connector-python)
- :class:`BigQueryDB`    — Google BigQuery (requires google-cloud-bigquery)
- :class:`ClickHouseDB`  — ClickHouse (requires clickhouse-connect)
- :class:`MSSQLDB`       — SQL Server (requires pyodbc + ODBC driver)
- :class:`OracleDB`      — Oracle (requires oracledb)

Models
------
- :class:`TableSchema`   — table metadata with column list
- :class:`ColumnInfo`    — single column metadata
- :class:`QueryResult`   — query execution metadata (timing, row count)
- :class:`SelectResult`  — rows of a bounded SELECT (:meth:`BaseDB.run_select`)
- :class:`QueryLimitExceeded` — a query stopped by run_select's time or disk limit
- :class:`ConnectionInfo`— human-readable connection summary (no passwords)
- :class:`SelectResult`  — what :meth:`BaseDB.run_select` returns (rows, truncated)
- :class:`QueryLimitExceeded` — a bounded query stopped by its time or disk limit
"""

__version__ = "0.1.4"

<<<<<<< HEAD
from dd_db.base import BaseDB, QueryLimitExceeded, SelectResult, free_bytes
from dd_db.models import ColumnInfo, ConnectionInfo, ForeignKeyInfo, QueryResult, TableSchema
=======
from dd_db.base import BaseDB
from dd_db.models import (
    ColumnInfo, ConnectionInfo, ForeignKeyInfo, QueryLimitExceeded, QueryResult, SelectResult, TableSchema,
)
>>>>>>> 3c403094bba93cfb6d66c670cb552a880b2588ff
from dd_db.adapters.sqlite import SQLiteDB
from dd_db.adapters.duckdb import DuckDB
from dd_db.adapters.postgres import PostgresDB
from dd_db.adapters.mysql import MySQLDB
from dd_db.adapters.snowflake import SnowflakeDB
from dd_db.adapters.bigquery import BigQueryDB
from dd_db.adapters.clickhouse import ClickHouseDB
from dd_db.adapters.mssql import MSSQLDB
from dd_db.adapters.oracle import OracleDB

__all__ = [
    "__version__",
    # Base
    "BaseDB",
    "QueryLimitExceeded",
    "SelectResult",
    "free_bytes",
    # Models
    "ColumnInfo",
    "ForeignKeyInfo",
    "ConnectionInfo",
    "QueryResult",
    "SelectResult",
    "QueryLimitExceeded",
    "TableSchema",
    # Adapters
    "SQLiteDB",
    "DuckDB",
    "PostgresDB",
    "MySQLDB",
    "SnowflakeDB",
    "BigQueryDB",
    "ClickHouseDB",
    "MSSQLDB",
    "OracleDB",
]
