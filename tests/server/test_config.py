import json
import unittest

import httpx

from garmrr.agent.models.diff import changes
from garmrr.agent.session import file_rules, select
from garmrr.server.adapters.github.content import guidance, load_config
from garmrr.server.models.commands import commands, focus, is_command
from tests.fixtures import encode


def load(config):
    content = json.dumps(config).encode()
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=encode(content)))
    with httpx.Client(base_url="https://example.org", transport=transport) as api:
        return load_config(api, "/repo", "base")


class ConfigTests(unittest.TestCase):
    def test_new_keys(self):
        good = {
            "path_rules": [{"path": "api/*", "rules": ["Check auth."]}],
            "guidance": [],
            "min_severity": "high",
        }
        self.assertEqual(load(good), good)
        for bad in [
            {"path_rules": {"path": "x", "rules": []}},
            {"path_rules": [{"path": "x"}]},
            {"path_rules": [{"path": "x", "rules": [1]}]},
            {"path_rules": [{"path": "x", "rules": [], "extra": 1}]},
            {"path_rules": [{"path": "x", "rules": []}] * 31},
            {"guidance": "AGENTS.md"},
            {"guidance": [1]},
            {"guidance": ["x"] * 11},
            {"min_severity": "low"},
            {"min_severity": ["high"]},
            {"other": 1},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                load(bad)

    def test_path_rules(self):
        config = {
            "rules": ["Base."],
            "path_rules": [
                {"path": "api/*", "rules": ["Auth."]},
                {"path": "*.sql", "rules": ["Index.", "Lock."]},
            ],
        }
        batch = lambda *names: [dict(filename=n) for n in names]
        self.assertEqual(file_rules(config, batch("api/v/x")), ["Base.", "Auth."])
        self.assertEqual(file_rules(config, batch("docs/a.md")), ["Base."])
        self.assertEqual(
            file_rules(config, batch("m/1.sql", "api/a")),
            ["Base.", "Auth.", "Index.", "Lock."],
        )
        self.assertEqual(file_rules({}, batch("a")), [])

    def test_guidance(self):
        requested = []

        def handle(req):
            requested.append(req.url.path)
            if req.url.path.endswith("AGENTS.md"):
                return httpx.Response(200, json=encode(b"a" * 6000))
            if req.url.path.endswith("docs/RULES.md"):
                return httpx.Response(200, json=encode(b"b" * 6000))
            return httpx.Response(404)

        with httpx.Client(
            base_url="https://example.org", transport=httpx.MockTransport(handle)
        ) as api:
            found = guidance(
                api,
                "/repo",
                "base",
                ["../secret", "/etc/x", "AGENTS.md", "CLAUDE.md", "docs/RULES.md", "Z"],
            )
        self.assertEqual(list(found), ["AGENTS.md", "docs/RULES.md"])
        self.assertEqual(sum(map(len, found.values())), 8000)
        self.assertEqual(
            requested,
            [
                "/repo/contents/AGENTS.md",
                "/repo/contents/CLAUDE.md",
                "/repo/contents/docs/RULES.md",
            ],
        )

    def test_commands(self):
        said = lambda *bodies, who="OWNER": [
            dict(id=i, body=b, author_association=who) for i, b in enumerate(bodies, 1)
        ]
        self.assertEqual(commands(said("/garmrr review ")), (1, False, False, []))
        self.assertEqual(commands(said("/garmrr full", "x")), (1, True, False, []))
        self.assertEqual(
            commands(said("/garmrr pause", "/garmrr full", "/garmrr resume")),
            (2, True, False, []),
        )
        self.assertEqual(
            commands(said("/garmrr", "/garmrr pause", "/garmrr help")),
            (1, False, True, [3]),
        )
        self.assertEqual(
            commands(said("/garmrr", "/garmrr pause", who="CONTRIBUTOR")),
            (0, False, False, []),
        )
        self.assertEqual(commands(said("/garmrrx", "see /garmrr"))[0], 0)
        self.assertEqual(commands(said("/garmrr update the verdict"))[:2], (1, False))
        self.assertEqual(commands(said("/garmrr full review the PR"))[:2], (1, True))
        self.assertTrue(commands(said("/garmrr pause, please"))[2])
        first, second = said("/garmrr full", "/garmrr")
        first["created_at"], second["created_at"] = "2026-12-24T12:00:01Z", "2026-12-24T12:00:00Z"
        self.assertEqual(commands([first, second])[:2], (1, True))
        self.assertEqual(commands(said("/garmr full"))[:2], (1, True))

    def test_a_mention_is_a_command_except_when_it_talks_about_a_finding(self):
        for body, conversation, thread in (
            ("@garmrr", True, True),
            ("@garmrr full", True, True),
            ("@garmrr, sniff!", True, True),
            ("@Garmrr[bot] pause", True, True),
            ("@garmrr why is this a bug?", True, False),
            ("/garmrr why is this a bug?", True, True),
            ("@garmr full", False, False),
            ("@garmrrx", False, False),
            ("thanks @garmrr", False, False),
            ("", False, False),
            (None, False, False),
        ):
            with self.subTest(body):
                self.assertEqual(is_command(dict(body=body)), conversation)
                self.assertEqual(is_command(dict(body=body, in_reply_to_id=3)), thread)
        self.assertEqual(focus("@garmrr, full: check the cache"), "check the cache")

    def test_focus(self):
        for body, expected in (
            ("/garmrr", ""),
            ("/garmrr full", ""),
            ("/garmrr Fetch!", ""),
            ("/garmrr can you check again, focus on code quality", "can you check again, focus on code quality"),
            ("/garmr sniff: the cache\n\nand retries", "the cache and retries"),
            ("/garmrr " + "x" * 600, "x" * 500),
        ):
            self.assertEqual(focus(body), expected)

    def test_exclusions_and_files_without_a_patch(self):
        chosen, skipped, excluded = select(
            [
                dict(filename="gen/file", patch="x"),
                dict(filename="logo"),
                *[dict(filename=str(n), patch="x" * 30000) for n in range(5)],
            ],
            {"exclude": ["gen/*"]},
        )
        self.assertEqual((len(chosen), skipped, excluded), (5, 1, 1))

    def test_config_is_read_from_the_base_commit(self):
        from garmrr.server.adapters.github.content import load_config

        def handle(req):
            self.assertEqual(req.url.params["ref"], "base")
            content = (
                b'{"automatic":false}'
                if req.url.path.endswith(".json")
                else b"def old(): pass"
            )
            return httpx.Response(
                200,
                json=encode(content),
            )

        with httpx.Client(
            base_url="https://example.org", transport=httpx.MockTransport(handle)
        ) as api:
            self.assertFalse(load_config(api, "/repo", "base")["automatic"])

    def test_anchor(self):
        _, anchors = changes(
            [
                dict(
                    filename="x",
                    patch="@@ -3,2 +3,2 @@\n-a\n b\n+c\n@@ -20 +20 @@\n-d\n+e",
                )
            ]
        )
        self.assertEqual(anchors, {
            ("x", 3, "LEFT"): 3, ("x", 4, "RIGHT"): 3, ("x", 20, "LEFT"): 20, ("x", 20, "RIGHT"): 20})
