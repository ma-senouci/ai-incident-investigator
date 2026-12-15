from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest

from incident_investigator.database import DatabaseManager


class TestDatabaseManagerConnect:
    def test_connect_opens_in_memory(self) -> None:
        with DatabaseManager(":memory:") as db:
            assert db.connection is not None

    def test_connect_is_idempotent(self) -> None:
        with DatabaseManager(":memory:") as db:
            conn = db.connection
            db.connect()
            assert db.connection is conn

    def test_connection_raises_when_not_connected(self) -> None:
        db = DatabaseManager(":memory:")
        with pytest.raises(RuntimeError, match="not connected"):
            _ = db.connection

    def test_close_allows_reconnect(self) -> None:
        db = DatabaseManager(":memory:")
        db.connect()
        first_conn = db.connection
        db.close()
        with pytest.raises(RuntimeError, match="not connected"):
            _ = db.connection
        db.connect()
        assert db.connection is not first_conn
        assert db.execute_query("SELECT 1")[0][0] == 1
        db.close()

    def test_context_manager_closes_on_exit(self) -> None:
        with DatabaseManager(":memory:") as db:
            assert db.connection is not None
        with pytest.raises(RuntimeError, match="not connected"):
            _ = db.connection

    def test_context_manager_closes_on_exception(self) -> None:
        with pytest.raises(ValueError, match="boom"):
            with DatabaseManager(":memory:") as db:
                assert db.connection is not None
                raise ValueError("boom")
        with pytest.raises(RuntimeError, match="not connected"):
            _ = db.connection

    @pytest.mark.parametrize("bad_path", ["", "   "])
    def test_connect_rejects_blank_db_path(self, bad_path: str) -> None:
        db = DatabaseManager(bad_path)
        with pytest.raises(ValueError, match="db_path"):
            db.connect()

    def test_close_clears_connection_on_close_error(self) -> None:
        db = DatabaseManager(":memory:")
        failing_conn = Mock()
        failing_conn.close.side_effect = sqlite3.OperationalError("close failed")
        db._connection = failing_conn  # noqa: SLF001

        with pytest.raises(sqlite3.OperationalError, match="close failed"):
            db.close()

        with pytest.raises(RuntimeError, match="not connected"):
            _ = db.connection


class TestDatabaseManagerQueries:
    def test_execute_query_returns_rows(self) -> None:
        with DatabaseManager(":memory:") as db:
            db.execute_script("CREATE TABLE t (id INTEGER, val TEXT);")
            db.connection.execute("INSERT INTO t VALUES (1, 'a'), (2, 'b')")
            rows = db.execute_query("SELECT * FROM t WHERE id = ?", (1,))
            assert len(rows) == 1
            assert rows[0]["val"] == "a"

    def test_execute_query_empty_result(self) -> None:
        with DatabaseManager(":memory:") as db:
            db.execute_script("CREATE TABLE t (id INTEGER);")
            rows = db.execute_query("SELECT * FROM t")
            assert rows == []

    def test_execute_update_returns_rowcount(self) -> None:
        with DatabaseManager(":memory:") as db:
            db.execute_script("CREATE TABLE t (id INTEGER);")
            db.connection.execute("INSERT INTO t VALUES (1), (2), (3)")
            db.connection.commit()
            count = db.execute_update("DELETE FROM t WHERE id > ?", (1,))
            assert count == 2

    def test_execute_update_rolls_back_on_error(self) -> None:
        with DatabaseManager(":memory:") as db:
            db.execute_script("CREATE TABLE t (id INTEGER PRIMARY KEY);")
            db.connection.execute("INSERT INTO t VALUES (1)")
            assert db.connection.in_transaction

            with pytest.raises(sqlite3.IntegrityError):
                db.execute_update("INSERT INTO t VALUES (1)")

            assert not db.connection.in_transaction
            assert db.execute_query("SELECT * FROM t") == []

    def test_execute_script_creates_tables(self) -> None:
        with DatabaseManager(":memory:") as db:
            db.execute_script("CREATE TABLE a (x INTEGER); CREATE TABLE b (y TEXT);")
            db.execute_query("SELECT * FROM a")
            db.execute_query("SELECT * FROM b")


class TestDatabaseManagerFileBacked:
    def test_file_backed_persistence(self, tmp_path: Path) -> None:
        db_path = str(tmp_path / "test.db")
        with DatabaseManager(db_path) as db:
            db.execute_script("CREATE TABLE t (v INTEGER);")
            db.connection.execute("INSERT INTO t VALUES (42)")
            db.connection.commit()

        with DatabaseManager(db_path) as db:
            rows = db.execute_query("SELECT v FROM t")
            assert rows[0]["v"] == 42

    def test_execute_update_persists_across_connections(self, tmp_path: Path) -> None:
        db_path = str(tmp_path / "update_persist.db")
        with DatabaseManager(db_path) as db:
            db.execute_script("CREATE TABLE t (id INTEGER, val TEXT);")
            assert db.execute_update("INSERT INTO t VALUES (?, ?)", (1, "a")) == 1
            assert db.execute_update("INSERT INTO t VALUES (?, ?)", (2, "b")) == 1
            assert db.execute_update("UPDATE t SET val = ? WHERE id = ?", ("c", 1)) == 1

        with DatabaseManager(db_path) as db:
            rows = db.execute_query("SELECT id, val FROM t ORDER BY id")
            assert [(r["id"], r["val"]) for r in rows] == [(1, "c"), (2, "b")]
