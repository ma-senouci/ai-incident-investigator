from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from incident_investigator.cli import main
from incident_investigator.database import DatabaseManager
from incident_investigator.scenarios import GROUND_TRUTHS

EXPECTED_SCENARIOS = set(GROUND_TRUTHS)
TABLES = ("application_logs", "database_logs", "system_metrics")
_ENV_VARS_TO_ISOLATE = (
    "INCIDENT_DB_PATH",
    "OPENAI_API_KEY",
    "MAX_DIAGNOSTIC_ROUNDS",
    "MAX_TOOL_EXECUTIONS",
    "LLM_MODEL",
)


@pytest.fixture(autouse=True)
def _isolate_cli_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _ENV_VARS_TO_ISOLATE:
        monkeypatch.delenv(var, raising=False)


def _assert_all_scenarios_seeded(db_path: Path) -> None:
    with DatabaseManager(str(db_path)) as db:
        for table in TABLES:
            rows = db.execute_query(f"SELECT DISTINCT scenario_id FROM {table}")
            assert {row["scenario_id"] for row in rows} == EXPECTED_SCENARIOS


def _run_seed_subprocess(db_path: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for var in _ENV_VARS_TO_ISOLATE:
        env.pop(var, None)
    env["INCIDENT_DB_PATH"] = db_path
    return subprocess.run(
        [sys.executable, "-m", "incident_investigator", "seed"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=30,
    )


class TestCliHelp:
    def test_no_subcommand_prints_help_and_returns_zero(self, capsys: pytest.CaptureFixture[str]) -> None:
        exit_code = main([])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.err == ""
        assert "python -m incident_investigator" in captured.out
        assert "seed" in captured.out
        assert "usage:" in captured.out.lower()

    def test_seed_help_prints_description(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["seed", "--help"])

        captured = capsys.readouterr()
        assert exc_info.value.code == 0
        assert captured.err == ""
        assert "INCIDENT_DB_PATH" in captured.out
        assert "deterministic scenario data" in captured.out.lower()


class TestCliSeed:
    def test_seed_creates_and_populates_database(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        db_path = tmp_path / "incident.db"
        monkeypatch.setenv("INCIDENT_DB_PATH", str(db_path))

        exit_code = main(["seed"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.err == ""
        assert str(db_path) in captured.out
        assert db_path.exists()
        _assert_all_scenarios_seeded(db_path)

    def test_seed_replaces_existing_database(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        db_path = tmp_path / "incident.db"
        monkeypatch.setenv("INCIDENT_DB_PATH", str(db_path))

        assert main(["seed"]) == 0
        with DatabaseManager(str(db_path)) as db:
            db.execute_update(
                "INSERT INTO application_logs "
                "(scenario_id, timestamp, severity, service, endpoint, message, request_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("stale", "2024-01-01T00:00:00Z", "INFO", "svc", "/x", "stale row", "req-0"),
            )

        capsys.readouterr()
        exit_code = main(["seed"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.err == ""
        assert str(db_path) in captured.out
        with DatabaseManager(str(db_path)) as db:
            stale = db.execute_query("SELECT id FROM application_logs WHERE scenario_id = ?", ("stale",))
            assert stale == []
        _assert_all_scenarios_seeded(db_path)

    def test_seed_invalid_db_path_returns_nonzero(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("INCIDENT_DB_PATH", ":memory:")

        exit_code = main(["seed"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert captured.out == ""
        assert "error seeding database" in captured.err.lower()

    def test_seed_os_error_returns_nonzero(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        blocker = tmp_path / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        monkeypatch.setenv("INCIDENT_DB_PATH", str(blocker / "incident.db"))

        exit_code = main(["seed"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert captured.out == ""
        assert "error seeding database" in captured.err.lower()

    def test_seed_sqlite_error_returns_nonzero(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def failing_seed(_db: DatabaseManager) -> dict[str, int]:
            raise sqlite3.OperationalError("simulated sqlite failure")

        monkeypatch.setenv("INCIDENT_DB_PATH", str(tmp_path / "incident.db"))
        monkeypatch.setattr("incident_investigator.seed_db.seed_with_manager", failing_seed)

        exit_code = main(["seed"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert captured.out == ""
        assert "error seeding database" in captured.err.lower()
        assert "simulated sqlite failure" in captured.err

    def test_module_entrypoint_executes_seed_offline(self, tmp_path: Path) -> None:
        db_path = tmp_path / "cli_subproc.db"
        proc = _run_seed_subprocess(str(db_path))

        assert proc.returncode == 0
        assert proc.stderr == ""
        assert str(db_path) in proc.stdout
        assert db_path.exists()
        _assert_all_scenarios_seeded(db_path)

    def test_module_entrypoint_propagates_nonzero_exit_code(self) -> None:
        proc = _run_seed_subprocess(":memory:")

        assert proc.returncode == 1
        assert proc.stdout == ""
        assert "error seeding database" in proc.stderr.lower()
