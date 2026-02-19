"""
dd-db adapter registry.

Adapters are imported lazily so that missing optional dependencies
only raise ImportError when the specific adapter is instantiated.
"""

from dd_db.adapters.sqlite import SQLiteDB
from dd_db.adapters.duckdb import DuckDB

# Server-based adapters — imported here for discoverability;
# they raise ImportError at instantiation if the driver is missing.
from dd_db.adapters.postgres import PostgresDB
from dd_db.adapters.mysql import MySQLDB
from dd_db.adapters.snowflake import SnowflakeDB
from dd_db.adapters.bigquery import BigQueryDB
from dd_db.adapters.clickhouse import ClickHouseDB
from dd_db.adapters.mssql import MSSQLDB
from dd_db.adapters.oracle import OracleDB

__all__ = [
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
