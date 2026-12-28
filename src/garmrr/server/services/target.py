"""What the agent was woken for: a pull request at one commit, whether that needs a review, and what was asked."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from garmrr.agent.history import History
from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services.conversation import Ask


@dataclass(frozen=True)
class Target:
    pull: PullRequest
    store: Reviews
    pr: dict[str, Any]
    publish: bool
    token: Callable
    request: int
    reviews: list
    overview: dict | None
    commits: bool = True
    ask: Ask | None = None
    listen: Callable | None = None
    history: History | None = None
    talk: list = field(default_factory=list)

    @property
    def sha(self):
        return self.pr["head"]["sha"]

    @property
    def base(self):
        return self.pr["base"]["sha"]

    @property
    def scope(self):
        return f"{self.publish}:{self.pull.path}"

    @property
    def key(self):
        return f"{self.scope}:{self.sha}:{self.request}"

    @property
    def run_id(self):
        return f"manual:{self.scope}:{self.request}"

    @property
    def marker(self):
        return f"<!-- garmrr:{self.sha}:{self.request} -->"

    @property
    def shown(self):
        return (self.overview or {}).get("body") or ""
