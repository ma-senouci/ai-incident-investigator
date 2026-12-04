from __future__ import annotations

import re
from pathlib import Path

import pytest

from incident_investigator.database import DatabaseManager
from incident_investigator.scenarios import ALERT_PAYLOADS, GROUND_TRUTHS
from incident_investigator.schemas import ApplicationLog, DatabaseLog, SystemMetric
from incident_investigator.seed_db import seed_database, seed_with_manager

ISO_UTC_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
TABLES = ("application_logs", "database_logs", "system_metrics")
SCENARIOS = ("db_connection", "api_latency", "memory_leak")


def _dump_all_tables(db: DatabaseManager) -> dict[str, list[dict[str, object]]]:
    return {table: [dict(row) for row in db.execute_query(f"SELECT * FROM {table} ORDER BY id")] for table in TABLES}


class TestSchemaAndIndexes:
    def test_tables_and_columns_match_schemas(self) -> None:
        expected_columns = {
            "application_logs": set(ApplicationLog.model_fields.keys()),
            "database_logs": set(DatabaseLog.model_fields.keys()),
            "system_metrics": set(SystemMetric.model_fields.keys()),
        }
        with DatabaseManager(":memory:") as db:
            seed_with_manager(db)
            existing_tables = {
                row["name"]
                for row in db.execute_query(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            assert existing_tables == set(TABLES)

            for table, expected_cols in expected_columns.items():
                cols = {row["name"] for row in db.execute_query(f"PRAGMA table_info({table})")}
                assert cols == expected_cols

    def test_scenario_timestamp_indexes_exist(self) -> None:
        with DatabaseManager(":memory:") as db:
            seed_with_manager(db)
            for table in TABLES:
                indexes = db.execute_query(f"PRAGMA index_list({table})")
                indexed_column_sets = []
                for idx in indexes:
                    idx_cols = [col["name"] for col in db.execute_query(f"PRAGMA index_info({idx['name']})")]
                    indexed_column_sets.append(idx_cols)
                assert ["scenario_id", "timestamp"] in indexed_column_sets


class TestInMemorySeeding:
    def test_seed_with_manager_returns_counts_and_populates_rows(self) -> None:
        with DatabaseManager(":memory:") as db:
            counts = seed_with_manager(db)
            assert set(counts.keys()) == set(TABLES)
            for table in TABLES:
                assert counts[table] > 0
                actual = db.execute_query(f"SELECT COUNT(*) AS cnt FROM {table}")[0]["cnt"]
                assert actual == counts[table]

    def test_reseed_with_manager_resets_without_duplicates(self) -> None:
        with DatabaseManager(":memory:") as db:
            first_counts = seed_with_manager(db)
            first_dump = _dump_all_tables(db)

            second_counts = seed_with_manager(db)
            second_dump = _dump_all_tables(db)

            assert second_counts == first_counts
            assert second_dump == first_dump

    def test_seed_with_manager_raises_when_not_connected(self) -> None:
        db = DatabaseManager(":memory:")
        with pytest.raises(RuntimeError, match="not connected"):
            seed_with_manager(db)


class TestFileBackedSeeding:
    def test_seed_database_creates_parent_dirs_and_db(self, tmp_path: Path) -> None:
        target = tmp_path / "nested" / "dir" / "incident.db"
        result = seed_database(str(target))

        assert result == target
        assert target.exists()

        with DatabaseManager(str(target)) as db:
            for table in TABLES:
                count = db.execute_query(f"SELECT COUNT(*) AS cnt FROM {table}")[0]["cnt"]
                assert count > 0

    def test_seed_database_replaces_existing_file_without_stale_rows(self, tmp_path: Path) -> None:
        target = tmp_path / "existing.db"
        with DatabaseManager(str(target)) as db:
            db.execute_script(
                """
                CREATE TABLE stale_table (id INTEGER PRIMARY KEY, note TEXT);
                INSERT INTO stale_table (note) VALUES ('old');
                CREATE TABLE application_logs (
                    id INTEGER PRIMARY KEY,
                    scenario_id TEXT,
                    timestamp TEXT,
                    severity TEXT,
                    service TEXT,
                    endpoint TEXT,
                    message TEXT,
                    request_id TEXT
                );
                INSERT INTO application_logs VALUES (999, 'stale', '2020-01-01T00:00:00Z', 'INFO', 's', '/', 'm', 'r');
                """
            )

        seed_database(str(target))

        with DatabaseManager(str(target)) as db:
            tables = {
                row["name"]
                for row in db.execute_query(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            assert tables == set(TABLES)
            stale_rows = db.execute_query("SELECT * FROM application_logs WHERE scenario_id = 'stale'")
            assert stale_rows == []

    def test_seed_database_failure_preserves_existing_file_and_cleans_temp(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target = tmp_path / "protected.db"
        with DatabaseManager(str(target)) as db:
            db.execute_script("CREATE TABLE marker (val TEXT); INSERT INTO marker VALUES ('keep');")

        def failing_seed(db: DatabaseManager) -> dict[str, int]:
            raise RuntimeError("simulated seeding failure")

        monkeypatch.setattr("incident_investigator.seed_db.seed_with_manager", failing_seed)

        with pytest.raises(RuntimeError, match="simulated seeding failure"):
            seed_database(str(target))

        with DatabaseManager(str(target)) as db:
            rows = db.execute_query("SELECT val FROM marker")
            assert [r["val"] for r in rows] == ["keep"]

        leftover_files = [p.name for p in tmp_path.iterdir()]
        assert leftover_files == ["protected.db"]

    def test_seed_database_uses_incident_db_path_env_offline(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        configured_path = tmp_path / "env_data" / "custom.db"
        monkeypatch.setenv("INCIDENT_DB_PATH", str(configured_path))
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)

        result = seed_database()
        assert result == configured_path
        assert configured_path.exists()

    def test_seed_database_uses_default_config_path_when_env_unset(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("INCIDENT_DB_PATH", raising=False)
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)

        result = seed_database()
        assert result == Path("data/incident_data.db")
        assert (tmp_path / "data" / "incident_data.db").exists()

    @pytest.mark.parametrize("invalid_path", ["", "   ", ":memory:", "  :memory:  "])
    def test_seed_database_rejects_invalid_paths(self, invalid_path: str) -> None:
        with pytest.raises(ValueError, match="Invalid file-backed database path"):
            seed_database(invalid_path)

    def test_seed_database_removes_preexisting_sidecars(self, tmp_path: Path) -> None:
        target = tmp_path / "with_sidecars.db"
        target.write_bytes(b"old-db")
        sidecars = [Path(f"{target}{suffix}") for suffix in ("-wal", "-shm", "-journal")]
        for sidecar in sidecars:
            sidecar.write_bytes(b"stale-sidecar")

        seed_database(str(target))

        assert target.exists()
        for sidecar in sidecars:
            assert not sidecar.exists()


class TestDeterminismIsolationAndValidation:
    def test_two_file_runs_and_memory_run_are_identical(self, tmp_path: Path) -> None:
        path_a = tmp_path / "a.db"
        path_b = tmp_path / "b.db"
        seed_database(str(path_a))
        seed_database(str(path_b))

        with DatabaseManager(str(path_a)) as db_a, DatabaseManager(str(path_b)) as db_b:
            dump_a = _dump_all_tables(db_a)
            dump_b = _dump_all_tables(db_b)

        with DatabaseManager(":memory:") as db_mem:
            seed_with_manager(db_mem)
            dump_mem = _dump_all_tables(db_mem)

        assert dump_a == dump_b
        assert dump_a == dump_mem

    def test_all_rows_validate_against_pydantic_models_and_utc_format(self) -> None:
        with DatabaseManager(":memory:") as db:
            seed_with_manager(db)

            for row in db.execute_query("SELECT * FROM application_logs"):
                model = ApplicationLog(**dict(row))
                assert ISO_UTC_PATTERN.match(model.timestamp)

            for row in db.execute_query("SELECT * FROM database_logs"):
                model = DatabaseLog(**dict(row))
                assert ISO_UTC_PATTERN.match(model.timestamp)

            for row in db.execute_query("SELECT * FROM system_metrics"):
                model = SystemMetric(**dict(row))
                assert ISO_UTC_PATTERN.match(model.timestamp)

    def test_scenario_isolation_across_all_tables(self) -> None:
        with DatabaseManager(":memory:") as db:
            seed_with_manager(db)
            for table in TABLES:
                distinct_scenarios = {
                    row["scenario_id"] for row in db.execute_query(f"SELECT DISTINCT scenario_id FROM {table}")
                }
                assert distinct_scenarios == set(SCENARIOS)

                for scenario_id in SCENARIOS:
                    rows = db.execute_query(
                        f"SELECT * FROM {table} WHERE scenario_id = ?",
                        (scenario_id,),
                    )
                    assert len(rows) > 0
                    assert all(row["scenario_id"] == scenario_id for row in rows)


class TestScenarioEvidenceAndTimelines:
    def test_db_connection_evidence_and_timeline(self) -> None:
        assert "db_connection" in GROUND_TRUTHS
        assert ALERT_PAYLOADS["db_connection"]["triggered_at"] == "2024-01-15T14:30:00Z"

        with DatabaseManager(":memory:") as db:
            seed_with_manager(db)
            app_rows = db.execute_query(
                "SELECT * FROM application_logs WHERE scenario_id = ? ORDER BY timestamp",
                ("db_connection",),
            )
            db_rows = db.execute_query(
                "SELECT * FROM database_logs WHERE scenario_id = ? ORDER BY timestamp",
                ("db_connection",),
            )
            metric_rows = db.execute_query(
                "SELECT * FROM system_metrics WHERE scenario_id = ? ORDER BY timestamp",
                ("db_connection",),
            )

        pre_rotation_info = [r for r in app_rows if r["timestamp"] < "2024-01-15T14:20:00Z" and r["severity"] == "INFO"]
        assert len(pre_rotation_info) >= 3

        rotation_logs = [
            r
            for r in app_rows
            if r["timestamp"] == "2024-01-15T14:20:00Z" and "credential rotation" in r["message"].lower()
        ]
        assert len(rotation_logs) >= 1

        app_error_messages = [
            r["message"]
            for r in app_rows
            if r["timestamp"] >= "2024-01-15T14:20:00Z" and r["severity"] in {"WARNING", "ERROR"}
        ]
        db_error_details = [r["error_details"] or "" for r in db_rows]
        app_error_text = "\n".join(app_error_messages)
        db_error_text = "\n".join(db_error_details)
        assert "Authentication failed for user 'app_service'" in app_error_text
        assert "Connection refused on port 5432" in app_error_text
        assert "Authentication failed for user 'app_service'" in db_error_text
        assert "Connection refused on port 5432" in db_error_text
        assert all(r["timestamp"] <= "2024-01-15T14:30:00Z" for r in app_rows)

        cpu_values = [r["value"] for r in metric_rows if r["metric_name"] == "cpu"]
        mem_values = [r["value"] for r in metric_rows if r["metric_name"] == "memory"]
        assert cpu_values and max(cpu_values) < 50.0
        assert mem_values and max(mem_values) < 60.0

    def test_api_latency_evidence_and_correlation(self) -> None:
        assert ALERT_PAYLOADS["api_latency"]["triggered_at"] == "2024-01-15T10:15:00Z"

        with DatabaseManager(":memory:") as db:
            seed_with_manager(db)
            app_rows = db.execute_query(
                "SELECT * FROM application_logs WHERE scenario_id = ? ORDER BY timestamp",
                ("api_latency",),
            )
            db_rows = db.execute_query(
                "SELECT * FROM database_logs WHERE scenario_id = ? ORDER BY timestamp",
                ("api_latency",),
            )
            metric_rows = db.execute_query(
                "SELECT * FROM system_metrics WHERE scenario_id = ? ORDER BY timestamp",
                ("api_latency",),
            )

        baseline_info = [r for r in app_rows if r["timestamp"] < "2024-01-15T09:45:00Z" and r["severity"] == "INFO"]
        assert len(baseline_info) >= 3

        slow_db_rows = [r for r in db_rows if r["duration_ms"] > 5000.0]
        assert len(slow_db_rows) >= 5
        assert any("missing index" in (r["error_details"] or "").lower() for r in slow_db_rows)

        app_by_req_id = {r["request_id"]: r for r in app_rows}
        correlated_endpoints = set()
        for slow_db in slow_db_rows:
            app_match = app_by_req_id.get(slow_db["correlation_id"])
            assert app_match is not None
            assert app_match["severity"] in {"WARNING", "ERROR"}
            correlated_endpoints.add(app_match["endpoint"])
        assert {"/api/users", "/api/orders"}.issubset(correlated_endpoints)
        assert all(r["timestamp"] <= "2024-01-15T10:15:00Z" for r in app_rows)
        assert all(r["timestamp"] <= "2024-01-15T10:15:00Z" for r in db_rows)
        assert all(r["timestamp"] <= "2024-01-15T10:15:00Z" for r in metric_rows)

        cpu_values = [r["value"] for r in metric_rows if r["metric_name"] == "cpu"]
        mem_values = [r["value"] for r in metric_rows if r["metric_name"] == "memory"]
        assert cpu_values and max(cpu_values) < 50.0
        assert mem_values and max(mem_values) < 60.0

    def test_memory_leak_evidence_and_timeline(self) -> None:
        assert ALERT_PAYLOADS["memory_leak"]["triggered_at"] == "2024-01-15T18:45:00Z"

        with DatabaseManager(":memory:") as db:
            seed_with_manager(db)
            app_rows = db.execute_query(
                "SELECT * FROM application_logs WHERE scenario_id = ? ORDER BY id",
                ("memory_leak",),
            )
            db_rows = db.execute_query(
                "SELECT * FROM database_logs WHERE scenario_id = ? ORDER BY timestamp",
                ("memory_leak",),
            )
            metric_rows = db.execute_query(
                "SELECT * FROM system_metrics WHERE scenario_id = ? ORDER BY timestamp",
                ("memory_leak",),
            )

        app_timestamps = [r["timestamp"] for r in app_rows]
        assert app_timestamps == sorted(app_timestamps)
        assert all(r["timestamp"] <= "2024-01-15T18:45:00Z" for r in app_rows)
        assert all(r["timestamp"] <= "2024-01-15T18:45:00Z" for r in db_rows)
        assert all(r["timestamp"] <= "2024-01-15T18:45:00Z" for r in metric_rows)

        worker_memory = [r["value"] for r in metric_rows if r["host"] == "worker-3" and r["metric_name"] == "memory"]
        assert len(worker_memory) >= 10
        assert worker_memory[0] <= 25.0
        assert worker_memory[-1] > 95.0
        assert all(b > a for a, b in zip(worker_memory, worker_memory[1:]))

        worker_cpu = [r["value"] for r in metric_rows if r["host"] == "worker-3" and r["metric_name"] == "cpu"]
        assert worker_cpu and max(worker_cpu) - min(worker_cpu) < 5.0

        req_rates = [r["value"] for r in metric_rows if r["host"] == "worker-3" and r["metric_name"] == "request_rate"]
        assert req_rates and max(req_rates) - min(req_rates) < 2.0

        oom_logs = [
            r
            for r in app_rows
            if r["service"] == "worker-service" and r["severity"] == "ERROR" and "oom killer" in r["message"].lower()
        ]
        assert len(oom_logs) == 3
        assert len(db_rows) > 0
