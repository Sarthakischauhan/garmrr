"""Fly Sprites. One method per Fly operation, no review logic."""

import asyncio
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager

import httpx

log = logging.getLogger(__name__)


async def network(box, rules):
    """Replace the network policy and return what Fly saved. Fly's client cannot limit a host to some methods."""
    async with httpx.AsyncClient(timeout=30, headers={"Authorization": f"Bearer {os.environ['SPRITES_TOKEN']}"}) as http:
        url = f"{box.client.base_url.rstrip('/')}/v1/sprites/{box.name}/policy/network"
        (await http.post(url, json={"rules": rules})).raise_for_status()
        return (await http.get(url)).raise_for_status().json().get("rules")


class Sprite:
    def __init__(self, box, deadline):
        self.box, self.deadline = box, deadline
        self.lost = False

    async def run(self, *args, timeout=30, cwd=None):
        from sprites import ExecError

        try:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Sprite expired")
            async with asyncio.timeout(remaining):
                result = await self.box.run(*args, timeout=timeout, capture_output=True, check=True, cwd=cwd)
        except Exception as exc:
            if time.monotonic() >= self.deadline or not isinstance(exc, (ExecError, TimeoutError)):
                self.lost = True
            raise
        self.lost = False
        return (result.stdout or b"").decode("utf-8", "replace")

    async def succeeds(self, *args):
        try:
            await self.box.run(*args, timeout=10, capture_output=True, check=True)
            return True
        except Exception:
            return False

    async def write(self, path, data):
        await (self.box.filesystem("/") / path).write_bytes(data)

    async def allow_network(self, *hosts, methods=None):
        limit = {"methods": methods} if methods else {}
        rules = [{"domain": h, "action": "allow", **limit} for h in hosts] or [{"domain": "*", "action": "deny"}]
        saved = await network(self.box, rules) or []
        if len(saved) != len(rules) or not all(rule in saved for rule in rules):
            raise RuntimeError("Sprite network policy was not confirmed")


@asynccontextmanager
async def create_sprite(seconds):
    from sprites import AsyncSpritesClient

    name = f"garmrr-{int(time.time() + seconds + 0.999)}-{uuid.uuid4().hex[:20]}"
    async with AsyncSpritesClient(token=os.environ["SPRITES_TOKEN"]) as client:
        print("creating sprite", name, flush=True)
        started = time.monotonic()
        timer = None

        async def expire():
            await asyncio.sleep(max(0, started + seconds - time.monotonic()))
            await client.destroy_sprite(name)

        try:
            async with asyncio.timeout(seconds):
                box = await client.create_sprite(name)
            timer = asyncio.create_task(expire())
            sprite = Sprite(box, started + seconds)
            await sprite.allow_network()
            yield sprite
        finally:
            if timer is not None and not timer.done():
                timer.cancel()
            if timer is not None:
                await asyncio.gather(timer, return_exceptions=True)
            if timer is None or timer.cancelled() or timer.exception() is not None:
                await asyncio.shield(client.destroy_sprite(name))
            print("deleted sprite", name, "elapsed_seconds", round(time.monotonic() - started, 2), flush=True)


async def sweep(client):
    from sprites import ListOptions

    options = ListOptions(prefix="garmrr-")
    expired = []
    while True:
        page = await client.list_sprites(options)
        for sprite in page.sprites:
            match = re.fullmatch(r"garmrr-([0-9]{10})-[0-9a-f]{20}", sprite.name)
            if match and int(match[1]) <= time.time():
                expired.append(sprite.name)
        if not page.has_more:
            break
        if not page.next_continuation_token or page.next_continuation_token == options.continuation_token:
            raise RuntimeError("Missing Sprite continuation token")
        options.continuation_token = page.next_continuation_token
    for name in expired:
        try:
            await client.destroy_sprite(name)
        except Exception:
            log.warning("Failed to reclaim expired Sprite %s", name)


async def reap():
    from sprites import AsyncSpritesClient

    async with AsyncSpritesClient(token=os.environ["SPRITES_TOKEN"]) as client:
        await sweep(client)


if __name__ == "__main__":
    asyncio.run(reap())
