"""Review one commit of a pull request: choose what to send, run the agent, decide the verdict, post it."""

import json
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from typing import Any

from garmrr.agent.codebase import local
from garmrr.agent.models.comment import rank
from garmrr.agent.models.diff import UNOPENED, shown_fix
from garmrr.agent.session import file_rules, select
from garmrr.agent.settings import policy
from garmrr.agent.tools.finish import MOST_LABELS
from garmrr.sandbox import docker, fly
from garmrr.server.adapters import coordinator
from garmrr.server.adapters.github.auth import GitHubError
from garmrr.server.adapters.github.content import guidance
from garmrr.server.adapters.github.pull_request import PullRequest, mine
from garmrr.server.adapters.github.snapshot import prepare
from garmrr.server.models import presentation, verdict
from garmrr.server.models.commands import focus, helped
from garmrr.server.models.config import GUIDANCE
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import profiles, session, skills
from garmrr.server.services.feedback import learn, still_open
from garmrr.server.services.live import Live, key, unseen
from garmrr.server.settings import Settings


@dataclass(frozen=True)
class Target:
    pull: PullRequest
    store: Reviews
    pr: dict[str, Any]
    publish: bool
    token: Callable
    request: int
    reviews: list
    overview: dict | None
    questions: tuple | list = ()

    @property
    def focus(self):
        return "\n".join(focus(c["body"]) for c in self.questions)

    @property
    def sha(self):
        return self.pr["head"]["sha"]

    @property
    def base(self):
        return self.pr["base"]["sha"]

    @property
    def scope(self):
        return f"{self.publish}:{self.pull.path}"

    @property
    def key(self):
        return f"{self.scope}:{self.sha}:{self.request}"

    @property
    def run_id(self):
        return f"manual:{self.scope}:{self.request}"

    @property
    def marker(self):
        return f"<!-- garmrr:{self.sha}:{self.request} -->"

    @property
    def shown(self):
        return (self.overview or {}).get("body") or ""


async def run(target, config, record, since, full):
    started = time.monotonic()
    pull, sha, publish = target.pull, target.sha, target.publish
    files = pull.files(target.base, sha)
    scope, since = incremental(target, files, since, full)
    chosen, skipped, excluded = select(scope, config)
    if publish and chosen:
        target = replace(target, overview=await announce(target))
    pr = agent_input(target, config, record["id"], chosen, since)
    live = Live(target) if publish else None
    machine, whole_code = open_source(target, pr, chosen)
    async with machine as sandbox:
        results = (await session.review(pr, chosen, record, sandbox, started, live and live.post) if chosen
                   else session.Result(review=pr["so_far"]))
    comments = rank(results.comments)
    if publish and comments:
        new = unseen(pull, comments)
        comments = [c for c in comments if key(c) in live.posted or c in new]
    current = pull.fetch()
    if current["head"]["sha"] != sha or current["state"] != "open" or current["draft"]:
        record["status"] = "stale"
        return

    skipped += results.unread + max(0, current.get("changed_files", len(files)) - len(files))
    incomplete = bool(skipped or results.warnings or results.unsettled)
    earlier = verdict.completed([r.get("body") or "" for r in target.reviews] + [target.shown])
    patchy = bool(since and since not in earlier)
    complete = bool(results.reviewed and whole_code and not (incomplete or excluded or patchy))
    verdicts = {s["id"]: s for s in results.settled}
    settled = [explained(pull, sha, dict(f, **verdicts[f["id"]])) for f in pr["open_findings"] if f["id"] in verdicts]
    gone = {f["comment"] for f in settled} | set(live.posted.values() if live else ())
    before = still_open(pull, pr)
    if before is not None:
        before = [f for f in before if f["comment"] not in gone]
    decision = verdict.decide(severities(before, comments), complete)
    event = verdict.event(decision, config, pr)
    offered = {label["name"] for label in pr.get("available_labels") or ()}
    labels = [] if incomplete else [name for name in results.labels if name in offered][:MOST_LABELS]
    record.update(eligible=len(comments), status="skipped" if publish else "dry_run", comments=comments,
                  verdict=decision, event=event, labels=labels)

    notes = presentation.notes(
        sha, since, results.reviewed, warnings=sorted(results.warnings), skipped=skipped, excluded=excluded,
        images=sum(f["patch"].startswith(UNOPENED) for f in chosen),
        patches_only=chosen and not whole_code, patchy=patchy, known=before is not None,
        helped=presentation.asked(results.helpers, comments), spent=results.spent)
    body = presentation.overview(
        target.marker + verdict.COMPLETE * complete, decision, rank(comments + (before or [])),
        results.review, notes, results.model, results.reviewed, before is not None, Settings.load().edge,
        settled and presentation.closed(settled, pr["html_url"]), presentation.unconfirmed(results.unsettled))
    if publish and target.questions:
        await respond(target, results.answer)
    if not publish:
        show(comments, body, dict(verdict=decision, event=event, labels=labels, settled=results.settled, answer=results.answer))
    elif chosen or skipped:
        event, labels = await post(target, [c for c in comments if key(c) not in live.posted], settled, event, body, labels)
        record.update(status="published", published=len(comments), event=event, labels=labels)
    print(pull.path, sha[:8], len(comments), "findings", "live" if publish else "dry run", flush=True)
    target.store.complete((target.key, target.run_id), target.scope, sha)


def explained(pull, sha, finding):
    fix = shown_fix(finding["since"] or [], finding, finding["evidence"]) if finding["outcome"] == "fixed" else None
    return dict(finding, fix=fix, fixed_by=fix and fix["line"] and pull.commit_of(sha, fix["path"], fix["line"]))


async def announce(target):
    await coordinator.guard()
    body = presentation.started(target.sha, target.shown)
    try:
        if not target.overview:
            return target.pull.comment(body)
        target.pull.edit_comment(target.overview["id"], body)
    except GitHubError as error:
        print(target.pull.path, "start not announced", type(error).__name__, flush=True)
    return target.overview


def incremental(target, files, since, full):
    since = target.store.last_sha(target.scope) or since
    if full or not since:
        return files, None
    names = target.pull.changed_since(since, target.sha)
    return (files, None) if names is None else ([f for f in files if f["filename"] in names], since)


def agent_input(target, config, review_id, files, since):
    pull = target.pull
    pr = dict(target.pr, review_id=review_id, min_severity=config.get("min_severity", "medium"),
              exclude=config.get("exclude", []), open_findings=[], focus=target.focus,
              rules=file_rules(config, files), so_far=presentation.about(target.shown) if since else None)
    if not since:
        pr["available_labels"] = pull.available_labels(config.get("labels"), pr.get("labels") or ())
    if files:
        pr["guidance"] = guidance(pull.api, pull.root, target.base, config.get("guidance", GUIDANCE))
        pr["profiles"], ignored = profiles.load(pull, target.base)
        pr["skills"], missing = skills.load(pull, target.base, pr["profiles"].values())
        pr["notes"] = [*ignored, *missing]
        prior, pr["rejected"] = learn(pull, target.store)
        pr["prior"] = prior[-50:]
        earlier = [f for f in still_open(pull, pr) or () if f["commit"] and (f["commit"] != target.sha or f["replies"])]
        since = {commit: pull.files_since(commit, target.sha) for commit in {f["commit"] for f in earlier} - {target.sha}}
        since[target.sha] = []
        pr["open_findings"] = [dict(f, id=f"f{n}", since=since[f["commit"]]) for n, f in enumerate(earlier, 1)]
    return pr


def open_source(target, pr, files):
    settings = Settings.load()
    if not settings.repo_tools or not files:
        return nullcontext(), False
    pull, names, limits = target.pull, [f["filename"] for f in files], policy().sandbox
    if settings.backend == "sprites":
        return fly.Sandbox(limits, pull.repo, target.base, target.sha, pr["exclude"], names, target.token, pull.text), True
    if snapshot := prepare(pull.api, pull.repo, target.base, target.sha, names, pr["exclude"]):
        pr["snapshot"] = snapshot
        if settings.backend == "docker":
            return docker.Sandbox(limits, local(pr)), True
    return nullcontext(), bool(snapshot)


def severities(before, comments):
    new = [c["severity"] for c in comments]
    if before is None:
        return ["high"] if "high" in new else None
    return [f["severity"] for f in before] + new


async def respond(target, answer):
    pull, last = target.pull, target.questions[-1]
    await coordinator.guard()
    said = [c.get("body") or "" for c in mine(pull.conversation() + pull.diff_comments())]
    if last["id"] in helped(said, "answer"):
        return
    body = presentation.answered(last["id"], [focus(c["body"]) for c in target.questions], answer)
    if "path" in last:
        pull.reply(last.get("in_reply_to_id") or last["id"], body)
    else:
        pull.comment(body)


async def post(target, comments, settled, event, body, labels):
    pull = target.pull
    await coordinator.guard()
    for finding in settled:
        resolved = pull.resolve(finding["thread"])
        pull.reply(finding["comment"], presentation.settled(target.sha, finding, resolved, target.pr["html_url"]))
    review = dict(commit_id=target.sha, event=event, comments=[presentation.inline(c, Settings.load().edge) for c in comments])
    if event == "REQUEST_CHANGES":
        review["body"] = presentation.BLOCKED
    event = pull.review(review, [r for r in target.reviews if r.get("state") in ("APPROVED", "CHANGES_REQUESTED")])
    if target.overview:
        pull.edit_comment(target.overview["id"], body)
    else:
        pull.comment(body)
    return event, pull.add_labels(labels)


def show(comments, body, outcome):
    for c in comments:
        finding = {k: c.get(k) for k in ("path", "line", "severity", "proven", "tested", "body", "profile")}
        print("dry run finding", json.dumps(finding, ensure_ascii=False), flush=True)
    print("dry run overview", body, sep="\n", flush=True)
    print("dry run verdict", json.dumps(outcome), flush=True)
