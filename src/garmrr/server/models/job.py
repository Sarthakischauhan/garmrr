"""One piece of work from the queue."""

from typing import Literal, NamedTuple


class Job(NamedTuple):
    installation: int
    repo: str
    number: int
    kind: Literal["review", "chat", "recount"]
