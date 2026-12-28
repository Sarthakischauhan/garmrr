"""POST /jobs: the Cloudflare Queue delivers events here and keeps asking until one is done."""

import hashlib
import hmac
import json
import math
import os
import re
import time

from fastapi import APIRouter, Request, Response

from garmrr.server.adapters.github.auth import allowed
from garmrr.server.models.commands import TRUSTED, is_ask, is_command
from garmrr.server.models.job import Job
from garmrr.server.services import jobs
from garmrr.server.services.pull_request import handle

router = APIRouter()
ACTIONS = {"opened", "reopened", "synchronize", "ready_for_review"}


def signed(secret, body, signature):
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest("sha256=" + digest, signature or "")


def route(event, payload):
    installation = (payload.get("installation") or {}).get("id")
    repo = (payload.get("repository") or {}).get("full_name")
    if not installation or not repo:
        return None
    if event == "pull_request" and payload.get("action") in ACTIONS:
        return Job(installation, repo, payload["pull_request"]["number"], "review")
    if event == "pull_request" and payload.get("action") == "closed":
        return Job(installation, repo, payload["pull_request"]["number"], "closed")
    if event == "pull_request_review_thread" and payload.get("action") in ("resolved", "unresolved"):
        return Job(installation, repo, payload["pull_request"]["number"], "recount")
    comment = payload.get("comment") or {}
    if payload.get("action") != "created" or (comment.get("user") or {}).get("type") == "Bot":
        return None
    if comment.get("author_association") not in TRUSTED:
        return None
    kind = "review" if is_command(comment) else "question" if comment.get("type") == "question" or is_ask(comment) else "comment"
    if event == "issue_comment" and "pull_request" in (payload.get("issue") or {}):
        number = payload["issue"]["number"]
    elif event == "pull_request_review_comment":
        number = payload["pull_request"]["number"]
    else:
        return None
    if kind == "comment" and not comment.get("in_reply_to_id"):
        return None
    return Job(installation, repo, number, kind)


@router.post("/jobs")
async def deliver(request: Request):
    signature = request.headers.get("X-Garmrr-Signature", "")
    if not re.fullmatch(r"sha256=[0-9a-f]{64}", signature):
        return Response(status_code=401)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            return Response(status_code=413)
        body.extend(chunk)
    if not signed(os.environ["QUEUE_SECRET"], body, signature):
        return Response(status_code=401)
    try:
        message = json.loads(body)
        delivery = message["delivery"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", delivery):
            return Response(status_code=400)
        ts = message["timestamp"]
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
            return Response(status_code=400)
        if abs(time.time() - ts) > 300:
            return Response(status_code=401)
        job = route(message["event"], message["payload"])
    except (TypeError, KeyError, ValueError, AttributeError):
        return Response(status_code=400)
    state = "done"
    if job and allowed(job[0]):
        state = await jobs.dispatch(request.app.state.active_jobs, job, message, handle)
    if state == "done":
        return Response(status_code=200, headers={"X-Garmrr-Done": delivery})
    if state == "failed":
        return Response(status_code=503)
    return Response(status_code=202, headers={"X-Garmrr-Pending": delivery})
