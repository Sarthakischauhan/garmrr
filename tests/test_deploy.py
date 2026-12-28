import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import jwt
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from garmrr.agent.settings import read_policy
from garmrr.server.adapters.github import auth as app
from garmrr.server.app import create_app

ROOT = Path(__file__).parents[1]


class Deploy(unittest.TestCase):
    def test_key_from_environment(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        with patch.dict(os.environ, APP_ID="42", APP_PRIVATE_KEY=pem):
            token = app.app_token()
        claims = jwt.decode(token, key.public_key(), algorithms=["RS256"])
        self.assertEqual(claims["iss"], "42")

    def test_api_url(self):
        with patch.dict(os.environ, GITHUB_API_URL="http://github.local"):
            with app.client("t") as api:
                self.assertEqual(str(api.base_url), "http://github.local")

    def test_startup_refuses_incomplete_settings(self):
        hosted = dict(COORDINATOR_URL="https://w.invalid", QUEUE_SECRET="q" * 32, INSTALLATION_ID="1")
        for env, reason in (
            ({}, "COORDINATOR_URL"),
            (dict(hosted, EXECUTION_BACKEND="sprites"), "SPRITES_TOKEN"),
            (dict(hosted, COORDINATOR_URL="http://w.invalid"), "HTTPS"),
            (dict(hosted, COORDINATOR_URL="http://127.0.0.1:8787"), "HTTPS"),
            (dict(hosted, QUEUE_SECRET="short"), "QUEUE_SECRET"),
            (dict(hosted, INSTALLATION_ID=" "), "INSTALLATION_ID"),
            (dict(hosted, REPO_TOOLS="true"), "sprites or docker backend"),
            (dict(hosted, REVIEW_WORKERS="0"), "REVIEW_WORKERS"),
        ):
            with self.subTest(reason=reason), patch.dict(os.environ, env, clear=True), \
                    self.assertRaisesRegex(RuntimeError, reason), TestClient(create_app()):
                pass

    def test_a_local_server_may_use_plain_http_and_docker(self):
        env = dict(COORDINATOR_URL="http://edge:8787", QUEUE_SECRET="q" * 32, INSTALLATION_ID="1")
        for more in ({}, dict(REPO_TOOLS="true", EXECUTION_BACKEND="docker")):
            with self.subTest(more), patch.dict(os.environ, env | more, clear=True), TestClient(create_app()) as client:
                self.assertEqual(client.get("/readyz").json(), {"ok": True})

    def test_both_deployments_build_from_folders_that_exist(self):
        service, = yaml.safe_load((ROOT / "render.yaml").read_text())["services"]
        self.assertEqual((ROOT / service["dockerfilePath"]).resolve(), (ROOT / service.get("dockerContext", ".") / "Dockerfile").resolve())
        services = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]
        edge, garmrr = services["edge"]["build"], services["garmrr"]["build"]
        for path in (service["dockerfilePath"], f"{edge['context']}/{edge['dockerfile']}", garmrr + "/Dockerfile"):
            self.assertTrue((ROOT / path).is_file(), path)
        policy = next(v for v in services["garmrr"]["volumes"] if "runs.yaml" in v)
        self.assertTrue((ROOT / re.search(r":-(.+?)}", policy)[1]).is_file(), policy)

    def test_a_local_server_starts_its_sandboxes_from_the_image_it_builds(self):
        services = yaml.safe_load((ROOT / "local/compose.yaml").read_text())["services"]
        limits = read_policy(ROOT / "local/runs.yaml").sandbox
        self.assertEqual(limits.image, services["sandbox"]["image"])
        self.assertIn(f" AS {services['garmrr']['build']['target']}\n", (ROOT / "Dockerfile").read_text())

    def test_compose_gives_each_service_only_its_own_secrets(self):
        services = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]
        self.assertEqual(set(services), {"edge", "garmrr", "tunnel"})
        self.assertEqual(set(services["edge"]["environment"]), {
            "BACKEND_URL", "ALERT_URL", "WEBHOOK_SECRET", "QUEUE_SECRET", "BOT_LOGIN", "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "SESSION_SECRET"})
        for secret in ("ALERT_URL", "WEBHOOK_SECRET", "GITHUB_CLIENT_SECRET", "SESSION_SECRET"):
            self.assertNotIn(secret, services["garmrr"]["environment"])
        self.assertNotIn("environment", services["tunnel"])
        self.assertNotIn("ports", services["garmrr"])
