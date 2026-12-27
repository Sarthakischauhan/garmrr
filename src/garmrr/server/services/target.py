"""The commit under review: its pull request, what was asked and the names it is remembered by."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.models.commands import focus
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
    questions: tuple | list = ()
    ask: Ask | None = None
    listen: Callable | None = None

    @property
    def focus(self):
        return "\n".join(focus(c["body"]) for c in self.questions)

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
