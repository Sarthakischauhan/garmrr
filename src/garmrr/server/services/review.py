"""Run the agent on what it was woken for. If it handed in a review, decide the verdict and have it posted."""

import time
from dataclasses import replace

from garmrr.agent.models.comment import rank
from garmrr.agent.models.diff import UNOPENED, shown_fix
from garmrr.agent.models.usage import price
from garmrr.agent.session import select
from garmrr.agent.tools.finish import MOST_LABELS
from garmrr.server.models import presentation, verdict
from garmrr.server.services import brief, posting, session
from garmrr.server.services.feedback import still_open, unseen
from garmrr.server.settings import Settings


async def run(target, config, record, since, full):
    started = time.monotonic()
    pull, sha, publish = target.pull, target.sha, target.publish
    files = pull.files(target.base, sha)
    earlier = verdict.completed([r.get("body") or "" for r in target.reviews] + [target.shown])
    scope, since = brief.incremental(target, files, since, full, earlier)
    chosen, skipped, excluded = select(scope, config)
    known, *_ = select([f for f in files if f not in scope], config)
    if publish and chosen and target.commits:
        target = replace(target, overview=await posting.announce(target))
    pr = brief.agent_input(target, config, record["id"], chosen, since, known)
    machine, whole_code = brief.open_source(target, pr, [*chosen, *known])
    async with machine as sandbox:
        results = session.Result(review=pr["so_far"])
        if chosen or target.ask:
            results = await session.review(pr, chosen, record, sandbox, started, target.listen, target.history)
    total = priced(target, results)
    comments = rank(results.comments)
    if publish and comments:
        comments = unseen(pull, comments)
    current = pull.fetch()
    moved = current["head"]["sha"] != sha or current["state"] != "open" or current["draft"]
    if not target.commits and not results.review:
        posted = comments if publish and not moved else []
        if posted:
            await posting.comment(target, posted)
        if publish:
            await posting.reprice(target, total)
        record.update(status="answered", published=len(posted))
        return results
    if moved:
        record["status"] = "stale"
        return results

    reviewed = results.reviewed if chosen or not target.ask else len(known)
    skipped += results.unread + max(0, current.get("changed_files", len(files)) - len(files))
    incomplete = bool(skipped or results.warnings)
    patchy = bool(since and since not in earlier)
    complete = bool(reviewed and whole_code and not (incomplete or excluded or patchy))
    verdicts = {s["id"]: s for s in results.settled}
    settled = [explained(pull, sha, dict(f, **verdicts[f["id"]])) for f in pr["open_findings"] if f["id"] in verdicts]
    gone = {f["comment"] for f in settled}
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
        sha, since if chosen else None, reviewed, warnings=sorted(results.warnings), skipped=skipped, excluded=excluded,
        images=sum(f["patch"].startswith(UNOPENED) for f in chosen),
        patches_only=(chosen or target.ask) and not whole_code, patchy=patchy, known=before is not None,
        helped=presentation.asked(results.helpers), spent=results.spent, total=total)
    body = presentation.overview(
        target.marker + verdict.COMPLETE * complete, decision, rank(comments + (before or [])),
        results.review, notes, results.model, reviewed, before is not None, Settings.load().edge,
        settled and presentation.closed(settled, pr["html_url"]))
    if not publish:
        posting.show(comments, body, dict(
            verdict=decision, event=event, labels=labels, settled=results.settled))
    elif chosen or skipped or target.ask:
        event, labels = await posting.post(target, comments, settled, event, body, labels)
        record.update(status="published", published=len(comments), event=event, labels=labels)
    print(pull.path, sha[:8], len(comments), "findings", "live" if publish else "dry run", flush=True)
    target.store.complete((target.key, target.run_id), target.scope, sha)
    return results


def priced(target, results):
    """What the pull request has cost, questions included. Hosts lose their disk, so the overview remembers it too."""
    runs = [(report.get("session") or {}).get("session") or {} for report in target.store.reports(target.pull.path)]
    return max(sum(map(price, runs)), presentation.price(target.shown)) + ((results.spent or {}).get("cost") or 0)


def explained(pull, sha, finding):
    fix = shown_fix(finding["since"] or [], finding, finding["evidence"]) if finding["outcome"] == "fixed" else None
    return dict(finding, fix=fix, fixed_by=fix and fix["line"] and pull.commit_of(sha, fix["path"], fix["line"]))


def severities(before, comments):
    new = [c["severity"] for c in comments]
    if before is None:
        return ["high"] if "high" in new else None
    return [f["severity"] for f in before] + new
