import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core_harness import HarnessConfig
from pydantic import ValidationError

from garmrr.agent.settings import RunPolicy, policy
from garmrr.agent.snapshot import Snapshot
from garmrr.agent.tools.files import RepoTools


class RunPolicyTests(unittest.TestCase):
    def test_no_implicit_harness_limits(self):
        cfg = HarnessConfig(**policy().limits())
        self.assertIsNone(cfg.max_turns)
        self.assertIsNone(cfg.max_runtime_seconds)
        self.assertIsNone(cfg.max_tool_calls)
        self.assertIsNone(cfg.max_tokens)

    def test_overrides_and_explicit_null(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "operator.yaml"
            path.write_text("""
defaults: {max_turns: null, max_tokens: 80000, max_tool_calls: 60}
worker: {patch_chars: 4}
""")
            with patch.dict(os.environ, GARMRR_RUN_CONFIG=str(path)):
                review = HarnessConfig(**policy().limits())
                self.assertIsNone(review.max_turns)
                self.assertEqual(review.max_tool_calls, 60)
                self.assertEqual(review.max_tokens, 80000)
                self.assertEqual(policy().worker.patch_chars, 4)

    def test_a_policy_with_settings_that_are_gone_still_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "operator.yaml"
            path.write_text("request_chars: 9\nstages: {answer: {max_turns: 3}}\nworker: {batches: 2, context_files: 5, patch_chars: 4}\n")
            with patch.dict(os.environ, GARMRR_RUN_CONFIG=str(path)), self.assertLogs("garmrr.agent.settings", "WARNING") as logs:
                self.assertEqual(policy().worker.patch_chars, 4)
            self.assertEqual(len(logs.output), 4)

    def test_invalid_operator_settings(self):
        for data in ({"defaults": {"max_turns": 0}},
                     {"worker": {"patch_chars": True}}, {"max_tuns": 5}):
            with self.assertRaises(ValidationError):
                RunPolicy.model_validate(data)

    def test_more_than_forty_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools = RepoTools(Snapshot(tmp))
            for _ in range(50):
                self.assertEqual(tools.run("fixture", lambda: "x" * 3000), "x" * 3000)


class ModelRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_and_effort(self):
        from garmrr.agent.agent import run
        from garmrr.server.settings import Settings

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.yaml"
            path.write_text("""
defaults: {provider: anthropic, model: example, reasoning_effort: medium}
""")
            with patch.dict(os.environ, {"GARMRR_RUN_CONFIG": str(path), "OPENAI_API_KEY": "fixture"}, clear=True):
                cfg = Settings.load()
                self.assertEqual(cfg.model, "anthropic:example")
                with patch("garmrr.agent.agent.CoreHarness") as harness:
                    from unittest.mock import AsyncMock, MagicMock
                    harness.return_value.run = AsyncMock(return_value=MagicMock())
                    await run(cfg.model, "test", {})
                    self.assertEqual(harness.call_args.kwargs["model_id"], "anthropic:example")
                    self.assertEqual(harness.call_args.kwargs["reasoning_effort"], "medium")
                os.environ["REVIEW_MODEL"] = "custom:test"
                self.assertEqual(Settings.load().model, "custom:test")

    def test_invalid_routing(self):
        for override in ({"provider": "x"}, {"model": "x"}, {"reasoning_effort": "typo"}):
            with self.assertRaises(ValidationError):
                RunPolicy(defaults=override)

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

    def test_download_hosts_are_names_and_never_everything(self):
        self.assertEqual(RunPolicy(sandbox={"hosts": ["pypi.org", "*.npmjs.org"]}).sandbox.hosts, ("pypi.org", "*.npmjs.org"))
        for bad in ("*", "*.org", "https://pypi.org", "pypi.org/simple", "10.0.0.1", "localhost", ""):
            with self.subTest(bad), self.assertRaises(ValueError):
                RunPolicy(sandbox={"hosts": [bad]})

