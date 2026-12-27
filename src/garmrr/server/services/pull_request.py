"""Decide whether a pull request needs a review, before spending anything on one."""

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
from garmrr.server.models.commands import TRUSTED, accepted, commands, helped, questions, review_markers
from garmrr.server.models.job import Job
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import conversation, overview, review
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
        lease = coordinator.active.get()
        if lease and lease.sha:
            if lease.sha != pr["head"]["sha"]:
                return
            if kind == "review":
                lease.current = partial(pull.is_current, lease.sha)
        if lease:
            lease.fields["sha"] = pr["head"]["sha"]
        if kind == "review":
            await process(pull, store, pr, publish, token=partial(clone_token, installation, repo, transport))
            return
        if job.talks:
            await chat(pull, store, pr, publish, token=partial(clone_token, installation, repo, transport))
        if publish:
            try:
                await overview.recount(pull, pr)
            except (GitHubError, RuntimeError) as error:
                if kind == "recount":
                    raise
                print(pull.path, "not recounted after a reply", type(error).__name__, flush=True)


async def chat(pull, store, pr, publish, token=nullcontext):
    comments = pull.conversation()
    said = comments + pull.diff_comments()
    request, *_ = commands(said)
    config, failed = load_config(pull.api, pull.root, pr["base"]["sha"]), None
    for ask in conversation.waiting(comments, said, store):
        if all(store.is_answered(c["id"]) for c in ask.comments):
            continue
        if publish:
            acknowledge(pull, ask.comments)
        try:
            shown = overview.latest(mine(pull.conversation()))
            target = Target(pull, store, pr, publish, token, request, mine(pull.reviews()), shown, ask=ask)
            await perform(target, config)
        except OutOfQuota:
            raise
        except Exception as error:
            print(pull.path, "question", ask.comments[-1]["id"], reason(error), flush=True)
            failed = failed or error
    if failed:
        raise failed


async def process(pull, store, pr, publish, token=nullcontext):
    reviews = await own_reviews(pull, pr["head"]["sha"]) if publish else []
    if pr["draft"]:
        return
    comments = pull.conversation()
    said = comments + replies(pull)
    orders = accepted(said)
    if publish:
        acknowledge(pull, orders)
    outdated = await consider(pull, store, pr, publish, token, reviews, comments, said)
    if publish and not outdated:
        finish(pull, orders)


async def consider(pull, store, pr, publish, token, reviews, comments, said):
    request, full, paused, helps = commands(said)
    markers, shown = [], None
    if publish:
        ours = mine(comments)
        help_reply(pull, store, set(helps) - helped(bodies(ours)))
        shown = overview.latest(ours)
        markers = review_markers(bodies([*reviews, *([shown] if shown else [])]))
    target = Target(pull, store, pr, publish, token, request, reviews, shown)
    if store.is_done(target.key):
        return
    config = load_config(pull.api, pull.root, target.base)
    served = store.is_done(target.run_id) or request in {r for _, r in markers}
    fresh = request and not served
    if (paused or not config.get("automatic", True)) and not fresh:
        return
    if pr.get("author_association") not in TRUSTED and not fresh:
        print(pull.path, "not reviewed: the author is outside the team. A collaborator can comment /garmrr", flush=True)
        return
    if (target.sha, request) in markers:
        store.mark_done(target.key)
        return
    if fresh:
        target = replace(target, questions=questions(said, {r for _, r in markers}))
    status = await perform(target, config, since=markers[-1][0] if markers else None, full=fresh and full)
    return status == "stale"


async def perform(target, config, since=None, full=False):
    pull, pr, publish = target.pull, target.pr, target.publish
    listener = conversation.Listener(pull, target.store, publish, target.ask)
    target = replace(target, listen=listener.listen)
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
