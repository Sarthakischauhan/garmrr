"""What the agent gets when it is woken: what is new, its history, what is known about the pull request, and the code."""

from contextlib import nullcontext

from garmrr.agent.codebase import local
from garmrr.agent.history import History
from garmrr.agent.session import file_rules
from garmrr.agent.settings import Settings as AgentSettings
from garmrr.agent.settings import policy
from garmrr.sandbox import docker, fly
from garmrr.server.adapters.github.content import guidance
from garmrr.server.adapters.github.snapshot import prepare
from garmrr.server.models import presentation
from garmrr.server.models.config import GUIDANCE
from garmrr.server.services import profiles, skills
from garmrr.server.services.conversation import discussed
from garmrr.server.services.feedback import learn, still_open
from garmrr.server.settings import Settings


def incremental(target, files, since, full, complete=()):
    since = target.store.last_sha(target.scope) or since
    if full or not since:
        return files, None
    if since == target.sha and since in complete and not target.commits:
        return [], since
    names = target.pull.changed_since(since, target.sha)
    return (files, None) if names is None else ([f for f in files if f["filename"] in names], since)


def history(target, name=None):
    folder = AgentSettings.load().session_dir
    return History(folder, f"{name}:{target.scope}" if name else target.scope) if folder and target.publish else None


def agent_input(target, config, review_id, files, since, known=()):
    pull = target.pull
    pr = dict(target.pr, review_id=review_id, min_severity=config.get("min_severity", "medium"),
              exclude=config.get("exclude", []), open_findings=[], review=target.commits, reviewed_files=[*known],
              rules=file_rules(config, files or known), ask=target.ask and target.ask.data,
              so_far=presentation.about(target.shown) if since or target.ask else None)
    if files or target.ask:
        pr["author"] = (target.pr.get("user") or {}).get("login")
        pr["commits"], pr["issues"] = pull.commits(), pull.issues()
        if not target.ask or target.ask.root:
            pr["conversation"] = discussed(target.talk)
    if not since:
        pr["available_labels"] = pull.available_labels(config.get("labels"), pr.get("labels") or ())
    if files or target.ask:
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
    if not settings.repo_tools or not (files or target.ask):
        return nullcontext(), False
    pull, names, limits = target.pull, [f["filename"] for f in files], policy().sandbox
    if settings.backend == "sprites":
        return fly.Sandbox(limits, pull.repo, target.base, target.sha, pr["exclude"], names, target.token, pull.text), True
    if snapshot := prepare(pull.api, pull.repo, target.base, target.sha, names, pr["exclude"]):
        pr["snapshot"] = snapshot
        if settings.backend == "docker":
            return docker.Sandbox(limits, local(pr)), True
    return nullcontext(), bool(snapshot)
