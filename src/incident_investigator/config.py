from __future__ import annotations

import os

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Config(BaseModel):
    model_config = ConfigDict(frozen=True)

    incident_db_path: str
    max_diagnostic_rounds: int = Field(gt=0)
    max_tool_executions: int = Field(gt=0)
    llm_model: str

    @field_validator("incident_db_path", "llm_model")
    @classmethod
    def _require_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty or whitespace")
        return stripped


def _parse_int_env(name: str, default: str) -> int:
    raw = os.environ.get(name, default)
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid {name}: expected an integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"Invalid {name}: must be greater than 0, got {value}")
    return value


def _parse_str_env(name: str, default: str) -> str:
    raw = os.environ.get(name, default).strip()
    if not raw:
        raise ValueError(f"Invalid {name}: must not be empty or whitespace")
    return raw


def get_config() -> Config:
    return Config(
        incident_db_path=_parse_str_env("INCIDENT_DB_PATH", "data/incident_data.db"),
        max_diagnostic_rounds=_parse_int_env("MAX_DIAGNOSTIC_ROUNDS", "3"),
        max_tool_executions=_parse_int_env("MAX_TOOL_EXECUTIONS", "10"),
        llm_model=_parse_str_env("LLM_MODEL", "gpt-4o"),
    )
