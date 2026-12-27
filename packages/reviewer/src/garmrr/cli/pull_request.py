"""Try the server from this machine: review a pull request in this process, or send an event to a running edge."""

import json
import os
import re
import tempfile
import uuid

from garmrr.server.adapters.coordinator import send_event
from garmrr.server.adapters.github.auth import installation_client, installation_of
from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.models.job import Job
from garmrr.server.repositories.database import connect
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import pull_request

LINK = re.compile(r"(?:https://github\.com/)?([\w.-]+/[\w.-]+)(?:/pull/|#)([1-9]\d*)(?:[/?#].*)?")


def find(link):
    match = LINK.fullmatch(link)
    if not match:
        raise SystemExit("Use a link such as https://github.com/owner/name/pull/7")
    installation = installation_of(match[1])
    if installation is None:
        raise SystemExit(f"The GitHub App is not installed on {match[1]}")
    return installation, match[1], int(match[2])


def head(installation, repo, number):
    with installation_client(installation) as api:
        pr = PullRequest(api, repo, number).fetch()
    if pr["state"] != "open":
        raise SystemExit(f"{repo}#{number} is closed")
    return pr["head"]["sha"]


async def review(link, publish=False, sandbox=None, model=None):
    installation, repo, number = find(link)
    head(installation, repo, number)
    os.environ.update(INSTALLATION_ID=str(installation), PUBLISH=str(publish).lower(), REPO_TOOLS="true")
    if sandbox:
        os.environ["EXECUTION_BACKEND"] = sandbox
    if model:
        os.environ.update(REVIEW_MODEL=model, REVIEW_MODEL_REVIEW=model)
    if os.getenv("EXECUTION_BACKEND") == "sprites" and not os.getenv("SPRITES_TOKEN"):
        raise SystemExit("Set SPRITES_TOKEN to use Fly Sprites")
    with tempfile.TemporaryDirectory(prefix="garmrr-") as folder:
        os.environ.update(STATE_DB=folder + "/reviews.db", SNAPSHOT_ROOT=folder + "/snapshots")
        with connect() as db:
            await pull_request.handle(db, Job(installation, repo, number, "review"))
            runs = Reviews(db).finished_runs()
    return json.loads(runs[-1][-1]) if runs else None


def send(link, url):
    installation, repo, number = find(link)
    delivery = "local-" + uuid.uuid4().hex
    status = send_event(url, {
        "action": "opened", "installation": {"id": installation}, "repository": {"full_name": repo},
        "pull_request": {"number": number, "head": {"sha": head(installation, repo, number)}},
    }, delivery)
    if status is None:
        raise SystemExit(f"Nothing is listening on {url}. Run: docker compose up -d --build --wait edge garmrr")
    if status != 202:
        raise SystemExit(f"The edge answered {status}" + (". Check WEBHOOK_SECRET" if status == 401 else ""))
    return delivery
