"""Put the model, prompt, tools and addons together and run the agent on Symphony."""

import json
from contextlib import aclosing
from functools import partial
from time import monotonic

import core_ai
from core_ai.models.registry import context_limits
from core_harness import CompactionAddon, CoreHarness, HarnessConfig, HarnessLimitExceeded, PersistenceAddon

from garmrr.agent.addons.refusals import Refusals
from garmrr.agent.addons.steering import Steering
from garmrr.agent.addons.subagents import Subagents
from garmrr.agent.addons.trace import Trace
from garmrr.agent.addons.watchdog import Watchdog
from garmrr.agent.history import Compactor, History, news
from garmrr.agent.models.comment import rank, summarize
from garmrr.agent.models.diff import fitting, review_input
from garmrr.agent.models.text import out_of_quota
from garmrr.agent.models.usage import input_use
from garmrr.agent.profiles import BUNDLED, LEAD
from garmrr.agent.prompts import AGENT, EVENT
from garmrr.agent.settings import Settings, policy
from garmrr.agent.skills import BUNDLED as SKILLS
from garmrr.agent.tools.bash import Bash
from garmrr.agent.tools.codemode import Codemode
from garmrr.agent.tools.finish import Finish
from garmrr.agent.tools.mcp import Mcp
from garmrr.agent.tools.read_diff import ReadDiff
from garmrr.agent.tools.say import Say
from garmrr.agent.tools.skill import Skills
from garmrr.agent.tracing import SHARED_CHARS, annotate, span


class OutOfQuota(RuntimeError):
    pass


def choose(model, profile=None):
    config = policy()
    effort = config.defaults.reasoning_effort
    return (config.allowed(profile.model) or model, profile.effort or effort) if profile else (model, effort)


def equip(profile, skills):
    known = [skills[name] for name in profile.skills if name in skills]
    servers = {name: server for name, server in policy().mcp.items() if name in profile.mcp}
    return [*([Skills(known).tool()] if known else []), *([Mcp(servers).tool()] if servers else [])]


def explore(codebase, profile, limits, calls):
    budget = policy()
    bash = [Bash(codebase.shell, budget.sandbox.command_seconds, calls, budget.repository_bytes,
                 codebase.hosts).tool()] if codebase.shell else []
    tools = [*codebase.tools, *bash, Codemode(limits["max_parallel_tool_calls"]).tool()]
    return [tool for tool in tools if profile.allows(tool.name)]


async def run(model, prompt, data, tools=(), limits=None, outcome=None, profile=None, addons=(), history=None):
    config, settings = policy(), Settings.load()
    model, effort = choose(model, profile)
    history = history or History(settings.session_dir)
    if profile:
        prompt = profile.introduce(prompt)
    windows, name = context_limits(), model.partition(":")[2]
    if size := windows.get(name.rpartition("/")[2]):
        windows[name] = size  # Symphony does not know the models of a gateway, such as vercel:openai/gpt-5.4-mini.
    started, trace = monotonic(), Trace()
    with span("garmrr.session", "agent", model=model, effort=effort or "default") as session:
        whole = json.dumps(data, ensure_ascii=False)
        text = json.dumps(news(data, await history.load_conversation(session_id=history.id)), ensure_ascii=False)
        if len(json.dumps(text)) > SHARED_CHARS:
            annotate(session, input=data)
        async with aclosing(core_ai.build_default_registry()) as registry:
            harness = CoreHarness(
                registry=registry,
                model_id=model,
                reasoning_effort=effort,
                system_prompt=prompt,
                tools=list(tools),
                addons=[trace, Refusals(), CompactionAddon(Compactor(text, whole)), Watchdog(config.model_call_seconds),
                        PersistenceAddon(history), *addons],
                config=HarnessConfig(**(config.limits() if limits is None else limits), context_limits=windows),
                session_id=history.id,
            )
            try:
                result = await harness.run(text)
            except HarnessLimitExceeded as reached:
                if not outcome:
                    raise
                record = dict(output_text="", tool_calls=[], usage=trace.used, stopped=reached.limit)
            except Exception as error:
                if out_of_quota(str(error)):
                    raise OutOfQuota(str(error)) from error
                raise
            else:
                record = dict(output_text=result.output_text, usage=trace.used | result.usage.model_dump(),
                              tool_calls=[dict(name=c.name, arguments=c.arguments) for c in result.tool_calls],
                              session_id=harness.session_id, elapsed=round(monotonic() - started, 3))
        if outcome:
            record["outcome"] = outcome()
        stopped = record.get("stopped")
        annotate(session, output={k: record.get(k) for k in ("output_text", "outcome", "stopped")},
                 level="WARNING" if stopped else None, message=stopped, metadata=input_use(record["usage"]))
    return dict(record, model=model)


async def review(model, pr, files, codebase, seconds=None, listen=None, history=None):
    budget, known = policy(), pr.get("reviewed_files", [])
    reviewable = pr.get("state", "open") == "open" and not pr.get("draft")
    shown, rest = fitting(files, budget.worker.patch_chars)
    data, anchors = review_input(pr, shown, rest)
    limits = budget.limits()
    diff = ReadDiff([*files, *known], rest, limits["tool_result_max_chars"])
    calls = limits.pop("max_tool_calls")
    if seconds is not None:
        limits["max_runtime_seconds"] = min(seconds, limits["max_runtime_seconds"] or seconds)
    profiles = pr.get("profiles") or BUNDLED
    lead, kit = profiles[LEAD], partial(equip, skills=pr.get("skills") or SKILLS)
    team = None
    if lead.allows("spawn_agent") and budget.subagents != 0:
        helpers = [p for p in profiles.values() if p is not lead and not p.wakes]
        team = Subagents(helpers, [*files, *known], kit, limits["max_runtime_seconds"])
    if not reviewable:
        data["only_reply"] = True
    ending = Finish(codebase.cite, anchors, pr.get("available_labels") or (), pr.get("open_findings") or (), pr.get("prior", ()),
                    pr.get("min_severity") == "high", data["review"], reviewable)
    tools = [*explore(codebase, lead, limits, calls), *kit(lead), diff.tool(), ending.tool()]
    steering = Steering(listen) if listen else None
    try:
        record = await run(
            model, AGENT, data, tools, limits, outcome=lambda: dict(
                comments=ending.comments, finished=ending.done,
                review=ending.review,
                labels=ending.labels, settled=ending.settled, unread=diff.unread, helpers=team.sessions if team else [],
            ), profile=lead, addons=[addon for addon in (team, steering) if addon], history=history,
        )
    finally:
        if steering:
            await steering.close()
    heard = steering.heard if steering else []
    outcome = record["outcome"]
    coverage = dict(mode=codebase.mode, tool_calls=len(record.get("tool_calls") or ()))
    if codebase.warning:
        coverage["warning"] = codebase.warning
    session = dict(model=record["model"], session=record.get("session_id"), elapsed=record.get("elapsed"),
                   usage=record.get("usage", {}), helpers=outcome.get("helpers") or [])
    stopped = record.get("stopped")
    summary = f"Stopped at {stopped} before finishing." if stopped else record["output_text"]
    return dict(summary=summarize(summary), review=outcome.get("review"),
                reply=record["output_text"].strip() if pr.get("ask") or heard else None, heard=heard,
                labels=outcome.get("labels") or [],
                stopped=stopped, comments=rank(outcome["comments"]), finished=outcome.get("finished", True),
                settled=outcome.get("settled") or [], unread=outcome.get("unread") or [],
                coverage=coverage, session=session)


async def wake(model, profile, pr, files, codebase, history=None):
    """Run an agent that an event woke. What it said is None if it stayed silent."""
    budget = policy()
    shown, rest = fitting(files, budget.events.patch_chars)
    data, _ = review_input(pr, shown, rest)
    given = ("title", "description", "commits", "patches", "more_files")
    data = dict(event=pr["event"], **{k: data[k] for k in given if k in data})
    limits = budget.limits() | dict(max_turns=budget.events.max_turns, max_runtime_seconds=budget.events.seconds)
    calls, say = limits.pop("max_tool_calls"), Say()
    tools = [*explore(codebase, profile, limits, calls), *equip(profile, pr.get("skills") or SKILLS),
             ReadDiff(files, rest, limits["tool_result_max_chars"]).tool(), say.tool()]
    record = await run(model, EVENT, data, tools, limits, outcome=lambda: say.text, profile=profile, history=history)
    return dict(said=record["outcome"], stopped=record.get("stopped"), session=dict(
        model=record["model"], profile=profile.name, session=record.get("session_id"), usage=record.get("usage", {})))
