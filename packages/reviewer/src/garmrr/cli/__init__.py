"""The garmrr command. A subcommand imports the server only if it needs it."""

import argparse
import asyncio
import json
import os
import secrets
import signal
import sys
from pathlib import Path

from dotenv import load_dotenv

from garmrr.agent import tracing
from garmrr.cli import local

ENV = """BOT_LOGIN=garmrr[bot]
APP_ID=
INSTALLATION_ID=
WEBHOOK_SECRET={}
QUEUE_SECRET={}
SPRITES_TOKEN=
OPENAI_API_KEY=
AI_GATEWAY_API_KEY=
PUBLISH=false
"""


def init(args):
    """create a private .env without overwriting one"""
    with open(".env", "x", opener=lambda p, f: os.open(p, f, 0o600)) as f:
        f.write(ENV.format(secrets.token_hex(32), secrets.token_hex(32)))
    print("Created .env. Configure the same webhook secret in GitHub.")


def doctor(args):
    """check local settings and the app key without calling anyone"""
    from garmrr.cli import checks

    checks.doctor()


def trace_check(args):
    """send a test trace to Langfuse"""
    if not tracing.check():
        raise SystemExit("Langfuse did not accept the test trace. Check the LANGFUSE_ settings")
    print("Langfuse accepted a test trace named garmrr.check")


def sandbox_check(args):
    """try clone, network block and checkpoint restore on a real Fly Sprite"""
    from garmrr.cli import checks

    if not os.getenv("SPRITES_TOKEN"):
        raise SystemExit("Set SPRITES_TOKEN in .env")
    asyncio.run(checks.sandbox_check(args.repo))


def send(args):
    """send the event GitHub would send for a pull request to a local edge"""
    from garmrr.cli import pull_request

    if not os.getenv("WEBHOOK_SECRET"):
        raise SystemExit("Set WEBHOOK_SECRET in .env")
    print("Queued", pull_request.send(args.link, args.url), "- follow it with: docker compose logs -f garmrr")


def review(args):
    """review a pull request, or a local diff, in this process"""
    if args.local:
        print(json.dumps(asyncio.run(local.review(args.base)), indent=2))
        return
    from garmrr.cli import pull_request

    report = asyncio.run(pull_request.review(args.link, args.publish, args.sandbox, args.model))
    if report is None:
        raise SystemExit("Nothing to review. It is a draft, paused, from outside the team or already reviewed")
    print("Review", report["status"], "with", len(report.get("comments", ())), "findings")


def replay(args):
    """print a stored report, including refused findings"""
    from garmrr.server.repositories.database import connect
    from garmrr.server.repositories.reviews import Reviews

    with connect() as db:
        report = Reviews(db).report(args.review_id)
    if not report:
        raise SystemExit("Unknown review ID")
    print(json.dumps(json.loads(report), indent=2))


def evaluate(args):
    """replay labeled cases from a checkout"""
    package = Path("packages/reviewer")
    if not (package / "evals/replay.py").is_file():
        raise SystemExit("Run eval from the root of a garmrr checkout")
    os.environ["PYTHONPATH"] = str(package.resolve())
    os.execv(sys.executable, [sys.executable, "-m", "evals.replay", *args.rest])


def serve(args):
    """start garmrr, configured by environment variables alone"""
    import uvicorn

    uvicorn.run("garmrr.server.app:create_app", factory=True, host=os.getenv("HOST", "127.0.0.1"),
                port=int(os.getenv("PORT", "8080")), access_log=False)


def parse(argv=None):
    parser = argparse.ArgumentParser(prog="garmrr")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, run, **options):
        command = commands.add_parser(name, help=run.__doc__, **options)
        command.set_defaults(run=run)
        return command

    for name, run in (("init", init), ("doctor", doctor), ("trace-check", trace_check), ("serve", serve)):
        add(name, run)
    add("sandbox-check", sandbox_check).add_argument("--repo", default="Sarthakischauhan/garmrr")
    add("replay", replay).add_argument("review_id")
    sending = add("send", send)
    sending.add_argument("link")
    sending.add_argument("--url", default="http://127.0.0.1:8787/webhook")
    reviewing = add("review", review)
    target = reviewing.add_mutually_exclusive_group(required=True)
    target.add_argument("link", nargs="?", help="such as https://github.com/owner/name/pull/7")
    target.add_argument("--local", action="store_true", help="review tracked changes in this checkout")
    reviewing.add_argument("--base", default="HEAD", help="with --local, the commit to compare against")
    reviewing.add_argument("--publish", action="store_true", help="with a link, post the review to GitHub")
    reviewing.add_argument("--sandbox", choices=("snapshot", "docker", "sprites"), help="with a link, where tests run")
    reviewing.add_argument("--model", help="with a link, such as openai:gpt-5.4-mini")
    add("eval", evaluate, add_help=False)
    args, args.rest = parser.parse_known_args(argv)
    if args.rest and args.command != "eval":
        parser.error("unexpected arguments: " + " ".join(args.rest))
    return args


def main():
    args = parse()
    if args.command not in ("init", "serve"):
        load_dotenv(".env", interpolate=False)
    if Path("app.pem").is_file():
        os.environ.setdefault("APP_PRIVATE_KEY_PATH", "app.pem")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))
    try:
        args.run(args)
    finally:
        tracing.shutdown()
