"""Put the model, prompt, tools and addons together and run the agent on Symphony."""

import json
from contextlib import aclosing
from functools import partial
from time import monotonic

import core_ai
from core_harness import CompactionAddon, CoreHarness, HarnessConfig, HarnessLimitExceeded, PersistenceAddon

from garmrr.agent.addons.refusals import Refusals
from garmrr.agent.addons.steering import Steering
from garmrr.agent.addons.subagents import Subagents
from garmrr.agent.addons.trace import Trace
from garmrr.agent.addons.watchdog import Watchdog
from garmrr.agent.memory import Memory
from garmrr.agent.models.comment import rank, summarize
from garmrr.agent.models.diff import fitting, review_input
from garmrr.agent.models.text import out_of_quota
from garmrr.agent.models.usage import input_use
from garmrr.agent.profiles import BUNDLED, LEAD
from garmrr.agent.prompts import AGENT, SETTLE
from garmrr.agent.settings import Settings, policy
from garmrr.agent.skills import BUNDLED as SKILLS
from garmrr.agent.tools.bash import Bash
from garmrr.agent.tools.codemode import Codemode
from garmrr.agent.tools.finish import REVIEW as LONGEST
from garmrr.agent.tools.finish import Finish, room
from garmrr.agent.tools.mcp import Mcp
from garmrr.agent.tools.read_diff import ReadDiff
from garmrr.agent.tools.report import Prover, Reporter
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


async def run(model, prompt, data, tools=(), limits=None, outcome=None, profile=None, addons=(), memory=None):
    config, settings = policy(), Settings.load()
    model, effort = choose(model, profile)
    memory = memory or Memory(settings.session_dir)
    if profile:
        prompt = profile.introduce(prompt)
    started, trace = monotonic(), Trace()
    with span("garmrr.session", "agent", model=model, effort=effort or "default") as session:
        text = json.dumps(data, ensure_ascii=False)
        if len(json.dumps(text)) > SHARED_CHARS:
            annotate(session, input=data)
        async with aclosing(core_ai.build_default_registry()) as registry:
            harness = CoreHarness(
                registry=registry,
                model_id=model,
                reasoning_effort=effort,
                system_prompt=prompt,
                tools=list(tools),
                addons=[trace, Refusals(), CompactionAddon(), Watchdog(config.model_call_seconds),
                        PersistenceAddon(memory), *addons],
                config=HarnessConfig(**(config.limits() if limits is None else limits)),
                session_id=memory.id,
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


async def review(model, pr, files, codebase, seconds=None, found=None, listen=None, memory=None):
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
    prover = Prover(codebase.shell) if codebase.shell else None
    name, _ = choose(model, lead)
    team = None
    if lead.allows("spawn_agent") and budget.subagents != 0:
        team = Subagents([p for p in profiles.values() if p is not lead], [*files, *known], kit, limits["max_runtime_seconds"])
    reporter = Reporter(anchors, codebase.cite, prover, pr.get("prior", []), pr.get("min_severity"),
                        found and (lambda finding: found(dict(finding, model=name))), team.answers if team else {})
    ending = Finish(codebase.cite, pr.get("available_labels") or (), pr.get("open_findings") or (),
                    LONGEST if pr.get("so_far") else room(len(anchors)), reporter, memory is not None)
    bash = Bash(codebase.shell, budget.sandbox.command_seconds, calls, budget.repository_bytes) if codebase.shell else None
    explore = [*codebase.tools, *([bash.tool()] if bash else []), Codemode(limits["max_parallel_tool_calls"]).tool()]
    tools = [*(tool for tool in explore if lead.allows(tool.name)),
             *kit(lead), diff.tool(), *([reporter.tool(), ending.tool()] if reviewable else [])]
    steering = Steering(listen) if listen else None
    try:
        record = await run(
            model, AGENT + SETTLE * bool(ending.open), data, tools, limits, outcome=lambda: dict(
                comments=reporter.comments, rejected=reporter.rejected,
                unsettled=list(reporter.unsettled.values()), finished=ending.done,
                proofs=len(prover.proofs) if prover else 0, review=ending.review,
                labels=ending.labels, settled=ending.settled, unread=diff.unread, helpers=team.sessions if team else [],
            ), profile=lead, addons=[addon for addon in (team, steering) if addon], memory=memory,
        )
    finally:
        if steering:
            await steering.close()
    heard = steering.heard if steering else []
    outcome = record["outcome"]
    coverage = dict(mode=codebase.mode, tool_calls=len(record.get("tool_calls") or ()), proofs=outcome["proofs"])
    if codebase.warning:
        coverage["warning"] = codebase.warning
    session = dict(model=record["model"], session=record.get("session_id"), elapsed=record.get("elapsed"),
                   usage=record.get("usage", {}), helpers=outcome.get("helpers") or [])
    stopped = record.get("stopped")
    summary = f"Stopped at {stopped} before finishing." if stopped else record["output_text"]
    return dict(summary=summarize(summary), review=outcome.get("review"),
                reply=record["output_text"].strip() if pr.get("ask") or heard else None, heard=heard,
                labels=outcome.get("labels") or [],
                stopped=stopped, comments=rank(outcome["comments"]), rejected=outcome["rejected"],
                unsettled=outcome.get("unsettled") or [], finished=outcome.get("finished", True),
                settled=outcome.get("settled") or [], unread=outcome.get("unread") or [],
                coverage=coverage, session=session)
