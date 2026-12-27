"""Send a signed event through the running Compose setup and wait for garmrr to claim it.

The app key is a throwaway, so the review itself stops at GitHub. That is the expected end.
"""

import hashlib
import hmac
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

DELIVERY = "compose-check"


def send(secret):
    body = json.dumps({
        "action": "opened", "installation": {"id": int(os.environ["INSTALLATION_ID"])},
        "repository": {"full_name": "demo/shop"}, "pull_request": {"number": 7, "head": {"sha": "a" * 40}},
    }).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    request = urllib.request.Request("http://127.0.0.1:8787/webhook", body, {
        "X-GitHub-Event": "pull_request", "X-GitHub-Delivery": DELIVERY, "X-Hub-Signature-256": signature})
    try:
        return urllib.request.urlopen(request, timeout=10).status
    except urllib.error.HTTPError as error:
        return error.code


def logs():
    return subprocess.run(["docker", "compose", "logs", "garmrr"], capture_output=True, text=True, check=True).stdout


if __name__ == "__main__":
    assert send("wrong") == 401
    assert send(os.environ["WEBHOOK_SECRET"]) == 202
    until = time.monotonic() + 90
    while f"Review interrupted for {DELIVERY} by HTTPStatusError" not in logs():
        if time.monotonic() > until:
            raise SystemExit("garmrr never claimed the event")
        time.sleep(2)
    print("edge, queue, lease and garmrr are connected")
