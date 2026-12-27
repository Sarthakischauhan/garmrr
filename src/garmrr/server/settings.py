"""What the server adds to the settings of the agent: whether it posts, where code
may run, how many reviews run at once and where the Worker is."""

import os

from pydantic import Field

from garmrr.agent import settings


class Settings(settings.Settings):
    publish: bool = False
    repo_tools: bool = False
    backend: str = Field(default="snapshot", pattern="^(snapshot|docker|sprites)$")
    workers: int = 1
    edge: str | None = None

    @classmethod
    def load(cls):
        worker = os.getenv("COORDINATOR_URL", "")
        return cls(
            **settings.Settings.load().model_dump(),
            publish=os.getenv("PUBLISH") == "true",
            repo_tools=os.getenv("REPO_TOOLS") == "true",
            backend=os.getenv("EXECUTION_BACKEND", "snapshot"),
            workers=os.getenv("REVIEW_WORKERS", "1"),
            edge=worker.rstrip("/") if worker.startswith("https://") else None,
        )
