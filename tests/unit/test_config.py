from __future__ import annotations

import pytest
from pydantic import ValidationError

from incident_investigator.config import get_config

_CONFIG_ENV_VARS = (
    "INCIDENT_DB_PATH",
    "MAX_DIAGNOSTIC_ROUNDS",
    "MAX_TOOL_EXECUTIONS",
    "LLM_MODEL",
)


@pytest.fixture(autouse=True)
def _clear_config_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _CONFIG_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


class TestGetConfig:
    def test_defaults_when_env_absent(self) -> None:
        config = get_config()

        assert config.incident_db_path == "data/incident_data.db"
        assert config.max_diagnostic_rounds == 3
        assert config.max_tool_executions == 10
        assert config.llm_model == "gpt-4o"

    def test_env_overrides(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("INCIDENT_DB_PATH", "/tmp/test.db")
        monkeypatch.setenv("MAX_DIAGNOSTIC_ROUNDS", "5")
        monkeypatch.setenv("MAX_TOOL_EXECUTIONS", "20")
        monkeypatch.setenv("LLM_MODEL", "gpt-3.5-turbo")

        config = get_config()

        assert config.incident_db_path == "/tmp/test.db"
        assert config.max_diagnostic_rounds == 5
        assert config.max_tool_executions == 20
        assert config.llm_model == "gpt-3.5-turbo"

    def test_config_is_frozen(self) -> None:
        config = get_config()
        with pytest.raises(ValidationError):
            config.llm_model = "different"  # type: ignore[misc]

    def test_partial_env_overrides(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LLM_MODEL", "custom-model")

        config = get_config()

        assert config.incident_db_path == "data/incident_data.db"
        assert config.max_diagnostic_rounds == 3
        assert config.max_tool_executions == 10
        assert config.llm_model == "custom-model"

    @pytest.mark.parametrize("var", ["INCIDENT_DB_PATH", "LLM_MODEL"])
    @pytest.mark.parametrize("value", ["", "   "])
    def test_rejects_blank_string_env_vars(self, monkeypatch: pytest.MonkeyPatch, var: str, value: str) -> None:
        monkeypatch.setenv(var, value)
        with pytest.raises(ValueError, match=var):
            get_config()

    @pytest.mark.parametrize("var", ["MAX_DIAGNOSTIC_ROUNDS", "MAX_TOOL_EXECUTIONS"])
    @pytest.mark.parametrize("value", ["", "abc", "0", "-1"])
    def test_rejects_invalid_int_env_vars(self, monkeypatch: pytest.MonkeyPatch, var: str, value: str) -> None:
        monkeypatch.setenv(var, value)
        with pytest.raises(ValueError, match=var):
            get_config()
