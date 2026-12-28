"""One piece of work from the queue."""

from typing import Literal, NamedTuple


class Job(NamedTuple):
    installation: int
    repo: str
    number: int
    kind: Literal["review", "question", "comment", "steer", "recount", "closed"]

    @property
    def talks(self):
        """A question mentions garmrr, a comment replies in a thread. Either is a steer while garmrr works on the pull request."""
        return self.kind in ("question", "comment", "steer")
