"""What the agent may use: its model and the limits in runs.yaml. A repository cannot change these."""

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

import yaml
from core_ai import find_provider
from pydantic import BaseModel, Field, NonNegativeInt, PositiveFloat, PositiveInt


def provider_key_name(provider, values):
    spec = find_provider(provider)
    if spec is None:
        return provider.upper() + "_API_KEY"
    names = (spec.env_key, *spec.env_aliases)
    return next((name for name in names if (values.get(name) or "").strip()), spec.env_key)


class Settings(BaseModel):
    model: str = "openai:gpt-5.4-mini"
    session_dir: Path | None = None

    @classmethod
    def load(cls):
        return cls(
            model=os.getenv("REVIEW_MODEL") or policy().defaults.model_id,
            session_dir=os.getenv("SESSION_DIR") or None,
        )


class StrictConfig(BaseModel, extra="forbid", strict=True, allow_inf_nan=False):
    pass


class Budget(StrictConfig):
    max_turns: PositiveInt | None = None
    max_tool_calls: PositiveInt | None = None
    max_tokens: PositiveInt | None = None
    max_runtime_seconds: PositiveFloat | None = None
    tool_result_max_chars: PositiveInt | None = 32000
    max_parallel_tool_calls: PositiveInt = 3


class Defaults(Budget):
    provider: str = Field(default="openai", pattern=r"^[a-zA-Z0-9_-]+$")
    model: str = Field(default="gpt-5.4-mini", pattern=r"^\S+$")
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh"] | None = None

    @property
    def model_id(self):
        return f"{self.provider}:{self.model}"


class PullRequestLimits(StrictConfig):
    patch_chars: PositiveInt | None = 800000
    review_seconds: PositiveFloat | None = 1800


Host = Annotated[str, Field(pattern=r"^(\*\.)?([a-z0-9-]+\.)+[a-z][a-z0-9-]*$")]


class SandboxLimits(StrictConfig):
    commands: PositiveInt | None = None
    lifetime_seconds: PositiveInt = 2400
    workspace_seconds: PositiveInt = 3600
    command_seconds: PositiveInt = 60
    hosts: tuple[Host, ...] = Field(default=(), strict=False)
    image: str = Field(default="python:3.12-slim", pattern=r"^[a-z0-9][\w./:@-]*$")


class EventLimits(StrictConfig):
    agents: PositiveInt = 3
    max_turns: PositiveInt = 20
    seconds: PositiveInt = 300
    patch_chars: PositiveInt = 60000


class McpServer(StrictConfig):
    url: str = Field(pattern=r"^(https://|http://(localhost|127\.0\.0\.1)[:/])\S+$")
    key: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]*_(KEY|TOKEN|SECRET)$")
    tools: list[str] = Field(min_length=1)


class RunPolicy(StrictConfig):
    defaults: Defaults = Defaults()
    worker: PullRequestLimits = PullRequestLimits()
    sandbox: SandboxLimits = SandboxLimits()
    events: EventLimits = EventLimits()
    subagents: NonNegativeInt | None = 6
    profile_models: list[str] = []
    mcp: dict[str, McpServer] = {}
    repository_bytes: PositiveInt | None = None
    tool_output_bytes: PositiveInt | None = 32000
    model_call_seconds: PositiveFloat | None = 120

    def model_post_init(self, context):
        if ("provider" in self.defaults.model_fields_set) != ("model" in self.defaults.model_fields_set):
            raise ValueError("defaults requires provider and model together")

    def allowed(self, model):
        return model if model in self.profile_models else None

    def limits(self):
        return self.defaults.model_dump(include=set(Budget.model_fields))


@lru_cache(maxsize=8)
def read_policy(path):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    worker = data.get("worker") if isinstance(data, dict) else None
    for section, key in ((data, "request_chars"), (data, "stages"), (worker, "batches"), (worker, "context_files")):
        if isinstance(section, dict) and key in section:
            del section[key]
            logging.getLogger(__name__).warning("%s no longer does anything. Remove it from %s", key, path)
    return RunPolicy.model_validate(data)


def policy():
    source = os.getenv("GARMRR_RUN_CONFIG")
    return read_policy(Path(source) if source else Path(__file__).with_name("runs.yaml"))
