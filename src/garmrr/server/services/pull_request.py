"""Wake the agent of a pull request, and decide what for before spending anything on it."""

from contextlib import nullcontext
from dataclasses import replace
from functools import partial

from garmrr.agent import OutOfQuota, tracing
from garmrr.agent.models.text import reason
from garmrr.server.adapters import coordinator
from garmrr.server.adapters.github.auth import GitHubError, allowed, clone_token, installation_client
from garmrr.server.adapters.github.content import load_config
from garmrr.server.adapters.github.pull_request import PullRequest, mine
from garmrr.server.models import presentation
from garmrr.server.models.commands import TRUSTED, accepted, commands, helped, review_markers
from garmrr.server.models.job import Job
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import brief, conversation, events, overview, review
from garmrr.server.services.conversation import acknowledge, finish
from garmrr.server.services.target import Target
from garmrr.server.settings import Settings


async def handle(db, job, transport=None):
    installation, repo, number, kind = job = Job(*job)
    if not allowed(installation):
        return
    publish, store = Settings.load().publish, Reviews(db)
    with installation_client(installation, transport) as api:
        pull = PullRequest(api, repo, number)
        pr = pull.fetch()
        commits = kind == "review"
        lease = coordinator.active.get()
        if lease and lease.sha:
            if lease.sha != pr["head"]["sha"]:
                return
            if commits:
                lease.current = partial(pull.is_current, lease.sha)
        if lease:
            lease.fields["sha"] = pr["head"]["sha"]
        token = partial(clone_token, installation, repo, transport)
        if kind == "closed":
            if pr.get("merged"):
                await events.wake(pull, store, pr, "merged", publish, token)
            return
        if commits or job.talks:
            await wake(pull, store, pr, publish, token, commits)
        if publish and not commits:
            try:
                await overview.recount(pull, pr)
            except (GitHubError, RuntimeError) as error:
                if kind == "recount":
                    raise
                print(pull.path, "not recounted after a reply", type(error).__name__, flush=True)


async def wake(pull, store, pr, publish, token=nullcontext, commits=True):
    """Give the agent what waits for it: commits to review if `commits`, and what people said, one conversation at a time."""
    if commits:
        reviews = await own_reviews(pull, pr["head"]["sha"]) if publish else []
        commits = not pr["draft"]
    else:
        reviews = mine(pull.reviews())
    comments = pull.conversation()
    said = comments + (replies(pull) if commits else pull.diff_comments())
    shown, orders = overview.latest(mine(comments)), accepted(said) if commits else []
    if publish:
        acknowledge(pull, orders)
    markers = review_markers(bodies([*reviews, *([shown] if shown else [])])) if publish else []
    target = Target(pull, store, pr, publish, token, commands(said)[0], reviews, shown, commits=False, talk=comments)
    config, since = load_config(pull.api, pull.root, target.base), markers[-1][0] if markers else None
    outdated, failed = False, None
    waits = conversation.waiting(comments, said, store)
    if commits and (due := plan(target, config, said, markers)):
        ask = conversation.instructed(said, {request for _, request in markers}, store) or (waits.pop(0) if waits else None)
        status = await perform(replace(target, commits=True, ask=ask), config, since, full=due == "full")
        outdated = status == "stale"
    for ask in waits:
        if all(store.is_answered(c["id"]) for c in ask.comments):
            continue
        try:
            shown = overview.latest(mine(pull.conversation()))
            await perform(replace(target, overview=shown, ask=ask), config, since)
        except OutOfQuota:
            raise
        except Exception as error:
            print(pull.path, "question", ask.comments[-1]["id"], reason(error), flush=True)
            failed = failed or error
    if failed:
        raise failed
    if publish and not outdated:
        finish(pull, orders)


def plan(target, config, said, markers):
    """Whether these commits need a review, and if someone wants all of it."""
    pull, store, (request, full, paused, helps) = target.pull, target.store, commands(said)
    if target.publish:
        help_reply(pull, store, set(helps) - helped(bodies(mine(said))))
    if store.is_done(target.key):
        return None
    fresh = request and not store.is_done(target.run_id) and request not in {r for _, r in markers}
    if (paused or not config.get("automatic", True)) and not fresh:
        return None
    if target.pr.get("author_association") not in TRUSTED and not fresh:
        print(pull.path, "not reviewed: the author is outside the team. A collaborator can comment /garmrr", flush=True)
        return None
    if (target.sha, request) in markers:
        store.mark_done(target.key)
        return None
    return "full" if fresh and full else "new"


async def perform(target, config, since, full=False):
    pull, pr, publish = target.pull, target.pr, target.publish
    if publish and target.ask:
        acknowledge(pull, target.ask.comments)
    listener = conversation.Listener(pull, target.store, publish, target.ask)
    target = replace(target, listen=listener.listen, history=brief.history(target))
    with target.store.run(pull.path, target.sha) as record, tracing.span(
        "garmrr.pull_request", "chain", **tracing.pull_request(pull, pr, publish), review_id=record["id"]
    ) as observation:
        tracing.annotate(observation, input={
            "pull_request": f"{pull.repo}#{pull.number}", "sha": target.sha, "title": pr.get("title"), "publish": publish,
            **({"ask": target.ask.data["request"]} if target.ask else {})})
        results = await review.run(target, config, record, since=since, full=full)
        tracing.annotate(observation, output={
            k: record.get(k) for k in ("status", "published", "verdict", "event", "labels", "comments")})
    comments = [*(target.ask.comments if target.ask else []), *(listener.sent[id] for id in results.heard)]
    if comments and (target.ask or results.reply):
        await conversation.respond(pull, target.store, publish, comments, results.reply)
        if publish:
            for comment in comments:
                finish(pull, [comment])
    return record["status"]


async def own_reviews(pull, sha):
    await coordinator.guard()
    reviews = mine(pull.reviews())
    old = [r for r in reviews if r.get("state") == "APPROVED" and r.get("commit_id") != sha]
    pull.withdraw(old, "New commits arrived after this approval.")
    return [dict(r, state="DISMISSED") if r in old else r for r in reviews]


def replies(pull):
    try:
        return pull.diff_comments()
    except GitHubError as error:
        print(pull.path, "replies not read", type(error).__name__, flush=True)
        return []


def help_reply(pull, store, helps):
    if pending := store.unhelped(sorted(helps)):
        pull.comment("".join(f"<!-- garmrr-help:{i} -->\n" for i in pending) + presentation.HELP)
        store.mark_helped(pending)


def bodies(items):
    return [item.get("body") or "" for item in items]
