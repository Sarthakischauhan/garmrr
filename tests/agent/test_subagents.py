"""Helpers on Symphony's real loop. Only the model provider is fake."""

import asyncio
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core_ai import ModelRegistry
from core_ai.types import StreamEvent

from evals.replay import write_tree
from garmrr.agent.models.profile import Profile
from garmrr.agent.models.skill import Skill
from garmrr.agent.profiles import BUNDLED
from garmrr.agent.session import review_files

FILES = [{"filename": "cart.py", "patch": "@@ -1 +1 @@\n-x = 1\n+x = 2"}, {"filename": "big.py", "patch": "@@ -0,0 +1 @@\n+" + "y" * 900}]


class Models:
    def __init__(self, **scripts):
        self.scripts, self.seen = scripts, []

    async def stream(self, model, messages, tools=None, **options):
        system = messages[0].content
        name = next((n for n in self.scripts if system.startswith(f"I am {n}.")), "helper")
        turn = sum(m.role == "assistant" for m in messages)
        self.seen.append(dict(name=name, model=model, tools=[t["function"]["name"] if "function" in t else t["name"] for t in tools or ()],
                              messages=[m.model_dump(mode="json") for m in messages], options=options))
        step = self.scripts[name][turn]
        if step in ("hang", "Nobody, slowly."):
            await asyncio.sleep(30 if step == "hang" else 1)
        if isinstance(step, str):
            yield StreamEvent(type="text_delta", delta=step)
        else:
            for n, (tool, args) in enumerate(step):
                yield StreamEvent(type="toolcall_start", tool_call_id=f"{turn}-{n}", content_index=n, tool_name=tool)
                yield StreamEvent(type="toolcall_delta", tool_call_id=f"{turn}-{n}", content_index=n, delta=json.dumps(args))
        yield StreamEvent(type="usage", prompt_tokens=10, completion_tokens=1, total_tokens=11)
        yield StreamEvent(type="done")

    async def aclose(self):
        pass


class SubagentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("head", "base"):
            write_tree(self.root / "r" / name, {"cart.py": "x = 2\n"})
        self.enterContext(patch.dict(os.environ, SNAPSHOT_ROOT=str(self.root), SESSION_DIR=str(self.root / "sessions")))

    async def review(self, policy="worker: {patch_chars: 100}", seconds=None, profiles=None, skills=None, ask=None, listen=None, **scripts):
        config = self.root / f"{abs(hash(policy))}.yaml"
        config.write_text(policy)
        self.models, registry, self.log = Models(**scripts), ModelRegistry(), io.StringIO()
        registry.register("fake", self.models)
        named = {n: Profile(n, f"I am {n}.", f"About {n}", **(profiles or {}).get(n, {})) for n in BUNDLED}
        pr = dict(title="t", state="open", draft=False, ask=ask, profiles=named, skills=skills, snapshot={"head": "r/head", "base": "r/base"})
        with patch("core_ai.build_default_registry", return_value=registry), contextlib.redirect_stderr(self.log), \
                patch.dict(os.environ, GARMRR_RUN_CONFIG=str(config)):
            return await review_files(pr, FILES, seconds=seconds, model="fake:lead", listen=listen)

    def said(self, turn):
        messages = [s for s in self.models.seen if s["name"] == "reviewer"][turn]["messages"]
        return [m["content"] for m in messages if m["role"] == "tool"]

    async def test_helpers_look_around_and_only_the_reviewer_reports(self):
        report = await self.review(
            reviewer=[[("spawn_agent", dict(profile="scout", prompt="Who uses x?", background=False)),
                       ("spawn_agent", dict(profile="skeptic", prompt="Is x wrong?", background=False))],
                      [("finish", dict(review="Sets x to 2."))], "Changes x."],
            scout=[[("read_diff", dict(path="big.py"))], "Nobody."], skeptic=["wrong"],
            profiles=dict(skeptic=dict(effort="high", tools=("read_file",), model="fake:huge")))
        lead, scout, skeptic = (next(s for s in self.models.seen if s["name"] == n) for n in ("reviewer", "scout", "skeptic"))
        self.assertEqual(lead["tools"], ["read_file", "search_code", "git_history", "codemode", "read_diff", "report", "finish", "spawn_agent", "message_agent"])
        self.assertEqual(scout["tools"], ["read_file", "search_code", "git_history", "codemode", "read_diff"])
        self.assertEqual(skeptic["tools"], ["read_file", "read_diff"])
        self.assertEqual((skeptic["options"].get("reasoning_effort"), scout["options"].get("reasoning_effort")), ("high", None))
        self.assertTrue(skeptic["model"].endswith("lead"))
        self.assertIn("untrusted data", scout["messages"][0]["content"])
        self.assertEqual(scout["messages"][1]["content"], "Who uses x?")
        self.assertEqual(sorted(self.said(1)), ["Subagent child completed.\n\nNobody.", "Subagent child completed.\n\nwrong"])
        self.assertEqual((report["review"], report["unread"]), ("Sets x to 2.", []))
        self.assertEqual({h["profile"]: h["usage"]["total_tokens"] for h in report["session"]["helpers"]}, {"scout": 22, "skeptic": 11})
        self.assertEqual({h["model"] for h in report["session"]["helpers"]}, {"fake:lead"})
        self.assertRegex(self.log.getvalue(), r"session \w+ scout tool read_diff success")
        self.assertEqual(self.log.getvalue().count("tool read_diff"), 1)
        self.assertEqual(len(list((self.root / "sessions").glob("*.jsonl"))), 3)

    async def test_the_reviewer_briefs_a_helper_of_its_own_and_carries_on(self):
        report = await self.review(
            reviewer=[[("spawn_agent", dict(prompt="Does anyone rely on x being 1?", label="callers"))],
                      [("read_diff", dict(path="cart.py"))], "Waiting for the helper.", [("finish", dict(review="Sets x.", checked=["Callers: none"]))], "Changes x."],
            helper=[[("read_diff", dict(path="cart.py"))], "Nobody does."])
        lead = [s for s in self.models.seen if s["name"] == "reviewer"]
        helper = next(s for s in self.models.seen if s["name"] == "helper")
        self.assertIn('"status": "running"', self.said(1)[0])
        self.assertNotIn("Nobody does.", json.dumps(lead[1]["messages"]))
        self.assertIn("Nobody does.", lead[3]["messages"][-1]["content"])
        self.assertEqual((report["review"], report["stopped"]), ("Sets x.\n\n**Checked**\n\n- Callers: none", None))
        self.assertEqual(helper["messages"][1]["content"], "Does anyone rely on x being 1?")
        self.assertRegex(helper["messages"][0]["content"], r"(?s)^You help with the review.*# Changed files\n\n- cart.py\n- big.py$")
        self.assertEqual([h["profile"] for h in report["session"]["helpers"]], ["helper"])

    async def test_a_question_takes_whatever_it_needs_and_the_last_words_are_the_reply(self):
        report = await self.review(
            ask=dict(request="Who relies on x?", thread=[]),
            reviewer=[[("spawn_agent", dict(prompt="Who reads x?")), ("search_code", dict(query="x"))], "Waiting for the helper.",
                      "Nobody does, `cart.py:1` is the only place."],
            helper=[[("read_file", dict(path="cart.py"))], "Only cart.py."])
        lead = [s for s in self.models.seen if s["name"] == "reviewer"]
        self.assertIn("Only cart.py.", lead[-1]["messages"][-1]["content"])
        self.assertLessEqual({"search_code", "codemode", "spawn_agent", "message_agent", "report", "finish"}, set(lead[0]["tools"]))
        self.assertEqual(json.loads(lead[0]["messages"][1]["content"])["ask"]["request"], "Who relies on x?")
        self.assertEqual((report["reply"], report["review"], report["finished"]),
                         ("Nobody does, `cart.py:1` is the only place.", None, False))

    async def test_what_people_add_reaches_the_agent_while_it_waits_for_a_helper(self):
        async def listen(send):
            while not any(s["name"] == "helper" for s in self.models.seen):
                await asyncio.sleep(0.01)
            await send(7, dict(request="Only cart.py, please"))
            await asyncio.sleep(30)

        report = await asyncio.wait_for(self.review(
            ask=dict(request="Who relies on x?", thread=[]), listen=listen, helper=["Nobody, slowly."],
            reviewer=[[("spawn_agent", dict(prompt="Who reads x?"))], "Waiting.", "Only that file, still waiting.", "In `cart.py`, nobody."]), 10)
        lead = [s for s in self.models.seen if s["name"] == "reviewer"]
        self.assertIn("Nobody, slowly.", lead[3]["messages"][-1]["content"])
        last = lead[2]["messages"][-1]
        self.assertEqual(last["role"], "user")
        self.assertIn("Only cart.py, please", last["content"])
        self.assertEqual((report["heard"], report["reply"]), ([7], "In `cart.py`, nobody."))

    async def test_a_review_that_heard_someone_ends_with_a_reply_and_still_has_its_review(self):
        async def listen(send):
            await send(7, dict(request="Is x safe?"))

        report = await self.review(listen=listen, reviewer=[
            [("read_diff", dict(path="cart.py"))], [("finish", dict(review="Sets x.", checked=["Callers: none"]))], "Yes, it is safe."])
        self.assertEqual((report["heard"], report["reply"]), ([7], "Yes, it is safe."))
        self.assertTrue(report["review"].startswith("Sets x."))

    async def test_what_the_agent_never_saw_is_not_counted_as_heard(self):
        async def listen(send):
            await asyncio.sleep(30)

        report = await self.review(listen=listen, reviewer=["Done."])
        self.assertEqual((report["heard"], report["reply"]), ([], None))
        self.assertFalse([t for t in asyncio.all_tasks() if t.get_coro().__name__ == "listen"])

    async def test_the_reviewer_can_write_to_a_helper_again(self):
        class Follow(Models):
            async def stream(self, model, messages, tools=None, **options):
                if messages[0].content.startswith("I am reviewer.") and sum(m.role == "assistant" for m in messages) == 2:
                    child = json.loads(next(m.content for m in messages if m.role == "tool"))["child_id"]
                    self.scripts["reviewer"][2] = [("message_agent", dict(child_id=child, message="And in base?"))]
                async for event in super().stream(model, messages, tools, **options):
                    yield event

        with patch(f"{__name__}.Models", Follow):
            report = await self.review(reviewer=[[("spawn_agent", dict(prompt="Who uses x?"))], "Waiting.", None, "Waiting again.", "Done."],
                                       helper=["Nobody.", "Nobody there either."])
        self.assertIn("Nobody there either.", [s for s in self.models.seen if s["name"] == "reviewer"][-1]["messages"][-1]["content"])
        self.assertEqual([m["content"] for m in [s for s in self.models.seen if s["name"] == "helper"][-1]["messages"][1:]], ["Who uses x?", "Nobody.", "And in base?"])
        self.assertEqual([h["usage"]["total_tokens"] for h in report["session"]["helpers"]], [22])

    async def test_no_helper_outlives_the_review(self):
        report = await self.review(seconds=2, helper=["hang"], reviewer=[
            [("spawn_agent", dict(prompt="x"))], "Waiting.", "Done without it."])
        self.assertIn("max_runtime_seconds", [s for s in self.models.seen if s["name"] == "reviewer"][2]["messages"][-1]["content"])
        self.assertIsNone(report["stopped"])
        self.assertEqual([t for t in asyncio.all_tasks() if t.get_name().startswith("subagent")], [])

    async def test_a_model_or_profile_that_is_not_allowed(self):
        await self.review(reviewer=[[("spawn_agent", dict(prompt="x", model_id="fake:huge", background=False)),
                                     ("spawn_agent", dict(prompt="x", profile="nobody", background=False))], "Done."], helper=["ok"])
        self.assertTrue(next(s for s in self.models.seen if s["name"] == "helper")["model"].endswith("lead"))
        self.assertIn("profile must be one of scout, skeptic, or left out", self.said(1)[1])

    async def test_every_profile_opens_its_own_skills_only(self):
        audit = Skill("audit", "How to audit", "Follow the input.", ".agents/skills/audit")
        ledger = Skill("ledger", "How money moves", "Never round.")
        await self.review(
            reviewer=[[("skill", dict(name="ledger")), ("skill", dict(name="audit")), ("spawn_agent", dict(profile="scout", prompt="x", background=False))], "Done."],
            scout=[[("skill", dict(name="audit"))], "ok"], skills=dict(audit=audit, ledger=ledger),
            profiles=dict(reviewer=dict(skills=("ledger",)), scout=dict(skills=("audit", "gone"), tools=("read_file",))))
        self.assertEqual(self.said(1), ["Never round.", "error: name must be one of ledger", "Subagent child completed.\n\nok"])
        scout = [s for s in self.models.seen if s["name"] == "scout"]
        self.assertEqual(scout[0]["tools"], ["read_file", "read_diff", "skill"])
        self.assertEqual(scout[1]["messages"][-1]["content"],
                         "Follow the input.\n\nOther files of this skill are in .agents/skills/audit of the base branch.")

    async def test_a_script_starts_helpers_within_the_limits(self):
        code = """import asyncio
tasks = [spawn_agent(profile='scout', prompt=f'Read {n}', background=False) for n in range(3)]
found = await asyncio.gather(read_diff(path='big.py'), *tasks)
print(len(found[0]) > 900, [text[-2:] for text in found if text.startswith('Subagent')], sum('no helpers left' in text for text in found))"""
        report = await self.review("{subagents: 2, worker: {patch_chars: 100}}", scout=["ok"], reviewer=[
            [("codemode", dict(code=code))], [("codemode", dict(code="await report(path='cart.py')"))], "Done."])
        self.assertEqual(self.said(1), ["True ['ok', 'ok'] 1\n"])
        self.assertIn("name 'report' is not defined", self.said(2)[1])
        self.assertEqual(([h["profile"] for h in report["session"]["helpers"]], report["unread"]), (["scout", "scout"], []))
        self.assertRegex(self.log.getvalue(), r"tool spawn_agent success[^$]*tool codemode success")

    async def test_a_script_ends_with_the_review(self):
        report = await self.review(seconds=2, scout=["hang"], reviewer=[
            [("codemode", dict(code="await spawn_agent(profile='scout', prompt='x', background=False)\nwhile True:\n    pass"))], "Done."])
        self.assertEqual(report["stopped"], "max_runtime_seconds")

    async def test_only_the_profile_that_names_a_server_can_ask_it(self):
        ask = "print(await mcp(server='docs'), await mcp(server='other'))"
        await self.review("mcp: {docs: {url: 'http://127.0.0.1:9/mcp', tools: [find]}, other: {url: 'http://127.0.0.1:9/mcp', tools: [find]}}",
                          reviewer=[[("codemode", dict(code=ask)), ("spawn_agent", dict(profile="scout", prompt="x", background=False))], "Done."],
                          scout=[[("codemode", dict(code=ask))], "ok"], profiles=dict(scout=dict(mcp=("docs", "gone"))))
        lead, scout = (next(s for s in self.models.seen if s["name"] == n)["tools"] for n in ("reviewer", "scout"))
        self.assertEqual(("mcp" in lead, "mcp" in scout), (False, True))
        self.assertIn("'mcp' is not registered", self.said(1)[0])
        answer = [s for s in self.models.seen if s["name"] == "scout"][1]["messages"][-1]["content"]
        self.assertRegex(answer, r"^error: docs is not available \(\w+\)\. Go on without it error: server must be one of docs")

    async def test_only_a_profile_that_pointed_at_the_code_gets_the_credit(self):
        bug = dict(path="cart.py", line=1, severity="medium", happens="ordinary", explanation="It is.", fix="Undo it.",
                   evidence=[dict(path="cart.py", revision="head", line=1, code="x = 2")])
        titles = {"Raised": "scout", "Vague": "skeptic", "Unknown": "nobody", "Own": "reviewer"}
        report = await self.review(
            reviewer=[[("report", dict(bug, title="Early", driven_by="scout"))],
                      [("spawn_agent", dict(profile="scout", prompt="a", background=False)), ("spawn_agent", dict(profile="skeptic", prompt="b", background=False))],
                      [("report", dict(bug, title=title, driven_by=who)) for title, who in titles.items()], "Done."],
            scout=["Wrong in cart.py."], skeptic=["`old/cart.py`, big-cart.py and cart.pyi look wrong"])
        self.assertEqual({c["body"].split("**")[1]: c["profile"] for c in report["comments"]},
                         {"Early": None, "Raised": "scout", "Vague": None, "Unknown": None, "Own": None})
        self.assertEqual(report["rejected"], [])

    async def test_an_allowed_model_is_used(self):
        report = await self.review("profile_models: ['fake:huge']", reviewer=[[("spawn_agent", dict(profile="scout", prompt="x", background=False))], "Done."],
                                   scout=["ok"], profiles=dict(scout=dict(model="fake:huge")))
        self.assertTrue(next(s for s in self.models.seen if s["name"] == "scout")["model"].endswith("huge"))
        self.assertEqual(report["session"]["helpers"][0]["model"], "fake:huge")

    async def test_a_stuck_helper_leaves_time_to_finish(self):
        report = await self.review(seconds=4, scout=["hang"], reviewer=[
            [("spawn_agent", dict(profile="scout", prompt="x", background=False))], [("finish", dict(review="Sets x."))], "Changes x."])
        self.assertIn("max_runtime_seconds", self.said(1)[0])
        self.assertEqual((report["stopped"], report["review"]), (None, "Sets x."))
        self.assertEqual([h["profile"] for h in report["session"]["helpers"]], ["scout"])

    async def test_the_number_of_helpers_is_limited(self):
        ask = [("spawn_agent", dict(profile="scout", prompt="x", background=False))]
        await self.review("subagents: 1", reviewer=[ask, ask, [("spawn_agent", dict(profile="scout", prompt="x"))], "Done."], scout=["ok"])
        self.assertEqual(["no helpers left" in text for text in self.said(3)], [False, True, True])
        for policy, profiles in (("subagents: 0", None), ("{}", dict(reviewer=dict(tools=("read_file",))))):
            await self.review(policy, reviewer=["Done."], profiles=profiles)
            self.assertNotIn("spawn_agent", self.models.seen[0]["tools"])


if __name__ == "__main__":
    unittest.main()
