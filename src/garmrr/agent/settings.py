"""What the agent may use: its model and the limits in runs.yaml. A repository cannot change these."""

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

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

    def stage_model(self, stage, default):
        override = policy().stages.get(stage)
        selected = override.model_id if override and "model" in override.model_fields_set else default
        return os.getenv("REVIEW_MODEL_" + stage.upper()) or selected


STAGES = ("review", "answer")


class StrictConfig(BaseModel, extra="forbid", strict=True, allow_inf_nan=False):
    pass


class Budget(StrictConfig):
    max_turns: PositiveInt | None = None
    max_tool_calls: PositiveInt | None = None
    max_tokens: PositiveInt | None = None
    max_runtime_seconds: PositiveFloat | None = None
    tool_result_max_chars: PositiveInt | None = 32000
    max_parallel_tool_calls: PositiveInt = 3


class Stage(Budget):
    provider: str = Field(default="openai", pattern=r"^[a-zA-Z0-9_-]+$")
    model: str = Field(default="gpt-5.4-mini", pattern=r"^\S+$")
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh"] | None = None

    @property
    def model_id(self):
        return f"{self.provider}:{self.model}"


class PullRequestLimits(StrictConfig):
    patch_chars: PositiveInt | None = 800000
    review_seconds: PositiveFloat | None = 1800


class SandboxLimits(StrictConfig):
    commands: PositiveInt | None = None
    lifetime_seconds: PositiveInt = 2400
    workspace_seconds: PositiveInt = 3600
    command_seconds: PositiveInt = 60


class McpServer(StrictConfig):
    url: str = Field(pattern=r"^(https://|http://(localhost|127\.0\.0\.1)[:/])\S+$")
    key: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]*_(KEY|TOKEN|SECRET)$")
    tools: list[str] = Field(min_length=1)


class RunPolicy(StrictConfig):
    defaults: Stage = Stage()
    stages: dict[Literal["review", "answer"], Stage] = {}
    worker: PullRequestLimits = PullRequestLimits()
    sandbox: SandboxLimits = SandboxLimits()
    subagents: NonNegativeInt | None = 6
    profile_models: list[str] = []
    mcp: dict[str, McpServer] = {}
    repository_bytes: PositiveInt | None = None
    tool_output_bytes: PositiveInt | None = 32000
    model_call_seconds: PositiveFloat | None = 120

    def model_post_init(self, context):
        for name, cfg in [("defaults", self.defaults), *self.stages.items()]:
            if ("provider" in cfg.model_fields_set) != ("model" in cfg.model_fields_set):
                raise ValueError(f"{name} requires provider and model together")

    def allowed(self, model):
        return model if model in self.profile_models else None

    def effort(self, stage):
        override = self.stages.get(stage)
        if override and "reasoning_effort" in override.model_fields_set:
            return override.reasoning_effort
        return self.defaults.reasoning_effort

    def limits(self, stage):
        override = self.stages.get(stage)
        values = self.defaults.model_dump(include=set(Budget.model_fields))
        if override:
            values.update(override.model_dump(include=set(Budget.model_fields), exclude_unset=True))
        return values


@lru_cache(maxsize=8)
def read_policy(path):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    worker = data.get("worker") if isinstance(data, dict) else None
    for section, key in ((data, "request_chars"), (worker, "batches"), (worker, "context_files")):
        if isinstance(section, dict) and key in section:
            del section[key]
            logging.getLogger(__name__).warning("%s no longer does anything. Remove it from %s", key, path)
    return RunPolicy.model_validate(data)


def policy():
    source = os.getenv("GARMRR_RUN_CONFIG")
    return read_policy(Path(source) if source else Path(__file__).with_name("runs.yaml"))
