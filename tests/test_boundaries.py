"""Where code goes and how files are named, as AGENTS.md says it."""

import ast
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
ALONE = """
import asyncio, os, subprocess, sys
for name in ("garmrr.server", "garmrr.sandbox", "fastapi", "uvicorn", "jwt"):
    sys.modules[name] = None
from garmrr.cli import parse
from garmrr.agent import VERSION
from tests.fixtures import played

git = lambda *args: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *args], check=True, capture_output=True)
git("init"), open("a.py", "w").write("x = 1\\n"), git("add", "."), git("commit", "-m", "x"), open("a.py", "w").write("x = 0\\n")

async def play(model, system, data, tools, config):
    calls = {tool.name: tool for tool in tools}
    answer = await calls["report"].execute(sink=None, args=dict(path="a.py", line=1, side="head", severity="high", happens="ordinary", title="x is zero now",
                                explanation="Callers divide by it.", fix="Keep 1.",
                                evidence=[dict(path="a.py", revision="head", line=1, code="x = 0")]))
    assert answer == "accepted", answer
    await calls["finish"].execute(sink=None, args=dict(review="Sets x to zero."))
    return dict(output_text="done")

import contextlib, io, json
args, out = parse(["review", "--local"]), io.StringIO()
with played(play), contextlib.redirect_stdout(out):
    args.run(args)
report = json.loads(out.getvalue())["report"]
assert [c["path"] for c in report["comments"]] == ["a.py"], report
assert report["harness"]["agent"].startswith(VERSION + "+"), report
"""


AGENT = {"agent", "agent.models"}
LAYERS = {
    "sandbox": {"sandbox"},
    "agent.models": {"agent.models"},
    "agent": AGENT,
    "server.models": {"server.models", "agent.models"},
    "server.repositories": {"server.repositories"},
    "server.adapters": {"server.adapters", "server.models", "agent.models"},
    "server.settings": {"agent"},
    "server.services": {"sandbox", "server.services", "server.adapters", "server.repositories", "server.models", "server.settings", *AGENT},
    "server.api": {"server.api", "server.services", "server.adapters", "server.models", "server.settings"},
    "server.app": {"sandbox", "server.api", "server.services", "server.adapters", "server.settings", "agent"},
    "cli": {"cli", "sandbox", "server.services", "server.adapters", "server.repositories", "server.models", "server.settings", *AGENT},
}


def area(module):
    parts = module.split(".")[1:]
    if parts[:1] == ["agent"]:
        return "agent.models" if parts[1:2] == ["models"] else "agent"
    return ".".join(parts[:2]) if parts[:1] == ["server"] else ".".join(parts[:1])


def modules():
    found = {}
    for path in sorted((SRC / "garmrr").rglob("*.py")):
        parts = path.relative_to(SRC).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        imports = []
        for node in ast.walk(ast.parse(path.read_text(), str(path))):
            if isinstance(node, ast.Import):
                imports += [(a.name, None, node.lineno) for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    imports.append((f"relative import level {node.level}", None, node.lineno))
                    continue
                for a in node.names:
                    imports.append((node.module, a.name, node.lineno))
        found[name] = [
            (target, alias, line) for target, alias, line in imports
            if target.split(".")[0] == "garmrr" or target.startswith("relative")
        ]
    return found


def targets(target, alias):
    if alias:
        path = SRC.joinpath(*target.split("."), alias)
        if path.with_suffix(".py").is_file() or (path / "__init__.py").is_file():
            return f"{target}.{alias}"
    return target


class Boundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = modules()

    def violations(self, source_areas, forbidden):
        bad = []
        for name, imports in self.modules.items():
            if area(name) not in source_areas:
                continue
            for target, alias, line in imports:
                imported = area(targets(target, alias))
                if forbidden(imported, area(name)):
                    bad.append(f"{name}:{line} imports {targets(target, alias)}")
        return bad

    def test_scanner_sees_imports(self):
        imported = {targets(t, a) for t, a, _ in self.modules["garmrr.server.services.pull_request"]}
        self.assertLessEqual({"garmrr.server.services.review", "garmrr.server.services.conversation"}, imported)

    def test_the_package_is_an_agent_a_sandbox_a_server_and_a_command(self):
        held = {p.name for p in (SRC / "garmrr").iterdir() if p.name != "__pycache__"}
        self.assertEqual(held, {"__init__.py", "README.md", "agent", "sandbox", "server", "cli"})

    def test_the_root_stays_small_and_leads_to_the_code(self):
        tracked = subprocess.run(["git", "ls-files"], cwd=SRC.parent, capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual({p for p in (name.split("/")[0] for name in tracked) if not p.startswith(".")}, {
            "README.md", "AGENTS.md", "LICENSE", "Dockerfile", "compose.yaml", "render.yaml", "pyproject.toml", "uv.lock",
            "assets", "docs", "evals", "site", "src", "tests"})
        parts = {name.split("/")[1] for name in tracked if name.startswith("src/")} - {"README.md"}
        self.assertEqual(parts, {"garmrr", "worker", "web"})
        for part in parts:
            self.assertTrue((SRC / part / "README.md").is_file(), part)
            self.assertIn(f"`{part}/`", (SRC / "README.md").read_text())

    def test_every_module_has_a_layer(self):
        self.assertEqual({area(name) for name in self.modules} - {"", "server"}, set(LAYERS))

    def test_the_agent_reviews_without_the_server(self):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, "-c", ALONE], cwd=folder, capture_output=True, text=True, env={
                **os.environ, "PYTHONPATH": os.pathsep.join([str(SRC), str(SRC.parent)]), "REVIEW_MODEL": "fake:x"})
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])

    def test_files_are_named_after_what_they_hold(self):
        vague = re.compile(r"(helpers?|utils?|common|misc|[a-z]{2,}[eo]rs?)$")
        names = [p.stem for p in (SRC / "garmrr").rglob("*.py") if p.stem not in ("docker", "coordinator")]
        self.assertEqual([name for name in names if vague.search(name)], [])

    def test_a_tool_file_is_named_after_its_tool(self):
        for path in (SRC / "garmrr" / "agent" / "tools").glob("*.py"):
            if path.stem not in ("__init__", "files"):
                self.assertIn(f'name="{path.stem}"', path.read_text(), path)

    def test_an_addon_file_is_named_after_its_addon(self):
        for path in (SRC / "garmrr" / "agent" / "addons").glob("*.py"):
            if path.stem != "__init__":
                self.assertRegex(path.read_text(), rf"class {path.stem.title()}\((Persistence|Subagent)?Addon\)", path)

    def test_imports_are_absolute(self):
        relative = [f"{n}:{line}" for n, imports in self.modules.items()
                    for target, _, line in imports if target.startswith("relative")]
        self.assertEqual(relative, [])

    def test_layers(self):
        for layer, allowed in LAYERS.items():
            self.assertEqual(self.violations({layer}, lambda dep, _: dep not in allowed), [])

    def test_the_agent_holds_what_a_review_needs(self):
        held = {p.name for p in (SRC / "garmrr" / "agent").iterdir() if p.name not in ("__pycache__", "README.md", "__init__.py")}
        self.assertEqual(held, {"agent.py", "memory.py", "prompts", "profiles", "skills", "tools", "addons",
                                "session.py", "codebase.py", "snapshot.py", "models", "settings.py", "runs.yaml", "tracing.py", "version.py"})

    def test_every_layer_has_a_readme_that_names_its_files(self):
        for layer in {"server", *LAYERS} - {"server.app", "server.settings"}:
            folder = SRC / "garmrr" / Path(*layer.split("."))
            text = (folder / "README.md").read_text()
            for path in folder.iterdir():
                if path.name not in ("__init__.py", "__pycache__", "README.md"):
                    self.assertIn(f"`{path.name}{'/' * path.is_dir()}`", text, folder)

    def test_tests_sit_with_the_layer_they_cover(self):
        folders = {p.parent for p in SRC.parent.glob("tests/*/test_*.py")}
        self.assertEqual({p.name for p in folders}, {"agent", "sandbox", "server", "cli", "evals"})
        self.assertEqual([p.name for p in folders if not (p / "__init__.py").is_file()], [])

    def test_services_do_real_work(self):
        for name, imports in self.modules.items():
            if name.startswith("garmrr.server.services."):
                self.assertTrue({area(targets(t, a)) for t, a, _ in imports} & {"server.adapters", "agent", "server.repositories"}, name)

    def test_services_leave_http_and_the_environment_to_others(self):
        for path in (SRC / "garmrr" / "server" / "services").glob("*.py"):
            self.assertNotRegex(path.read_text(), r"import httpx|os\.(environ|getenv)|\bapi\.(get|post|put|patch|delete)\(", path)

    def test_the_command_line_leaves_http_to_adapters(self):
        for path in (SRC / "garmrr" / "cli").glob("*.py"):
            self.assertNotRegex(path.read_text(), r"import (httpx|requests|urllib)", path)

    def test_only_repositories_write_sql(self):
        for path in (SRC / "garmrr").rglob("*.py"):
            if path.parent.name != "repositories":
                self.assertNotRegex(path.read_text(), r"db\.execute|sqlite3", path)

    def test_only_one_file_drives_sprites(self):
        users = {name for name, imports in self.modules.items() for t, a, _ in imports
                 if targets(t, a) == "garmrr.sandbox.sprites"}
        self.assertEqual(users, {"garmrr.sandbox.fly"})

    def test_eval_code_stays_out_of_the_package(self):
        for path in (SRC / "garmrr").rglob("*.py"):
            self.assertNotRegex(path.read_text().lower(), r"cassette|import evals|from evals", path)

    def test_the_guest_program_stands_alone(self):
        self.assertEqual(self.modules["garmrr.sandbox.guest"], [])

    def test_no_private_names_across_packages(self):
        bad = []
        for name, imports in self.modules.items():
            for target, alias, line in imports:
                full = targets(target, alias)
                if area(full) == area(name):
                    continue
                names = full.split(".")[1:] + ([alias] if alias else [])
                if any(n.startswith("_") for n in names):
                    bad.append(f"{name}:{line} imports {full}" + (f" name {alias}" if alias else ""))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()


class Cycles(unittest.TestCase):
    def test_no_import_cycles(self):
        found = modules()
        names = set(found)
        graph = {
            name: {targets(t, a) for t, a, _ in imports if not t.startswith("relative")} & names
            for name, imports in found.items()
        }
        state = {}

        def visit(name, trail):
            if state.get(name) == "open":
                self.fail("import cycle: " + " -> ".join(trail + [name]))
            if state.get(name) == "done":
                return
            state[name] = "open"
            for target in sorted(graph[name]):
                if target != name and not name.startswith(target + "."):
                    visit(target, trail + [name])
            state[name] = "done"

        for name in sorted(graph):
            visit(name, [])
