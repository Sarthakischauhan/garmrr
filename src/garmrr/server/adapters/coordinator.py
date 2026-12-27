"""Client for the Cloudflare Worker: the lease and the log its Durable Object keeps for a pull request, and its webhook."""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
import uuid
from contextvars import ContextVar
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)
active = ContextVar("review_lease", default=None)
LEASE = 90
MARGIN = 15
RETRY = 3


def trusted(url):
    parts = urlsplit(url)
    return parts.scheme == "https" or bool(parts.scheme == "http" and re.fullmatch(r"[a-z][a-z0-9_-]*", parts.hostname or ""))


def transient(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


class Lease:
    def __init__(self, job, delivery, sha):
        installation, repo, number, kind = job
        self.sha = sha
        self.current = None
        self.until = 0
        self.reason = None
        self.nudged = threading.Event()
        self.entries, self.part = [], 0
        self.fields = dict(scope=f"{installation}:{repo.lower()}:{number}",
                           delivery=delivery, owner=uuid.uuid4().hex, kind=kind, sha=sha)

    async def send(self, action, **more):
        started = time.monotonic()
        url = os.environ["COORDINATOR_URL"].rstrip("/")
        if not trusted(url):
            raise ValueError("HTTPS coordinator required")
        data = json.dumps(dict(self.fields, **more, reason=self.reason, timestamp=int(time.time()), action=action)).encode()
        sig = hmac.new(os.environ["QUEUE_SECRET"].encode(), b"lease:" + data, hashlib.sha256)
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            response = await client.post(url + "/lease", content=data, headers={"X-Garmrr-Lease": sig.hexdigest()})
        result = response.raise_for_status().json()
        if result["state"] == "claimed":
            self.fields["generation"] = result["generation"]
        if result["state"] == "failed":
            self.reason = result.get("reason")
        if result["state"] == "recalled":
            self.entries = result["entries"]
        if result["state"] in ("claimed", "renewed"):
            self.until = started + LEASE - MARGIN
        return result["state"]

    async def release(self, reason=None):
        self.reason = reason
        try:
            await self.send("release")
        except (httpx.HTTPError, ValueError, KeyError):
            log.warning("Lease release failed, waiting for expiry")

    async def confirm(self, action, **more):
        while True:
            try:
                return await self.send(action, **more)
            except httpx.HTTPError as exc:
                if not transient(exc) or time.monotonic() + RETRY >= self.until:
                    raise
                log.warning("Lease %s retrying after %s", action, type(exc).__name__)
            await asyncio.sleep(RETRY)

    async def recall(self):
        """What the agent did here before. Without it the agent still works, it only starts from nothing."""
        try:
            await self.confirm("recall")
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            log.warning("Log not read after %s", type(exc).__name__)
        return self.entries

    async def remember(self, entry):
        self.part += 1
        try:
            if await self.confirm("remember", entry=entry, part=self.part) != "remembered":
                log.warning("Log not written, the lease is lost")
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            log.warning("Log not written after %s", type(exc).__name__)

    async def check(self):
        if await self.confirm("renew") != "renewed":
            raise RuntimeError("Review lease lost")


def send_event(url, event, delivery):
    body = json.dumps(event).encode()
    signature = hmac.new(os.environ["WEBHOOK_SECRET"].encode(), body, hashlib.sha256).hexdigest()
    try:
        return httpx.post(url, content=body, timeout=10, headers={
            "Content-Type": "application/json", "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": delivery, "X-Hub-Signature-256": "sha256=" + signature}).status_code
    except httpx.TransportError:
        return None


async def guard():
    if lease := active.get():
        await lease.check()
