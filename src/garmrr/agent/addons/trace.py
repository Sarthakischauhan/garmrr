"""Follow one Symphony session live: a log line and a Langfuse observation per model turn and tool call.

Observations are exported as they end, so a session that hangs or is killed still shows what it did.
"""

import json
import sys
import time
from datetime import UTC, datetime

from core_harness import Addon

from garmrr.agent.models.usage import input_use
from garmrr.agent.tracing import SHARED_CHARS, annotate, start

ENDED = {"run_failed", "run_cancelled", "run_limit_exceeded"}
HIDDEN = {"provider_state", "tool_call_metadata"}
COUNTED = ("prompt_tokens", "completion_tokens", "reasoning_tokens", "total_tokens", "cache_read_tokens", "cache_write_tokens")
RESULT_CHARS = 1000


class Trace(Addon):
    name = "trace"

    def __init__(self, profile=None):
        self.profile = profile
        self.used = dict.fromkeys(COUNTED, 0)
        self.messages, self.seen = [], 0
        self.turn, self.tools = None, {}
        self.reset()

    @property
    def who(self):
        return {"profile": self.profile} if self.profile else {}

    def reset(self):
        self.text, self.thinking, self.calls, self.results = "", "", {}, 0
        self.first_token = None
        self.usage = dict.fromkeys(COUNTED, 0)

    def attach(self, harness):
        self.id, self.effort = harness.session_id[:8], harness.reasoning_effort
        self.model = harness.model_id.partition(":")[2]
        self.agent_id = harness.agent_id
        harness.sink.subscribe(self.event)

    async def before_turn(self, *, messages, **_):
        self.messages = messages

    async def on_compact(self, **_):
        self.seen = 0

    def event(self, name, payload):
        if payload.get("agent_id") != self.agent_id:
            return
        if handler := getattr(self, "on_" + name, None):
            handler(payload)
        elif name in ENDED:
            self.abort(payload.get("limit") or payload.get("error_type") or name)

    def say(self, text):
        print(f"session {self.id}{f' {self.profile}' if self.profile else ''} {text}", file=sys.stderr, flush=True)

    def on_turn_started(self, payload):
        self.reset()
        self.started = time.monotonic()
        new = [m.model_dump(mode="json", exclude_none=True, exclude=HIDDEN) for m in self.messages[self.seen:]]
        self.seen = len(self.messages) + 1
        self.turn = start("garmrr.turn", "generation", turn=payload["turn"], messages_in_context=len(self.messages),
                          **self.who)
        annotate(self.turn, input=new, model=self.model,
                 parameters={"reasoning_effort": self.effort} if self.effort else None)

    def answering(self):
        self.first_token = self.first_token or datetime.now(UTC)

    def on_reasoning_delta(self, payload):
        self.answering()
        self.thinking += payload["delta"]

    def on_text_delta(self, payload):
        self.answering()
        self.text += payload["delta"]

    def on_tool_call_started(self, payload):
        self.answering()
        self.calls[payload["tool_call_id"]] = {"name": payload["tool_name"], "arguments": ""}

    def on_tool_call_delta(self, payload):
        self.calls.setdefault(payload["tool_call_id"], {"arguments": ""})["arguments"] += payload["delta"]

    def on_tool_call_arguments(self, payload):
        self.calls.setdefault(payload["tool_call_id"], {})["arguments"] = payload["arguments"]

    def on_usage(self, payload):
        for name in self.usage:
            self.usage[name] += payload.get(name) or 0
            self.used[name] += payload.get(name) or 0

    def on_model_retry_scheduled(self, payload):
        self.say(f"model retry {payload.get('attempt')}: {payload.get('reason')}")
        if payload.get("resets_stream"):
            self.used = {name: number - self.usage[name] for name, number in self.used.items()}
            self.reset()

    def on_response_interrupted(self, payload):
        annotate(self.turn, level="WARNING", message=payload["reason"])

    def on_turn_completed(self, payload):
        self.say(f"turn {payload['turn']} took {time.monotonic() - self.started:.1f}s, "
                 f"{self.usage['prompt_tokens']} tokens in ({input_use(self.usage).get('cache_hit_rate', 0):.0%} cached), "
                 f"{self.usage['completion_tokens']} out "
                 f"({self.usage['reasoning_tokens']} thinking), "
                 f"calls: {', '.join(c.get('name') or '?' for c in self.calls.values()) or 'none'}")
        self.end_turn()

    def end_turn(self, **outcome):
        if self.turn is None:
            return
        cached, written = self.usage["cache_read_tokens"], self.usage["cache_write_tokens"]
        usage = {"input": max(0, self.usage["prompt_tokens"] - cached - written),
                 "input_cached_tokens": cached, "input_cache_creation": written,
                 "output": self.usage["completion_tokens"]}
        output = {"text": self.text, "tool_calls": list(self.calls.values())}
        if self.thinking:
            output["thinking"] = self.thinking
        metadata = {k: v for k, v in input_use(self.usage).items() if k == "cache_hit_rate"}
        if self.usage["reasoning_tokens"]:
            metadata["thinking_tokens"] = self.usage["reasoning_tokens"]
        annotate(self.turn, output=output, usage={k: v for k, v in usage.items() if v}, first_token=self.first_token,
                 metadata=metadata, **outcome)
        self.turn.end()
        self.turn = None

    def on_tool_execution_started(self, payload):
        tool = start(payload["tool_name"], "tool", tool_call_id=payload["tool_call_id"], **self.who)
        annotate(tool, input=payload["arguments"])
        self.tools[payload["tool_call_id"]] = tool

    def on_tool_execution_completed(self, payload):
        status, result = payload["status"], payload["result"]
        refused = status == "success" and result.startswith("refused:")
        self.say(f"tool {payload['tool_name']} {'refused' if refused else status} in {payload['duration_ms']}ms")
        tool = self.tools.pop(payload["tool_call_id"], None)
        if status != "success":
            annotate(tool, level="ERROR", message=status)
        elif refused:
            annotate(tool, level="WARNING", message="refused")
        self.results += len(json.dumps(result, ensure_ascii=False))
        shown_next = payload["tool_call_id"] in self.calls
        if shown_next and len(result) > RESULT_CHARS and self.results <= SHARED_CHARS:
            result = f"{len(result)} characters, in the input of the next turn"
        annotate(tool, output=result)
        if tool is not None:
            tool.end()

    def abort(self, reason):
        self.say(f"stopped: {reason}")
        self.end_turn(level="ERROR", message=reason)
        for tool in self.tools.values():
            if tool is not None:
                annotate(tool, level="ERROR", message=reason)
                tool.end()
        self.tools.clear()
