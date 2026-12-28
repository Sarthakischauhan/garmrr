import asyncio
import contextlib
import io
import json
import os
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from core_ai import ModelRegistry
from core_ai.types import StreamEvent
from core_harness import HarnessLimitExceeded, Tool
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON

from garmrr.agent import tracing
from garmrr.agent.agent import run
from garmrr.agent.session import review_files
from garmrr.agent.tracing import span
from garmrr.agent.version import agent_version
from garmrr.server.adapters.github.pull_request import PullRequest

SECRET = "ghp_" + "a1" * 15
FIELD = "langfuse.observation."
IDENTITY = ("langfuse.trace.name", "langfuse.session.id", "langfuse.user.id", "langfuse.trace.tags")


class Provider:
    def __init__(self, hang, reports):
        self.turns, self.hang, self.reports = 0, hang, reports

    async def stream(self, model, messages, tools=None, **options):
        self.turns += 1
        if self.turns <= self.reports:
            yield StreamEvent(type="reasoning_delta", delta="Maybe the key leaks: ")
            yield StreamEvent(type="reasoning_delta", delta=SECRET)
            yield StreamEvent(type="toolcall_start", tool_call_id="c1", tool_name="report")
            yield StreamEvent(type="toolcall_delta", tool_call_id="c1", delta=json.dumps({"code": SECRET}))
        else:
            if self.hang:
                await asyncio.sleep(30)
            yield StreamEvent(type="text_delta", delta="All done.")
        yield StreamEvent(type="usage", prompt_tokens=100, completion_tokens=7, reasoning_tokens=5, cache_read_tokens=40, total_tokens=107)
        yield StreamEvent(type="done")

    async def aclose(self):
        pass


class Tracing(unittest.IsolatedAsyncioTestCase):
    broken, answer = False, None

    async def trace(self, capture, hang=False, reports=1, outcome=None, **limits):
        exporter = self.exporter = InMemorySpanExporter()
        provider = TracerProvider(sampler=ALWAYS_ON)
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        registry = ModelRegistry()
        registry.register("fake", Provider(hang, reports))

        async def report(code):
            if self.broken:
                raise RuntimeError("disk full")
            return self.answer or "refused: " + code

        self.log = io.StringIO()
        with patch.dict(os.environ, LANGFUSE_CAPTURE_CONTENT=capture), \
                patch("garmrr.agent.tracing.tracer", return_value=provider.get_tracer("test")), \
                patch("core_ai.build_default_registry", return_value=registry), \
                contextlib.redirect_stderr(self.log), \
                contextlib.suppress(HarnessLimitExceeded), \
                span("garmrr.pull_request", "chain", **tracing.pull_request(PullRequest(None, "me/shop", 7), {"user": {"login": "ann"}}, False)):
            data = {"patch": "private code"}
            await run("fake:m", "Be careful.", data, [Tool(report)], limits, outcome=outcome)
        provider.shutdown()
        return exporter.get_finished_spans()

    async def test_each_turn_and_tool_call_has_input_and_output(self):
        spans = await self.trace("true")
        self.assertEqual([s.name for s in spans],
                         ["garmrr.turn", "report", "garmrr.turn", "garmrr.session", "garmrr.pull_request"])
        first, tool, last, session, _ = (s.attributes for s in spans)
        self.assertIn("private code", first[FIELD + "input"])
        self.assertIn("Be careful.", first[FIELD + "input"])
        self.assertIn("report", first[FIELD + "output"])
        self.assertEqual(json.loads(first[FIELD + "usage_details"]),
                         {"input": 60, "input_cached_tokens": 40, "output": 7})
        self.assertEqual(json.loads(first[FIELD + "output"])["thinking"], "Maybe the key leaks: REDACTED")
        self.assertEqual(first["thinking_tokens"], 5)
        self.assertEqual(first["cache_hit_rate"], 0.4)
        self.assertEqual([session[k] for k in ("input_tokens", "cached_input_tokens", "cache_hit_rate")], [200, 80, 0.4])
        self.assertIn("100 tokens in (40% cached), 7 out", self.log.getvalue())
        self.assertNotIn("thinking", json.loads(last[FIELD + "output"]))
        started = datetime.fromisoformat(first[FIELD + "completion_start_time"]).timestamp() * 1e9
        self.assertTrue(spans[0].start_time - 1e6 <= started <= spans[0].end_time)
        self.assertEqual((tool[FIELD + "type"], tool[FIELD + "level"]), ("tool", "WARNING"))
        self.assertIn("refused", tool[FIELD + "output"])
        self.assertIn("refused", last[FIELD + "input"])
        self.assertNotIn("private code", last[FIELD + "input"])
        self.assertIn("All done.", last[FIELD + "output"])
        self.assertIn("All done.", session[FIELD + "output"])
        for item in spans:
            self.assertEqual({k: item.attributes.get(k) for k in IDENTITY}, dict(zip(IDENTITY, (
                "garmrr.pull_request", "me/shop#7", "ann", ("dry_run", "repo:me/shop")))))
        self.assertEqual({s.parent.span_id for s in spans[:3]}, {spans[3].context.span_id})
        self.assertNotIn(SECRET, "".join(s.to_json() for s in spans))

    async def test_long_text_is_recorded_once(self):
        self.answer = "x = 1\n" * 1000
        first, tool, last, *_ = spans = await self.trace("true")
        self.assertEqual(tool.attributes[FIELD + "output"], "6000 characters, in the input of the next turn")
        self.assertIn(json.dumps(self.answer), last.attributes[FIELD + "input"])
        self.assertEqual([s.name for s in spans if "private code" in s.attributes.get(FIELD + "input", "")], ["garmrr.turn"])

    async def test_text_that_a_turn_may_cut_is_recorded_on_its_own_too(self):
        self.answer = "\"" * 1001
        with patch("garmrr.agent.addons.trace.SHARED_CHARS", 2000), patch("garmrr.agent.agent.SHARED_CHARS", 10):
            spans = await self.trace("true")
        self.assertEqual(spans[1].attributes[FIELD + "output"], self.answer)
        self.assertIn("private code", spans[3].attributes[FIELD + "input"])

    async def test_content_stays_out_unless_enabled(self):
        spans = await self.trace("")
        text = "".join(s.to_json() for s in spans) + self.log.getvalue()
        for private in ("private code", "Maybe the key", "Be careful.", "All done.", "me/shop", "ann\"", SECRET):
            self.assertNotIn(private, text)
        self.assertIn("tool report refused", self.log.getvalue())
        self.assertEqual({s.attributes["langfuse.session.id"] for s in spans}, {tracing.private("me/shop#7")})
        self.assertEqual({s.attributes["langfuse.version"] for s in spans}, {agent_version()})
        self.assertIn(FIELD + "usage_details", spans[0].attributes)

    async def test_repeated_refusals_end_the_session(self):
        spans = await self.trace("true", reports=50)
        self.assertEqual([s.name for s in spans].count("report"), 8)
        self.assertIn("stopped: refused_calls", self.log.getvalue())

    async def test_a_session_that_runs_out_of_time_shows_where(self):
        spans = await self.trace("true", hang=True, outcome=dict, max_runtime_seconds=0.3)
        self.assertEqual([s.name for s in spans],
                         ["garmrr.turn", "report", "garmrr.turn", "garmrr.session", "garmrr.pull_request"])
        self.assertEqual(spans[2].attributes[FIELD + "status_message"], "max_runtime_seconds")
        self.assertIn("stopped: max_runtime_seconds", self.log.getvalue())
        self.assertEqual((spans[3].attributes["input_tokens"], spans[3].attributes["cache_hit_rate"]), (100, 0.4))

    async def test_a_limit_between_turns_counts_each_turn_once(self):
        spans = await self.trace("true", reports=50, outcome=dict)
        turns = [s for s in spans if s.name == "garmrr.turn"]
        session = next(s for s in spans if s.name == "garmrr.session")
        self.assertEqual(session.attributes["input_tokens"], 100 * len(turns))

    async def test_a_review_adds_up_its_sessions(self):
        used = lambda read, cached: dict(prompt_tokens=read, cache_read_tokens=cached)  # noqa: E731
        report = dict(summary="S", session=dict(usage=used(900, 800), helpers=[dict(profile="scout", usage=used(100, 0))]))
        exporter, provider = InMemorySpanExporter(), TracerProvider(sampler=ALWAYS_ON)
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        with patch("garmrr.agent.review", return_value=report), \
                patch("garmrr.agent.tracing.tracer", return_value=provider.get_tracer("test")):
            await review_files({"title": "t"}, [])
        review, = (s.attributes for s in exporter.get_finished_spans() if s.name == "garmrr.review")
        self.assertEqual([review[k] for k in ("input_tokens", "cached_input_tokens", "cache_hit_rate")], [1000, 800, 0.8])

    async def test_a_tool_that_raises_is_an_error_in_a_complete_trace(self):
        self.broken = True
        spans = await self.trace("true")
        self.assertEqual([s.name for s in spans],
                         ["garmrr.turn", "report", "garmrr.turn", "garmrr.session", "garmrr.pull_request"])
        tool = spans[1]
        self.assertEqual((tool.attributes[FIELD + "level"], tool.status.status_code.name), ("ERROR", "ERROR"))
        self.assertIn("disk full", tool.attributes[FIELD + "output"])
        self.assertTrue(spans[-1].status.is_unset)

    async def test_cancelling_a_review_ends_every_observation(self):
        task = asyncio.create_task(self.trace("true", hang=True))
        await asyncio.sleep(0.3)
        with patch.object(TracerProvider, "shutdown"):
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        spans = self.exporter.get_finished_spans()
        self.assertEqual([s.name for s in spans],
                         ["garmrr.turn", "report", "garmrr.turn", "garmrr.session", "garmrr.pull_request"])
        self.assertEqual([s.attributes.get(FIELD + "level") for s in spans[2:]], ["ERROR"] * 3)

    def test_a_failure_keeps_its_masked_reason(self):
        exporter = InMemorySpanExporter()
        provider = TracerProvider(sampler=ALWAYS_ON)
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        with patch.dict(os.environ, LANGFUSE_CAPTURE_CONTENT="true"), \
                patch("garmrr.agent.tracing.tracer", return_value=provider.get_tracer("test")), \
                self.assertRaises(ValueError), span("garmrr.local_review"), span("garmrr.review"):
            raise ValueError("bad token " + SECRET)
        inner, outer = exporter.get_finished_spans()
        self.assertEqual(inner.events[0].attributes["exception.message"], "bad token REDACTED")
        self.assertNotIn(SECRET, inner.to_json() + outer.to_json())
        self.assertEqual(outer.status.status_code.name, "ERROR")
        self.assertEqual({s.attributes["langfuse.trace.name"] for s in (inner, outer)}, {"garmrr.local_review"})
        self.assertEqual(len({s.attributes["langfuse.session.id"] for s in (inner, outer)}), 1)
        self.assertEqual(inner.attributes["langfuse.trace.tags"], ("debug",))

    def test_shutdown_sends_what_is_queued(self):
        keys = {"LANGFUSE_PUBLIC_KEY": "p", "LANGFUSE_SECRET_KEY": "s", "LANGFUSE_BASE_URL": "https://example.com"}
        exporter = InMemorySpanExporter()
        tracing.provider.cache_clear()
        with patch.dict(os.environ, keys), patch.object(tracing, "connection", return_value=exporter):
            with span("garmrr.pull_request", session="me/shop#7"):
                pass
            self.assertEqual(exporter.get_finished_spans(), ())
            tracing.shutdown()
        self.assertEqual(len(exporter.get_finished_spans()), 1)
        tracing.shutdown()


class Exporting(unittest.TestCase):
    def test_langfuse_v4_exporter_headers(self):
        with patch.dict(os.environ, {"LANGFUSE_PUBLIC_KEY": "public", "LANGFUSE_SECRET_KEY": "secret",
                                     "LANGFUSE_PROJECT_ID": "project", "LANGFUSE_BASE_URL": "https://example.com"}, clear=True), \
                patch("opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter") as exporter:
            tracing.provider.cache_clear()
            tracing.tracer()
            self.assertEqual(exporter.call_args.kwargs["headers"], {
                "Authorization": "Bearer secret", "langfuse-project-id": "project",
                "x-langfuse-ingestion-version": "4"})
            tracing.provider.cache_clear()

    @patch("garmrr.agent.tracing.tracer")
    def test_no_exception_content(self, tracer):
        provider = TracerProvider(sampler=ALWAYS_ON)
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer.return_value = provider.get_tracer("test")
        with self.assertRaises(ValueError), span("garmrr.review"):
            raise ValueError("private text")
        (record,) = exporter.get_finished_spans()
        self.assertNotIn("private text", record.to_json())
        self.assertEqual((record.status.status_code.name, record.status.description), ("ERROR", "ValueError"))
        self.assertEqual(record.events[0].attributes["exception.type"], "ValueError")
        provider.shutdown()

    def test_review_is_traced_and_passes_the_sandbox(self):
        sandbox, pr = object(), {"title": "t", "review_id": "r1"}
        with patch("garmrr.agent.review", return_value={"summary": "S"}) as run, \
                patch("garmrr.agent.session.open_codebase", MagicMock()) as opened, \
                patch("garmrr.agent.session.span") as span:
            asyncio.run(review_files(pr, [], sandbox, None))
        opened.assert_called_once_with(pr, [], sandbox)
        self.assertEqual(run.call_args.args[1:], (pr, [], opened.return_value.__aenter__.return_value, None, None, None, None))
        self.assertEqual((span.call_args.args, span.call_args.kwargs), (("garmrr.review",), {"review_id": "r1"}))
