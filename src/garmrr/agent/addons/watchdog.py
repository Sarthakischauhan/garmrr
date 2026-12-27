"""Give each model call a time limit, then start it again.

Symphony gives up only when a connection is silent, so a call that never ends but keeps sending
something would hold the whole review.
"""

import asyncio
from contextlib import aclosing

from core_ai import StreamEvent
from core_harness import Addon, HarnessLimitExceeded

RETRIES = 2


class Watchdog(Addon):
    name = "watchdog"

    def __init__(self, seconds):
        self.seconds = seconds

    def attach(self, harness):
        if self.seconds:
            harness.registry.stream = watched(harness.registry.stream, self.seconds)


def watched(stream, seconds):
    async def events(*args, **options):
        now = asyncio.get_running_loop().time
        for attempt in range(1, RETRIES + 2):
            deadline, started = now() + seconds, False
            async with aclosing(stream(*args, **options)) as source:
                try:
                    while True:
                        async with asyncio.timeout_at(deadline):
                            event = await anext(source)
                        if event.type == "retry":
                            deadline = now() + (event.retry_after or 0) + seconds
                        else:
                            started = True
                        given = now()
                        yield event
                        deadline += now() - given
                except StopAsyncIteration:
                    return
                except TimeoutError:
                    pass
            if attempt <= RETRIES:
                yield StreamEvent(type="retry", retry_attempt=attempt, retry_reason=f"no complete answer in {seconds:g}s",
                                  retry_resets_stream=started)
        raise HarnessLimitExceeded("model_call_seconds", seconds, seconds)

    return events
