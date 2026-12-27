"""Instant end-to-end product and regression tests over real HTTP, HMAC, JWT, SQLite, and tools."""

import base64
import hashlib
import hmac
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from garmrr.server.app import create_app
from garmrr.server.models import presentation, verdict
from tests.fixtures import played

QUEUE_SECRET = "e2e-queue-secret-at-least-32-characters-long"
BOT_LOGIN = "garmrr[bot]"


def make_rsa_pem():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def sign_job(body_bytes):
    return "sha256=" + hmac.new(QUEUE_SECRET.encode(), body_bytes, hashlib.sha256).hexdigest()


class LocalPlatform:
    def __init__(self, repo="acme/demo", number=7, base_sha="a" * 40, head_sha="b" * 40):
        self.repo = repo
        self.number = number
        self.lock = threading.Lock()
        self.pr = {
            "number": number,
            "title": "Fix billing total",
            "body": "Handles empty carts.",
            "state": "open",
            "draft": False,
            "author_association": "OWNER",
            "user": {"login": "alice"},
            "html_url": f"https://github.com/{repo}/pull/{number}",
            "base": {"sha": base_sha},
            "head": {"sha": head_sha},
            "labels": [],
            "changed_files": 1,
        }
        self.files_by_sha = {
            head_sha: [
                {
                    "filename": "cart.py",
                    "status": "modified",
                    "changes": 2,
                    "patch": "@@ -1,3 +1,3 @@\n def total(items):\n-    return sum(items)\n+    return sum(items) / len(items)",
                }
            ]
        }
        self.contents = {
            (base_sha, ".garmrr.json"): json.dumps({"approve": True, "block": True, "labels": ["bug", "clean"]}),
            (head_sha, "cart.py"): "def total(items):\n    return sum(items) / len(items)\n",
            (base_sha, "cart.py"): "def total(items):\n    return sum(items)\n",
        }
        self.repo_labels = [{"name": "bug", "description": "Something is broken"}, {"name": "clean", "description": "Clean"}]
        self.added_labels = []
        self.issue_comments = []
        self.diff_comments = []
        self.reviews = []
        self.reactions = {}
        self.reaction_reads = []
        self.threads = {}
        self.compare_files = {}
        self.blame_commits = {}
        self.next_id = 100
        self.token_mints = 0

        self.leases = {}
        self.done_deliveries = set()
        self.failed_deliveries = {}
        self.lease_events = []
        self.force_failed = {}

        platform = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def send_json(self, status, data):
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def read_body(self):
                length = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(length)

            def do_GET(self):
                with platform.lock:
                    self._handle_get()

            def do_POST(self):
                body = self.read_body()
                with platform.lock:
                    self._handle_post(body)

            def do_PATCH(self):
                body = self.read_body()
                with platform.lock:
                    self._handle_patch(body)

            def do_PUT(self):
                body = self.read_body()
                with platform.lock:
                    self._handle_put(body)

            def do_DELETE(self):
                with platform.lock:
                    self._handle_delete()

            def _handle_get(self):
                parsed = urlsplit(self.path)
                path = parsed.path
                query = parse_qs(parsed.query)
                root = f"/repos/{platform.repo}"
                pr_root = f"{root}/pulls/{platform.number}"
                issue_root = f"{root}/issues/{platform.number}"

                if path == pr_root:
                    return self.send_json(200, platform.pr)
                if path == f"{pr_root}/files":
                    return self.send_json(200, platform.files_by_sha.get(platform.pr["head"]["sha"], []))
                if path == f"{pr_root}/reviews":
                    return self.send_json(200, platform.reviews)
                if path == f"{issue_root}/comments":
                    return self.send_json(200, platform.issue_comments)
                if path == f"{pr_root}/comments":
                    return self.send_json(200, platform.diff_comments)
                if path == f"{root}/labels":
                    return self.send_json(200, platform.repo_labels)
                if path.startswith(f"{root}/contents/"):
                    file_path = path[len(f"{root}/contents/"):]
                    ref = (query.get("ref") or [platform.pr["head"]["sha"]])[0]
                    text = platform.contents.get((ref, file_path))
                    if text is None:
                        return self.send_json(404, {"message": "Not Found"})
                    raw = text.encode()
                    return self.send_json(200, {
                        "type": "file",
                        "encoding": "base64",
                        "size": len(raw),
                        "content": base64.b64encode(raw).decode(),
                    })
                if path.startswith(f"{root}/compare/"):
                    spec = path[len(f"{root}/compare/"):]
                    since, _, head = spec.partition("...")
                    files = platform.compare_files.get((since, head))
                    if files is None:
                        files = platform.files_by_sha.get(head, [])
                    return self.send_json(200, {"status": "ahead", "files": files, "merge_base_commit": {"sha": since}})
                if path.startswith(f"{root}/collaborators/") and path.endswith("/permission"):
                    login = path.split("/")[-2]
                    perm = "write" if login in ("alice", "bob") else "read"
                    return self.send_json(200, {"permission": perm})
                if path.endswith("/reactions"):
                    cid = int(path.split("/")[-2])
                    platform.reaction_reads.append(cid)
                    return self.send_json(200, platform.reactions.get(cid, []))
                return self.send_json(404, {"message": f"Unhandled GET {path}"})

            def _handle_post(self, body):
                path = urlsplit(self.path).path
                if path == "/lease":
                    sig = self.headers.get("X-Garmrr-Lease", "")
                    expected = hmac.new(QUEUE_SECRET.encode(), b"lease:" + body, hashlib.sha256).hexdigest()
                    if not hmac.compare_digest(expected, sig):
                        return self.send_json(401, {"error": "bad signature"})
                    msg = json.loads(body)
                    return self.send_json(200, platform.handle_lease(msg))

                if path.startswith("/app/installations/") and path.endswith("/access_tokens"):
                    if not (self.headers.get("Authorization") or "").startswith("Bearer "):
                        return self.send_json(401, {"message": "missing jwt"})
                    platform.token_mints += 1
                    return self.send_json(201, {"token": f"ghs_e2e_{platform.token_mints}"})

                if path == "/graphql":
                    req = json.loads(body)
                    return self.send_json(200, platform.handle_graphql(req["query"], req.get("variables") or {}))

                root = f"/repos/{platform.repo}"
                pr_root = f"{root}/pulls/{platform.number}"
                issue_root = f"{root}/issues/{platform.number}"
                data = json.loads(body) if body else {}

                if path == f"{issue_root}/comments":
                    comment = platform.add_issue_comment(BOT_LOGIN, data["body"], assoc="NONE")
                    return self.send_json(201, comment)
                if path == f"{pr_root}/reviews":
                    rev_id = platform.alloc_id()
                    state_map = {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED", "COMMENT": "COMMENTED"}
                    review = {
                        "id": rev_id,
                        "user": {"login": BOT_LOGIN},
                        "commit_id": data["commit_id"],
                        "state": state_map[data["event"]],
                        "body": data.get("body", ""),
                    }
                    platform.reviews.append(review)
                    for item in data.get("comments") or ():
                        platform.add_finding_comment(
                            path=item["path"],
                            line=item.get("line"),
                            body=item["body"],
                            commit=data["commit_id"],
                        )
                    return self.send_json(200, review)
                if path == f"{pr_root}/comments":
                    comment = platform.add_finding_comment(
                        path=data["path"],
                        line=data.get("line"),
                        body=data["body"],
                        commit=data["commit_id"],
                        subject_type=data.get("subject_type"),
                    )
                    return self.send_json(201, comment)
                if path.startswith(f"{pr_root}/comments/") and path.endswith("/replies"):
                    parent_id = int(path.split("/")[-2])
                    reply = platform.add_diff_reply(parent_id, BOT_LOGIN, data["body"], assoc="NONE", is_bot=True)
                    return self.send_json(201, reply)
                if path == f"{issue_root}/labels":
                    for name in data.get("labels") or ():
                        if name not in platform.added_labels:
                            platform.added_labels.append(name)
                            platform.pr["labels"].append({"name": name})
                    return self.send_json(200, platform.pr["labels"])
                if path.endswith("/reactions"):
                    cid = int(path.split("/")[-2])
                    items = platform.reactions.setdefault(cid, [])
                    if not any(r["content"] == data["content"] and r["user"]["login"] == BOT_LOGIN for r in items):
                        rid = platform.alloc_id()
                        items.append({"id": rid, "content": data["content"], "user": {"login": BOT_LOGIN}})
                        platform.sync_reaction_counts(cid)
                    return self.send_json(201, items[-1])
                return self.send_json(404, {"message": f"Unhandled POST {path}"})

            def _handle_patch(self, body):
                path = urlsplit(self.path).path
                data = json.loads(body)
                if f"/repos/{platform.repo}/issues/comments/" in path:
                    cid = int(path.rsplit("/", 1)[-1])
                    for c in platform.issue_comments:
                        if c["id"] == cid:
                            c["body"] = data["body"]
                            return self.send_json(200, c)
                return self.send_json(404, {"message": f"Unhandled PATCH {path}"})

            def _handle_put(self, body):
                path = urlsplit(self.path).path
                if path.endswith("/dismissals"):
                    rid = int(path.split("/")[-2])
                    for r in platform.reviews:
                        if r["id"] == rid:
                            r["state"] = "DISMISSED"
                            return self.send_json(200, r)
                return self.send_json(404, {"message": f"Unhandled PUT {path}"})

            def _handle_delete(self):
                path = urlsplit(self.path).path
                if "/reactions/" in path:
                    parts = path.split("/")
                    cid, rid = int(parts[-3]), int(parts[-1])
                    items = platform.reactions.get(cid, [])
                    platform.reactions[cid] = [r for r in items if r["id"] != rid]
                    platform.sync_reaction_counts(cid)
                    return self.send_json(204, {})
                return self.send_json(404, {"message": f"Unhandled DELETE {path}"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.url = f"http://localhost:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def alloc_id(self):
        self.next_id += 1
        return self.next_id

    def sync_reaction_counts(self, cid):
        counts = {}
        for r in self.reactions.get(cid, []):
            counts[r["content"]] = counts.get(r["content"], 0) + 1
        for collection in (self.issue_comments, self.diff_comments):
            for c in collection:
                if c["id"] == cid:
                    c["reactions"] = counts

    def add_issue_comment(self, login, body, assoc="OWNER"):
        cid = self.alloc_id()
        comment = {
            "id": cid,
            "user": {"login": login, "type": "Bot" if login == BOT_LOGIN else "User"},
            "author_association": assoc,
            "body": body,
            "created_at": f"2026-12-25T12:00:{cid % 60:02d}Z",
            "reactions": {},
        }
        self.issue_comments.append(comment)
        return comment

    def add_finding_comment(self, path, line, body, commit, subject_type=None):
        cid = self.alloc_id()
        tid = f"PRRT_{cid}"
        hunk = "@@ -1,3 +1,3 @@\n def total(items):\n+    return sum(items) / len(items)"
        comment = {
            "id": cid,
            "user": {"login": BOT_LOGIN, "type": "Bot"},
            "path": path,
            "line": line,
            "original_line": line,
            "diff_hunk": hunk,
            "body": body,
            "commit_id": commit,
        }
        if subject_type:
            comment["subject_type"] = subject_type
        self.diff_comments.append(comment)
        bot_short = BOT_LOGIN.removesuffix("[bot]")
        self.threads[tid] = {
            "id": tid,
            "isResolved": False,
            "resolvedBy": None,
            "path": path,
            "line": line,
            "finding": {
                "nodes": [
                    {
                        "databaseId": cid,
                        "originalCommit": {"oid": commit},
                        "author": {"login": bot_short, "__typename": "Bot"},
                        "body": body,
                        "diffHunk": hunk,
                        "reactions": {"nodes": []},
                    }
                ]
            },
            "replies": {
                "nodes": [
                    {
                        "author": {"login": bot_short, "__typename": "Bot"},
                        "authorAssociation": "NONE",
                        "body": body,
                    }
                ]
            },
        }
        return comment

    def add_diff_reply(self, parent_id, login, body, assoc="MEMBER", is_bot=False):
        cid = self.alloc_id()
        reply = {
            "id": cid,
            "in_reply_to_id": parent_id,
            "user": {"login": login, "type": "Bot" if is_bot else "User"},
            "author_association": assoc,
            "path": "cart.py",
            "body": body,
        }
        self.diff_comments.append(reply)
        for thread in self.threads.values():
            if thread["finding"]["nodes"][0]["databaseId"] == parent_id:
                thread["replies"]["nodes"].append({
                    "author": {
                        "login": login.removesuffix("[bot]") if is_bot else login,
                        "__typename": "Bot" if is_bot else "User",
                    },
                    "authorAssociation": assoc,
                    "body": body,
                })
        return reply

    def set_thread_resolved(self, thread_id, resolved, resolver="alice"):
        self.threads[thread_id]["isResolved"] = resolved
        self.threads[thread_id]["resolvedBy"] = {"login": resolver} if resolved else None

    def handle_lease(self, msg):
        action = msg["action"]
        scope = msg["scope"]
        delivery = msg["delivery"]
        owner = msg["owner"]
        self.lease_events.append((action, delivery))

        if delivery in self.done_deliveries:
            return {"state": "done"}
        if action == "claim":
            if delivery in self.force_failed:
                return {"state": "failed", "reason": self.force_failed[delivery]}
            current = self.leases.get(scope)
            if current and current["until"] > time.time():
                return {"state": "pending"}
            if self.failed_deliveries.get(delivery, {}).get("count", 0) >= 3:
                return {"state": "failed", "reason": self.failed_deliveries[delivery].get("reason")}
            gen = (current["generation"] if current else 0) + 1
            self.leases[scope] = {"owner": owner, "delivery": delivery, "generation": gen, "until": time.time() + 90}
            return {"state": "claimed", "generation": gen}

        current = self.leases.get(scope)
        if (
            not current
            or not current["until"]
            or current["owner"] != owner
            or current["delivery"] != delivery
            or current["generation"] != msg.get("generation")
        ):
            return {"state": "lost"}
        if action == "renew":
            current["until"] = time.time() + 90
            return {"state": "renewed"}
        if action == "finish":
            self.done_deliveries.add(delivery)
            self.failed_deliveries.pop(delivery, None)
            current["until"] = 0
            return {"state": "done"}
        why = msg.get("reason")
        prev = self.failed_deliveries.get(delivery, {}).get("count", 0)
        self.failed_deliveries[delivery] = {"count": 3 if why == "quota" else prev + 1, "reason": why}
        current["until"] = 0
        return {"state": "released"}

    def handle_graphql(self, query, variables):
        if "reviewThreads" in query:
            return {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "reviewThreads": {
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                                "nodes": list(self.threads.values()),
                            }
                        }
                    }
                }
            }
        if "resolveReviewThread" in query:
            tid = variables["thread"]
            self.set_thread_resolved(tid, True, resolver="garmrr")
            return {"data": {"resolveReviewThread": {"thread": {"isResolved": True}}}}
        if "blame" in query:
            key = (variables["sha"], variables["path"], 2)
            oid = self.blame_commits.get(key, variables["sha"])
            return {
                "data": {
                    "repository": {
                        "object": {
                            "blame": {
                                "ranges": [{"startingLine": 1, "endingLine": 10, "commit": {"oid": oid}}]
                            }
                        }
                    }
                }
            }
        return {"errors": [{"message": f"Unknown query: {query[:40]}"}]}


class InstantE2ERegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pem = make_rsa_pem()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="garmrr-e2e-")
        self.platform = LocalPlatform()
        self.env = {
            "APP_ID": "42",
            "APP_PRIVATE_KEY": self.pem,
            "BOT_LOGIN": BOT_LOGIN,
            "COORDINATOR_URL": self.platform.url,
            "GITHUB_API_URL": self.platform.url,
            "QUEUE_SECRET": QUEUE_SECRET,
            "INSTALLATION_ID": "1",
            "PUBLISH": "true",
            "REPO_TOOLS": "false",
            "REVIEW_MODEL": "openai:gpt-5.4-mini",
            "OPENAI_API_KEY": "e2e-fixture-key",
            "STATE_DB": f"{self.tmp.name}/state.sqlite3",
            "REVIEW_WORKERS": "2",
        }
        self.env_patch = patch.dict(os.environ, self.env, clear=True)
        self.env_patch.start()
        self.reap_patch = patch("garmrr.sandbox.fly.reap", new_callable=AsyncMock)
        self.reap_patch.start()
        self.client_cm = TestClient(create_app())
        self.client = self.client_cm.__enter__()

    def tearDown(self):
        self.client_cm.__exit__(None, None, None)
        self.reap_patch.stop()
        self.env_patch.stop()
        self.platform.close()
        self.tmp.cleanup()

    def post_job(self, event, payload, delivery, timestamp=None):
        msg = {
            "delivery": delivery,
            "timestamp": int(time.time()) if timestamp is None else timestamp,
            "event": event,
            "payload": payload,
        }
        raw = json.dumps(msg).encode()
        return self.client.post("/jobs", content=raw, headers={"X-Garmrr-Signature": sign_job(raw)})

    def deliver_until_done(self, event, payload, delivery, timeout=10.0):
        deadline = time.monotonic() + timeout
        first = self.post_job(event, payload, delivery)
        self.assertIn(first.status_code, (200, 202), first.text)
        res = first
        while res.status_code == 202:
            self.assertEqual(res.headers.get("X-Garmrr-Pending"), delivery)
            if time.monotonic() >= deadline:
                self.fail(f"Delivery {delivery} did not finish within {timeout}s")
            time.sleep(0.015)
            res = self.post_job(event, payload, delivery)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers.get("X-Garmrr-Done"), delivery)
        return first, res

    def pr_payload(self, action="opened", sha=None):
        return {
            "action": action,
            "installation": {"id": 1},
            "repository": {"full_name": self.platform.repo},
            "pull_request": {"number": self.platform.number, "head": {"sha": sha or self.platform.pr["head"]["sha"]}},
        }

    def test_e2e_pr_review_lifecycle_and_idempotency(self):
        calls = []

        async def reviewer(model, system, data, tools, limits):
            calls.append(data)
            by_name = {t.name: t for t in tools}
            res = await by_name["report"].execute(sink=None, args={
                "path": "cart.py",
                "line": 2,
                "severity": "high",
                "happens": "ordinary",
                "title": "Empty cart raises ZeroDivisionError",
                "explanation": "total([]) divides by len(items) which is 0.",
                "fix": "Return 0 when items is empty.",
                "evidence": [{"path": "cart.py", "revision": "head", "line": 2, "code": "return sum(items) / len(items)"}],
            })
            self.assertEqual(res, "accepted")
            res = await by_name["finish"].execute(sink=None, args={
                "review": "Changes total() to compute an average.", "checked": ["Empty cart in `cart.py`: crashes"], "labels": ["bug"]})
            self.assertEqual(res, "accepted")
            return {"output_text": "done", "tool_calls": [], "usage": {"total_tokens": 120}}

        with played(reviewer):
            first, done = self.deliver_until_done("pull_request", self.pr_payload("opened"), "deliv-open-1")
            self.assertEqual(first.status_code, 202)
            self.assertEqual(done.status_code, 200)
            replay = self.post_job("pull_request", self.pr_payload("opened"), "deliv-open-1")
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.headers.get("X-Garmrr-Done"), "deliv-open-1")

        self.assertEqual(len(calls), 1)
        self.assertEqual(self.platform.token_mints, 1)
        self.assertEqual([a for a, d in self.platform.lease_events if d == "deliv-open-1"][:1], ["claim"])
        self.assertIn(("finish", "deliv-open-1"), self.platform.lease_events)
        self.assertEqual(len(self.platform.diff_comments), 1)
        self.assertIn("Empty cart raises ZeroDivisionError", self.platform.diff_comments[0]["body"])
        self.assertEqual([r["state"] for r in self.platform.reviews], ["CHANGES_REQUESTED"])
        self.assertEqual(self.platform.added_labels, ["bug"])
        self.assertEqual(len(self.platform.issue_comments), 1)
        overview = self.platform.issue_comments[0]["body"]
        self.assertIn(f"<!-- garmrr:{self.platform.pr['head']['sha']}:0 -->", overview)
        self.assertIn("Empty cart raises ZeroDivisionError", overview)
        self.assertIn("1 open bug to fix before merging", overview)

    def test_e2e_incremental_push_settles_finding_and_approves(self):
        sha1 = self.platform.pr["head"]["sha"]
        sha2 = "c" * 40

        async def first_review(model, system, data, tools, limits):
            by_name = {t.name: t for t in tools}
            await by_name["report"].execute(sink=None, args={
                "path": "cart.py",
                "line": 2,
                "severity": "high",
                "happens": "ordinary",
                "title": "ZeroDivisionError on empty cart",
                "explanation": "Divides by len(items) == 0.",
                "fix": "Guard empty items.",
                "evidence": [{"path": "cart.py", "revision": "head", "line": 2, "code": "return sum(items) / len(items)"}],
            })
            await by_name["finish"].execute(sink=None, args={"review": "Computes average.", "checked": ["Empty cart in `cart.py`: crashes"]})
            return {"output_text": "done", "tool_calls": [], "usage": {}}

        with played(first_review):
            self.deliver_until_done("pull_request", self.pr_payload("opened", sha1), "deliv-push-1")

        fix_patch = "@@ -1,2 +1,2 @@\n def total(items):\n-    return sum(items) / len(items)\n+    return sum(items) / len(items) if items else 0"
        self.platform.pr["head"]["sha"] = sha2
        self.platform.files_by_sha[sha2] = [{"filename": "cart.py", "status": "modified", "changes": 2, "patch": fix_patch}]
        self.platform.compare_files[(sha1, sha2)] = [{"filename": "cart.py", "status": "modified", "changes": 2, "patch": fix_patch}]
        self.platform.blame_commits[(sha2, "cart.py", 2)] = sha2

        async def second_review(model, system, data, tools, limits):
            by_name = {t.name: t for t in tools}
            self.assertEqual(len(data.get("open_findings", [])), 1)
            fid = data["open_findings"][0]["id"]
            res = await by_name["finish"].execute(sink=None, args={"review": "Guards empty carts.", "checked": ["Empty cart in `cart.py`: returns 0"], "close": [{
                "id": fid,
                "outcome": "fixed",
                "reason": "total() now guards empty items and returns 0.",
                "evidence": [{"path": "cart.py", "revision": "head", "line": 2, "code": "return sum(items) / len(items) if items else 0"}],
            }]})
            self.assertEqual(res, "accepted")
            return {"output_text": "done", "tool_calls": [], "usage": {}}

        with played(second_review):
            self.deliver_until_done("pull_request", self.pr_payload("synchronize", sha2), "deliv-push-2")

        (thread,) = self.platform.threads.values()
        self.assertTrue(thread["isResolved"])
        self.assertTrue(any(presentation.FIXED in c["body"] for c in self.platform.diff_comments))
        overview = self.platform.issue_comments[0]["body"]
        self.assertIn("Closed since the last review", overview)
        self.assertIn(sha2, overview)
        self.assertIn("**Checked**\n\n- Empty cart in `cart.py`: returns 0\n", overview)

    def test_e2e_multi_turn_thread_reply_preserves_reviewer_role(self):
        root_finding = self.platform.add_finding_comment(
            path="cart.py", line=2, body="ZeroDivisionError on empty cart", commit=self.platform.pr["head"]["sha"]
        )
        self.platform.add_diff_reply(root_finding["id"], "alice", "Can items ever be empty?", assoc="OWNER")

        seen_threads = []

        async def fake_answer(model, payload):
            seen_threads.append(payload["thread"])
            return f"Answer #{len(seen_threads)}: yes, callers pass empty lists."

        chat_payload = {
            "action": "created",
            "installation": {"id": 1},
            "repository": {"full_name": self.platform.repo},
            "pull_request": {"number": self.platform.number},
            "comment": {
                "user": {"type": "User"},
                "author_association": "OWNER",
                "in_reply_to_id": root_finding["id"],
                "body": "Can items ever be empty?",
            },
        }
        with patch("garmrr.server.services.threads.agent.answer", side_effect=fake_answer):
            self.deliver_until_done("pull_request_review_comment", chat_payload, "deliv-chat-1")
            self.platform.add_diff_reply(root_finding["id"], "alice", "Where is that caller?", assoc="OWNER")
            chat_payload["comment"]["body"] = "Where is that caller?"
            self.deliver_until_done("pull_request_review_comment", chat_payload, "deliv-chat-2")

        self.assertEqual(len(seen_threads), 2)
        self.assertEqual([m["role"] for m in seen_threads[0]], ["reviewer", "user"])
        self.assertEqual([m["role"] for m in seen_threads[1]], ["reviewer", "user", "reviewer", "user"])

    def test_e2e_feedback_learning_ignores_bot_replies_and_orphan_withdrawals(self):
        sha = self.platform.pr["head"]["sha"]
        f1 = self.platform.add_finding_comment("cart.py", 2, "Leaks handle", sha)
        self.platform.add_diff_reply(f1["id"], "alice", "False positive, closed by caller", assoc="OWNER")
        f2 = self.platform.add_finding_comment("cart.py", 2, "Real bug", sha)
        bot_reply = self.platform.add_diff_reply(f2["id"], BOT_LOGIN, "Explaining the real bug.", assoc="NONE", is_bot=True)
        self.platform.reactions[bot_reply["id"]] = [{"id": 900, "content": "-1", "user": {"login": "alice"}}]
        orphan = self.platform.add_diff_reply(99999, BOT_LOGIN, f"{presentation.WITHDRAWN}\nNot a bug.", assoc="NONE", is_bot=True)

        seen = []

        async def reviewer(model, system, data, tools, limits):
            seen.append(data)
            return {"output_text": "ok", "tool_calls": [], "usage": {}}

        with played(reviewer):
            self.deliver_until_done("pull_request", self.pr_payload("opened"), "deliv-fb-1")

        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["rejected_feedback"], ["Leaks handle"])
        self.assertNotIn(bot_reply["id"], self.platform.reaction_reads)
        self.assertNotIn(orphan["id"], self.platform.reaction_reads)

    def test_e2e_thread_resolved_and_unresolved_recounts_overview_and_verdict(self):
        sha = self.platform.pr["head"]["sha"]
        finding = self.platform.add_finding_comment(
            "cart.py",
            2,
            f"ZeroDivisionError\n\n{presentation.chips({'severity': 'high'})}\n\nDivides by zero.",
            sha,
        )
        tid = f"PRRT_{finding['id']}"
        self.platform.reviews.append({
            "id": self.platform.alloc_id(),
            "user": {"login": BOT_LOGIN},
            "commit_id": sha,
            "state": "CHANGES_REQUESTED",
            "body": presentation.BLOCKED,
        })
        overview = presentation.overview(
            f"<!-- garmrr:{sha}:0 -->{verdict.COMPLETE}",
            "block",
            [{"severity": "high", "body": "ZeroDivisionError", "path": "cart.py", "line": 2}],
            "Average calculation.",
            [f"Covers `{sha[:7]}`: 1 file"],
            reviewed=1,
        )
        self.platform.add_issue_comment(BOT_LOGIN, overview, assoc="NONE")

        self.platform.set_thread_resolved(tid, True, resolver="alice")
        recount_payload = {
            "action": "resolved",
            "installation": {"id": 1},
            "repository": {"full_name": self.platform.repo},
            "pull_request": {"number": self.platform.number},
        }
        with patch("garmrr.agent.agent.run", side_effect=AssertionError("recount must not call the model")):
            self.deliver_until_done("pull_request_review_thread", recount_payload, "deliv-recount-1")

        self.assertIn("All clear, safe to merge", self.platform.issue_comments[0]["body"])
        self.assertEqual(self.platform.reviews[-1]["state"], "APPROVED")

        self.platform.set_thread_resolved(tid, False)
        recount_payload["action"] = "unresolved"
        with patch("garmrr.agent.agent.run", side_effect=AssertionError("recount must not call the model")):
            self.deliver_until_done("pull_request_review_thread", recount_payload, "deliv-recount-2")

        self.assertIn("1 open bug to fix before merging", self.platform.issue_comments[0]["body"])
        self.assertIn("ZeroDivisionError", self.platform.issue_comments[0]["body"])
        self.assertEqual(self.platform.reviews[-1]["state"], "CHANGES_REQUESTED")

    def test_e2e_commands_help_pause_and_focused_mention_review(self):
        help_comment = self.platform.add_issue_comment("alice", "/garmrr help", assoc="OWNER")
        cmd_payload = lambda body: {
            "action": "created",
            "installation": {"id": 1},
            "repository": {"full_name": self.platform.repo},
            "issue": {"number": self.platform.number, "pull_request": {}},
            "comment": {"user": {"type": "User"}, "author_association": "OWNER", "body": body},
        }
        self.platform.add_issue_comment("alice", "/garmrr pause", assoc="OWNER")
        with patch("garmrr.agent.agent.run", side_effect=AssertionError("paused PR should not invoke agent")):
            self.deliver_until_done("issue_comment", cmd_payload("/garmrr help"), "deliv-cmd-1")

        self.assertTrue(any(f"<!-- garmrr-help:{help_comment['id']} -->" in c["body"] for c in self.platform.issue_comments))
        with patch("garmrr.agent.agent.run", side_effect=AssertionError("paused PR should not auto-review")):
            self.deliver_until_done("pull_request", self.pr_payload("synchronize"), "deliv-cmd-2")

        mention = self.platform.add_issue_comment("alice", "@garmrr full check auth", assoc="OWNER")
        seen_focus = []

        async def reviewer(model, system, data, tools, limits):
            seen_focus.append(data.get("focus"))
            return {"output_text": "ok", "tool_calls": [], "usage": {}}

        with played(reviewer):
            self.deliver_until_done("issue_comment", cmd_payload("@garmrr full check auth"), "deliv-cmd-3")

        self.assertEqual(seen_focus, ["check auth"])
        mention_reactions = [r["content"] for r in self.platform.reactions.get(mention["id"], [])]
        self.assertEqual(mention_reactions, ["hooray"])

    def test_e2e_exhausted_attempts_reports_failure_once(self):
        self.platform.force_failed["deliv-quota-1"] = "quota"
        res = self.post_job("pull_request", self.pr_payload("opened"), "deliv-quota-1")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("X-Garmrr-Done"), "deliv-quota-1")
        self.assertEqual(len(self.platform.issue_comments), 1)
        self.assertIn("<!-- garmrr-failed:deliv-quota-1 -->", self.platform.issue_comments[0]["body"])
        self.assertIn("out of quota", self.platform.issue_comments[0]["body"])

        res2 = self.post_job("pull_request", self.pr_payload("opened"), "deliv-quota-1")
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(len(self.platform.issue_comments), 1)

    def test_e2e_jobs_endpoint_security_and_timestamp_regressions(self):
        base_payload = self.pr_payload("opened")
        for raw_ts in ("NaN", "Infinity", "-Infinity", "true", "false"):
            raw = (
                f'{{"delivery":"bad-ts","timestamp":{raw_ts},"event":"pull_request",'
                f'"payload":{json.dumps(base_payload)}}}'
            ).encode()
            res = self.client.post("/jobs", content=raw, headers={"X-Garmrr-Signature": sign_job(raw)})
            self.assertEqual(res.status_code, 400, f"Expected 400 for timestamp={raw_ts}, got {res.status_code}")

        stale = self.post_job("pull_request", base_payload, "stale-1", timestamp=int(time.time()) - 400)
        self.assertEqual(stale.status_code, 401)

        raw = json.dumps({"delivery": "x", "timestamp": int(time.time()), "event": "pull_request", "payload": base_payload}).encode()
        bad_sig = self.client.post("/jobs", content=raw, headers={"X-Garmrr-Signature": "sha256=" + "0" * 64})
        self.assertEqual(bad_sig.status_code, 401)

        big = b"{" + b" " * 8200 + b"}"
        too_big = self.client.post("/jobs", content=big, headers={"X-Garmrr-Signature": sign_job(big)})
        self.assertEqual(too_big.status_code, 413)

        bad_deliv = self.post_job("pull_request", base_payload, "bad/delivery!")
        self.assertEqual(bad_deliv.status_code, 400)


if __name__ == "__main__":
    unittest.main()
