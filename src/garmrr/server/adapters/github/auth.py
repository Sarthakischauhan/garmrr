"""GitHub App authentication and paginated REST reads. The only module that reads the app key."""

import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import jwt

GitHubError = httpx.HTTPError


def app_token():
    now = int(time.time())
    key = os.getenv("APP_PRIVATE_KEY") or Path(os.getenv("APP_PRIVATE_KEY_PATH", "/run/app.pem")).read_text()
    return jwt.encode(
        dict(iat=now - 60, exp=now + 540, iss=os.environ["APP_ID"]),
        key,
        algorithm="RS256",
    )


def connect(transport=None, **options):
    return httpx.Client(
        base_url=os.getenv("GITHUB_API_URL", "https://api.github.com"), timeout=30, transport=transport, **options)


def client(token, transport=None):
    return connect(transport, headers={"Authorization": "Bearer " + token})


def allowed(installation):
    ids = {i.strip() for i in os.getenv("INSTALLATION_ID", "").split(",")} - {""}
    return not ids or "*" in ids or str(installation) in ids


def installation_of(repo):
    with client(app_token()) as app:
        response = app.get(f"/repos/{repo}/installation")
        return None if response.status_code == 404 else response.raise_for_status().json()["id"]


def last_commits(repo, count):
    with connect() as api:
        found = api.get(f"/repos/{repo}/commits", params={"per_page": count}).raise_for_status().json()
    return [commit["sha"] for commit in found]


def pages(api, path):
    page = 1
    while True:
        response = api.get(path, params=dict(per_page=100, page=page)).raise_for_status()
        yield from response.json()
        if "next" not in response.links:
            break
        page += 1


def mint(installation, transport=None, **scope):
    with client(app_token(), transport) as app:
        response = app.post(f"/app/installations/{installation}/access_tokens", json=scope or None)
        return response.raise_for_status().json()["token"]


class InstallationAuth(httpx.Auth):
    LIFETIME = 50 * 60

    def __init__(self, installation, transport=None):
        self.installation, self.transport = installation, transport
        self.token, self.until, self.lock = None, 0, threading.Lock()

    def auth_flow(self, request):
        with self.lock:
            if time.monotonic() >= self.until:
                self.token = mint(self.installation, self.transport)
                self.until = time.monotonic() + self.LIFETIME
            request.headers["Authorization"] = "Bearer " + self.token
        yield request


def installation_client(installation, transport=None):
    return connect(transport, auth=InstallationAuth(installation, transport))


@contextmanager
def clone_token(installation, repository, transport=None):
    token = mint(installation, transport, repositories=[repository.split("/")[1]], permissions={"contents": "read"})
    try:
        yield token
    finally:
        with client(token, transport) as api:
            api.delete("/installation/token").raise_for_status()
