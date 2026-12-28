"""Checks to run before trusting an installation: local settings, then a real Fly sandbox."""

import os
import time
from importlib.util import find_spec
from pathlib import Path

from garmrr.agent.settings import policy, provider_key_name
from garmrr.sandbox.fly import Sandbox
from garmrr.server.adapters.github.auth import app_token, last_commits
from garmrr.server.settings import Settings


def doctor():
    cfg = Settings.load()
    required = ["APP_ID", "BOT_LOGIN", "WEBHOOK_SECRET", "QUEUE_SECRET", "INSTALLATION_ID"]
    required.append(provider_key_name(cfg.model.partition(":")[0].upper(), os.environ))
    if cfg.backend == "sprites":
        required.append("SPRITES_TOKEN")
    missing = [name for name in required if not os.getenv(name)]
    if not os.getenv("APP_PRIVATE_KEY") and not Path(os.getenv("APP_PRIVATE_KEY_PATH", "app.pem")).is_file():
        missing.append("app.pem")
    for module, enabled in (
        ("core_harness", True),
        ("jwt", True),
        ("sprites", cfg.backend == "sprites"),
        ("opentelemetry", os.getenv("LANGFUSE_PUBLIC_KEY")),
    ):
        if enabled and not find_spec(module):
            missing.append(module)
    if missing:
        raise SystemExit("Missing: " + ", ".join(missing))
    try:
        app_token()
    except Exception:
        raise SystemExit("Invalid GitHub App signing configuration") from None
    print("Local configuration OK. Credentials have not been sent to providers.")


async def sandbox_check(repository):
    head, base = last_commits(repository, 2)
    started = time.monotonic()

    def step(name, passed=True):
        nonlocal started
        print(f"{'ok  ' if passed else 'FAIL'} {name} ({time.monotonic() - started:.1f}s)", flush=True)
        started = time.monotonic()
        if not passed:
            raise SystemExit("Do not enable hosted reviews until this passes.")

    async with Sandbox(policy().sandbox, repository, base, head, paths=["README.md"]) as sandbox:
        await sandbox.open()
        step("create Sprite, clone two commits")

        step("read a file", (await sandbox.bash("head -c 2000 README.md")).endswith("exit=0\n"))
        out = await sandbox.bash("timeout 8 git ls-remote https://github.com/" + repository)
        step("git cannot reach GitHub after the clone", "exit=0" not in out)
        for host in policy().sandbox.hosts:
            if not host.startswith("*."):
                codes = await sandbox.bash("for method in GET POST; do curl -s -o /dev/null -m 15 -w '%{http_code} ' "
                                           f"-X $method https://{host}/; done")
                read, write = codes.split()[:2]
                step(f"download from {host} but send nothing", read not in ("000", "403") and write == "403")
        out = await sandbox.bash("python3 -c 'import socket; socket.create_connection((\"api.sprites.dev\", 443), 8)'")
        reachable = "exit=0" in out
        step("Fly connector gateway is " + ("REACHABLE, so never grant a connector to garmrr Sprites" if reachable
                                            else "blocked too"))
        out = await sandbox.bash("true " + "x" * 20000 + "\necho long script ran")
        step("run a script longer than Fly's argument limit", "long script ran" in out)
    step("delete Sprite")
