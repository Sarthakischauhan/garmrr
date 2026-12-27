"""Run one queued job under its pull request's lease. Cloudflare owns pending work, this process only live tasks."""

import asyncio
import logging
from contextlib import suppress
from functools import partial

from garmrr.agent import OutOfQuota
from garmrr.agent.models.text import reason
from garmrr.server.adapters.coordinator import Lease, active
from garmrr.server.adapters.github.auth import GitHubError
from garmrr.server.repositories.database import connect
from garmrr.server.services import failures
from garmrr.server.settings import Settings

log = logging.getLogger(__name__)
running = {}


async def execute(job, lease, handle):
    async def heartbeat():
        while True:
            await asyncio.sleep(20)
            await lease.check()
            try:
                if lease.current and not await asyncio.to_thread(lease.current):
                    return
            except GitHubError as exc:
                log.warning("Head check skipped after %s", type(exc).__name__)

    async def review():
        with connect() as db:
            await handle(db, job)

    token = active.set(lease)
    beat = asyncio.create_task(heartbeat())
    run = asyncio.create_task(review())
    try:
        done, _ = await asyncio.wait([run, beat], return_when=asyncio.FIRST_COMPLETED)
        if run in done:
            await run
        else:
            await beat
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
        await lease.confirm("finish")
    except (Exception, asyncio.CancelledError) as exc:
        log.warning("Review interrupted for %s by %s", lease.fields["delivery"], reason(exc))
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        await lease.release("quota" if isinstance(exc, OutOfQuota) else None)
    finally:
        active.reset(token)
        for task in (run, beat):
            task.cancel()
        await asyncio.gather(run, beat, return_exceptions=True)


async def in_thread(job, lease, handle):
    cancel, stopping = None, False

    async def main():
        nonlocal cancel
        cancel = partial(asyncio.get_running_loop().call_soon_threadsafe, asyncio.current_task().cancel)
        if stopping:
            asyncio.current_task().cancel()
        await execute(job, lease, handle)

    thread = asyncio.ensure_future(asyncio.to_thread(lambda: asyncio.run(main())))
    try:
        await asyncio.shield(thread)
    except asyncio.CancelledError:
        stopping = True
        if cancel:
            with suppress(RuntimeError):
                cancel()
        await asyncio.gather(thread, return_exceptions=True)
        raise


async def stop(tasks):
    running = [task for task in tasks if isinstance(task, asyncio.Task)]
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)


def steer(job, lease):
    """Tell the running job to look. This one stays in the queue, and answers the comment itself if the agent never saw it."""
    lease.nudged.set()
    print(f"/repos/{job.repo}/pulls/{job.number} {job.kind}", flush=True)


async def dispatch(tasks, job, message, handle):
    sha = None
    if message["event"] == "pull_request":
        sha = (message["payload"]["pull_request"].get("head") or {}).get("sha")
    lease = Lease(job, message["delivery"], sha)
    scope = lease.fields["scope"]
    if job.talks and scope in running:
        steer(job._replace(kind="steer"), running[scope])
        return "pending"
    if len(tasks) >= Settings.load().workers:
        return "pending"
    tasks.add(lease)
    try:
        state = await lease.send("claim")
        if state == "claimed":
            task = asyncio.create_task(in_thread(job, lease, handle))
            tasks.add(task)
            running[scope] = lease
            task.add_done_callback(tasks.discard)
            task.add_done_callback(lambda _: running.pop(scope) if running.get(scope) is lease else None)
            return "pending"
        if state == "failed":
            try:
                await asyncio.to_thread(failures.report, job, message["delivery"], sha, lease.reason)
                return "done"
            except Exception as exc:
                log.warning("Failure of %s not reported: %s", message["delivery"], reason(exc))
        return state
    finally:
        tasks.discard(lease)
