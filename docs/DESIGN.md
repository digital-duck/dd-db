# dd-db Design Notes

## Motivation

`dd-db` is a thin, opinionated abstraction layer over relational databases. It was born from a recurring need in data science and analytics workflows: connect to *any* database and get a pandas DataFrame back, without remembering driver-specific quirks.

The design was informed by studying [vanna.ai](https://github.com/vanna-ai/vanna) (MIT-licensed), which includes SQL runner and memory adapters. Key differences are documented in the "Relationship to vanna.ai" section below.

---

## Core Design Principles

### 1. Synchronous-first API

All methods are synchronous (`run_query`, `list_tables`, etc.). Async support is deliberately excluded.

**Why?** The primary audience is data scientists and analysts using Jupyter notebooks, IPython REPLs, or short CLI scripts. In these contexts, `async/await` adds syntactic overhead with no practical benefit — there is no concurrency to exploit. If needed, synchronous code is trivial to wrap in `asyncio.run()` or `ThreadPoolExecutor` at the call site.

### 2. pandas DataFrame as the universal return type

Every `run_query()` call returns a `pd.DataFrame`, even for DML statements (which return `{"rows_affected": [N]}`).

**Why?** A single return type eliminates `isinstance` checks in calling code. DataFrames are the lingua franca of the Python data stack. Empty results preserve column names so that downstream code can introspect schema without special-casing.

### 3. Named parameters everywhere

All adapters accept `params` as a `dict[str, Any]`. Internally, each adapter translates to its native style:
- SQLite / Oracle / Postgres: `:name`
- MySQL: `%(name)s`
- MSSQL: `?` (positional, values extracted from dict in SQL order)
- DuckDB: `?` (positional, extracted from dict)
- Snowflake: `%(name)s`
- BigQuery: `@name`

**Why?** Named params prevent SQL injection and are self-documenting at the call site. The dict interface is consistent across all adapters regardless of the native driver style.

### 4. Context manager for lifecycle

`BaseDB` implements `__enter__` / `__exit__` which call `connect()` / `disconnect()`.

```python
with SQLiteDB(":memory:") as db:
    df = db.run_query("SELECT 1")
# connection guaranteed closed here
```

**Why?** Resource leaks (unclosed connections) are a common source of "too many connections" errors in production. The context manager makes the happy path the easy path. Direct instantiation + manual `connect()` / `disconnect()` is also supported for cases where the lifetime must span multiple code blocks.

### 5. Rich metadata API

Beyond `run_query`, every adapter implements:

| Method | Returns | Purpose |
|--------|---------|---------|
| `list_tables(schema?)` | `list[str]` | Quick table enumeration |
| `tables(schema?)` | `DataFrame` | Same, as a DataFrame |
| `get_schema(table, schema?)` | `TableSchema` | Typed column metadata |
| `describe(table, schema?)` | `DataFrame` | Human-readable column info |
| `test_connection()` | `bool` | Health check |
| `connection_info()` | `ConnectionInfo` | Loggable summary (no passwords) |
| `timed_query(sql, params?)` | `(DataFrame, QueryResult)` | Query + execution metadata |

**Why?** These are the operations that LLM-assisted tools (Text2SQL agents, schema introspection) need at every turn. Building them into the abstraction means callers don't have to remember the `PRAGMA table_info` syntax for SQLite vs `DESCRIBE` for MySQL vs `all_tab_columns` for Oracle.

### 6. Optional dependencies per adapter

`pyproject.toml` defines extras:

```bash
pip install dd-db              # SQLite only (stdlib)
pip install "dd-db[duckdb]"    # + DuckDB
pip install "dd-db[postgres]"  # + psycopg2-binary
pip install "dd-db[all]"       # everything
```

Each adapter catches `ImportError` at `connect()` time and raises a helpful message pointing to the right extra.

**Why?** A data scientist working only with DuckDB should not be forced to install Oracle client libraries. Lazy imports keep the install surface minimal.

### 7. Pydantic models for metadata

`ColumnInfo`, `TableSchema`, `QueryResult`, `ConnectionInfo` are Pydantic v2 `BaseModel` subclasses.

**Why?** Pydantic provides free validation, serialisation (`model.model_dump()`, `model.model_dump_json()`), and IDE type checking. The models are simple enough that Pydantic adds zero meaningful overhead.

---

## Relationship to vanna.ai

[vanna.ai](https://github.com/vanna-ai/vanna) is an MIT-licensed Text2SQL framework with pluggable SQL runner and memory adapters. `dd-db` was informed by studying its architecture.

| Aspect | vanna's SqlRunner | dd-db BaseDB |
|--------|------------------|--------------|
| Async | Yes (`async def`) | No (sync-first) |
| Return type | `list[tuple]` or cursor | `pd.DataFrame` always |
| Params interface | `ToolContext` (vanna-specific) | `dict[str, Any]` |
| Metadata API | Minimal | Rich (schema, timing, health) |
| Dependency | Part of vanna package | Standalone |

`dd-db` does **not** depend on vanna. It is a standalone utility that can be used in vanna pipelines, LLM agents, plain notebooks, or any other context.

---

## Adapter Implementation Pattern

To add a new adapter, subclass `BaseDB` and implement the 7 abstract methods:

```python
from dd_db.base import BaseDB

class MyDB(BaseDB):
    def connect(self) -> None: ...
    def disconnect(self) -> None: ...
    def run_query(self, sql, params=None) -> pd.DataFrame: ...
    def list_tables(self, schema=None) -> list[str]: ...
    def get_schema(self, table_name, schema=None) -> TableSchema: ...
    def test_connection(self) -> bool: ...
    def connection_info(self) -> ConnectionInfo: ...
```

The concrete helpers (`timed_query`, `describe`, `tables`, `__enter__`, `__exit__`) are provided by `BaseDB` and do not need to be overridden.

---

## File Layout

```
dd-db/
├── pyproject.toml              # build config, optional deps
├── README.md
├── docs/
│   └── DESIGN.md               # this file
├── src/
│   └── dd_db/
│       ├── __init__.py         # public API
│       ├── base.py             # BaseDB ABC + concrete helpers
│       ├── models.py           # Pydantic models
│       └── adapters/
│           ├── __init__.py
│           ├── sqlite.py       # stdlib sqlite3
│           ├── duckdb.py       # duckdb package
│           ├── postgres.py     # psycopg2-binary
│           ├── mysql.py        # PyMySQL
│           ├── snowflake.py    # snowflake-connector-python
│           ├── bigquery.py     # google-cloud-bigquery
│           ├── clickhouse.py   # clickhouse-connect
│           ├── mssql.py        # pyodbc
│           └── oracle.py       # oracledb (thin mode)
├── tests/
│   ├── __init__.py
│   └── test_sqlite.py          # 20 tests, all :memory:
└── cookbook/
    ├── 01_sqlite_basics.py     # zero-dep walkthrough
    └── 02_duckdb_basics.py     # analytics walkthrough
```

---

## Testing Strategy

- **Unit tests** (`tests/test_sqlite.py`) use `:memory:` SQLite — no external server.
- **Integration tests** (not yet added) would require live servers. They should be in `tests/integration/` and gated by environment variables (`DD_DB_TEST_POSTGRES=1`).
- **Cookbooks** double as manual integration tests for each adapter.

---

## Known Limitations

1. **No async support** — by design (see §1 above). Wrap in `ThreadPoolExecutor` if needed.
2. **MSSQL param style** — pyodbc uses positional `?`, so named params are extracted by order of appearance in the SQL string. Complex queries with repeated param names may behave unexpectedly.
3. **BigQuery DML** — `UPDATE`/`DELETE` require scripting mode; the adapter handles simple cases but multi-statement scripts are not tested.
4. **Connection pooling** — not built in. Use pgBouncer / SQLAlchemy pool / database-native pooling at the infrastructure layer.
