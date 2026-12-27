import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core_harness import HarnessConfig
from pydantic import ValidationError

from garmrr.agent.settings import STAGES, RunPolicy, policy
from garmrr.agent.snapshot import Snapshot
from garmrr.agent.tools.files import RepoTools


class RunPolicyTests(unittest.TestCase):
    def test_no_implicit_harness_limits(self):
        for stage in STAGES:
            cfg = HarnessConfig(**policy().limits(stage))
            self.assertIsNone(cfg.max_turns)
            self.assertIsNone(cfg.max_runtime_seconds)
            self.assertIsNone(cfg.max_tool_calls)
            self.assertIsNone(cfg.max_tokens)

    def test_overrides_and_explicit_null(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "operator.yaml"
            path.write_text("""
defaults: {max_turns: 21, max_tokens: 80000}
stages:
  review: {max_turns: null, max_tool_calls: 60}
worker: {patch_chars: 4}
""")
            with patch.dict(os.environ, GARMRR_RUN_CONFIG=str(path)):
                self.assertEqual(policy().limits("answer")["max_turns"], 21)
                review = HarnessConfig(**policy().limits("review"))
                self.assertIsNone(review.max_turns)
                self.assertEqual(review.max_tool_calls, 60)
                self.assertEqual(review.max_tokens, 80000)
                self.assertEqual(policy().worker.patch_chars, 4)

    def test_a_policy_from_before_single_session_reviews_still_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "operator.yaml"
            path.write_text("request_chars: 9\nworker: {batches: 2, context_files: 5, patch_chars: 4}\n")
            with patch.dict(os.environ, GARMRR_RUN_CONFIG=str(path)), self.assertLogs("garmrr.agent.settings", "WARNING") as logs:
                self.assertEqual(policy().worker.patch_chars, 4)
            self.assertEqual(len(logs.output), 3)

    def test_invalid_operator_settings(self):
        for data in ({"defaults": {"max_turns": 0}}, {"stages": {"typo": {}}},
                     {"worker": {"patch_chars": True}}, {"max_tuns": 5}):
            with self.assertRaises(ValidationError):
                RunPolicy.model_validate(data)

    def test_more_than_forty_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools = RepoTools(Snapshot(tmp))
            for _ in range(50):
                self.assertEqual(tools.run("fixture", lambda: "x" * 3000), "x" * 3000)


class ModelRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_stage_routing_and_effort(self):
        from garmrr.agent.agent import run
        from garmrr.server.settings import Settings

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.yaml"
            path.write_text("""
defaults: {provider: anthropic, model: example, reasoning_effort: medium}
stages:
  review: {provider: openai, model: gpt-5.4-mini, reasoning_effort: high}
  answer: {reasoning_effort: null}
""")
            with patch.dict(os.environ, {"GARMRR_RUN_CONFIG": str(path), "OPENAI_API_KEY": "fixture"}, clear=True):
                cfg = Settings.load()
                self.assertEqual(cfg.model, "anthropic:example")
                self.assertIsNone(policy().effort("answer"))
                with patch("garmrr.agent.agent.CoreHarness") as harness:
                    from unittest.mock import AsyncMock, MagicMock
                    harness.return_value.run = AsyncMock(return_value=MagicMock())
                    await run(cfg.model, "test", {}, stage="review")
                    self.assertEqual(harness.call_args.kwargs["model_id"], "openai:gpt-5.4-mini")
                    self.assertEqual(harness.call_args.kwargs["reasoning_effort"], "high")
                os.environ["REVIEW_MODEL_REVIEW"] = "custom:test"
                self.assertEqual(cfg.stage_model("review", cfg.model), "custom:test")

    def test_invalid_routing(self):
        for override in ({"provider": "x"}, {"model": "x"}, {"reasoning_effort": "typo"}):
            with self.assertRaises(ValidationError):
                RunPolicy(stages={"review": override})

    async def test_gateway_uses_symphony_registry(self):
        from types import SimpleNamespace

        from core_harness import CoreHarness

        from garmrr.agent.agent import run
        from garmrr.agent.settings import provider_key_name
        from garmrr.server.settings import Settings

        async def respond(harness, message):
            self.assertIn("vercel", harness.registry.namespaces())
            self.assertEqual(harness.model_id, "vercel:openai/gpt-5.4-mini")
            self.assertEqual(harness.reasoning_effort, "medium")
            return SimpleNamespace(output_text="ok", usage=SimpleNamespace(model_dump=dict), tool_calls=[])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gateway.yaml"
            path.write_text("defaults: {provider: vercel, model: openai/gpt-5.4-mini, reasoning_effort: medium}")
            self.assertEqual(provider_key_name("VERCEL", {}), "AI_GATEWAY_API_KEY")
            for name in ("AI_GATEWAY_API_KEY", "VERCEL_AI_GATEWAY_API_KEY"):
                env = {"GARMRR_RUN_CONFIG": str(path), name: "fixture"}
                with patch.dict(os.environ, env, clear=True), patch.object(CoreHarness, "run", respond):
                    self.assertEqual(provider_key_name("vercel", env), name)
                    await run(Settings.load().model, "test", {})
