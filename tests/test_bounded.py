"""run_select: a query with limits on rows, time and free disk space (SQLite and DuckDB), and the shared :memory: database."""

import sqlite3
import time

import pytest

from dd_db import BaseDB, QueryLimitExceeded, SQLiteDB, free_bytes
from dd_db.adapters import sqlite as sqlite_adapter

ENDLESS = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT x FROM c"


@pytest.fixture
def db_file(tmp_path):
    path = tmp_path / "t.sqlite3"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE item (id INTEGER PRIMARY KEY, name TEXT)")
    con.executemany("INSERT INTO item (name) VALUES (?)", [(f"n{i}",) for i in range(50)])
    con.commit()
    con.close()
    return str(path)


# ── SQLite ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_memory_database_lives_until_disconnect():
    db = SQLiteDB(":memory:")
    db.run_query("CREATE TABLE t (x INT)")              # no `with`: the first call opens the keeper connection
    db.run_query("INSERT INTO t VALUES (1)")
    assert db.run_query("SELECT x FROM t")["x"].tolist() == [1]
    db.disconnect()
    assert "t" not in SQLiteDB(":memory:").list_tables()  # another instance, another database


def test_two_memory_databases_are_separate():
    with SQLiteDB(":memory:") as a, SQLiteDB(":memory:") as b:
        a.run_query("CREATE TABLE only_a (x INT)")
        assert b.list_tables() == []


def test_rows_are_capped_and_truncation_reported(db_file):
    r = SQLiteDB(db_file, read_only=True).run_select("SELECT id FROM item ORDER BY id", max_rows=5)
    assert r.rows["id"].tolist() == [1, 2, 3, 4, 5] and r.truncated is True
    r = SQLiteDB(db_file, read_only=True).run_select("SELECT id FROM item", max_rows=50)
    assert len(r.rows) == 50 and r.truncated is False


def test_an_endless_query_returns_its_first_rows_without_filling_memory(db_file):
    t0 = time.monotonic()
    r = SQLiteDB(db_file, read_only=True).run_select(ENDLESS, max_rows=20, timeout_s=10)
    assert len(r.rows) == 20 and r.truncated and time.monotonic() - t0 < 2


def test_an_endless_query_with_no_rows_is_stopped_by_the_timeout(db_file):
    # COUNT(*) over an endless CTE never yields a row, so only the time limit can stop it
    t0 = time.monotonic()
    with pytest.raises(QueryLimitExceeded) as e:
        SQLiteDB(db_file, read_only=True).run_select(f"SELECT COUNT(*) FROM ({ENDLESS})", max_rows=1, timeout_s=0.5)
    assert e.value.kind == "timeout" and "0.5 s" in str(e.value)
    assert time.monotonic() - t0 < 3


def test_the_connection_works_after_a_stopped_query(db_file):
    db = SQLiteDB(db_file, read_only=True)
    with pytest.raises(QueryLimitExceeded):
        db.run_select(f"SELECT COUNT(*) FROM ({ENDLESS})", max_rows=1, timeout_s=0.2)
    assert db.run_select("SELECT COUNT(*) AS n FROM item", max_rows=1).rows["n"].tolist() == [50]


def test_too_little_free_disk_refuses_before_running(db_file):
    with pytest.raises(QueryLimitExceeded) as e:
        SQLiteDB(db_file, read_only=True).run_select("SELECT 1", max_rows=1, min_free_bytes=2**62)
    assert e.value.kind == "disk" and "GiB free" in str(e.value)


def test_free_disk_falling_during_a_query_stops_it(db_file, monkeypatch):
    calls = {"n": 0}

    def shrinking(path):                                  # plenty at the start, then the disk "fills up"
        calls["n"] += 1
        return 10 * 2**30 if calls["n"] == 1 else 2**20

    monkeypatch.setattr(sqlite_adapter, "free_bytes", shrinking)
    monkeypatch.setattr(sqlite_adapter, "_DISK_EVERY_S", 0.0)
    with pytest.raises(QueryLimitExceeded) as e:
        SQLiteDB(db_file, read_only=True).run_select(f"SELECT COUNT(*) FROM ({ENDLESS})", max_rows=1, timeout_s=10,
                                                     min_free_bytes=2**30)
    assert e.value.kind == "disk"


def test_run_select_stays_read_only(db_file):
    with pytest.raises(sqlite3.OperationalError):
        SQLiteDB(db_file, read_only=True).run_select("DELETE FROM item", max_rows=1)
    assert SQLiteDB(db_file).run_query("SELECT COUNT(*) AS n FROM item")["n"].tolist() == [50]


def test_duplicate_column_names_are_kept(db_file):
    r = SQLiteDB(db_file, read_only=True).run_select("SELECT id, id FROM item WHERE id = 1", max_rows=5)
    assert r.rows.shape == (1, 2)


def test_a_real_error_is_not_reported_as_a_limit(db_file):
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        SQLiteDB(db_file, read_only=True).run_select("SELECT * FROM nope", max_rows=1, timeout_s=5)


def test_free_bytes_reads_the_nearest_existing_folder(tmp_path):
    assert free_bytes(str(tmp_path / "not" / "there")) == free_bytes(str(tmp_path)) > 0


# ── DuckDB ───────────────────────────────────────────────────────────────────────────────────────────────────────────

duckdb = pytest.importorskip("duckdb")


def test_duckdb_rows_are_capped():
    from dd_db import DuckDB
    with DuckDB() as db:
        r = db.run_select("SELECT range AS x FROM range(1000000)", max_rows=10)
        assert len(r.rows) == 10 and r.truncated


def test_duckdb_long_query_is_interrupted():
    from dd_db import DuckDB
    t0 = time.monotonic()
    with DuckDB() as db:
        with pytest.raises(QueryLimitExceeded) as e:
            db.run_select("SELECT sum(a.range * b.range) AS s FROM range(1000000) a, range(1000000) b",
                          max_rows=1, timeout_s=0.5)
        assert e.value.kind == "timeout"
        assert db.run_select("SELECT 42 AS x", max_rows=1).rows["x"].tolist() == [42]
    assert time.monotonic() - t0 < 10


# ── adapters without limits ──────────────────────────────────────────────────────────────────────────────────────────

def test_an_adapter_without_limits_says_so():
    class Plain(BaseDB):
        connect = disconnect = lambda self: None
        run_query = lambda self, sql, params=None: None
        list_tables = lambda self, schema=None: []
        get_schema = lambda self, t, schema=None: None
        test_connection = lambda self: True
        connection_info = lambda self: None

    with pytest.raises(NotImplementedError, match="bounded"):
        Plain().run_select("SELECT 1", max_rows=1)
