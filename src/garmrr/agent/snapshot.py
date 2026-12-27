"""The two commits of a pull request as files on this host. Everything that reads them stays inside them."""

import json
import os
import re
import shutil
import subprocess
import time
from fnmatch import fnmatchcase
from pathlib import Path

MAX_FILE = 1_000_000
MAX_FILES = 20_000
SEARCH_SECONDS = 10


class SnapshotError(Exception):
    pass


def resolve(ref):
    if not isinstance(ref, str) or not ref or ref.startswith("/") or "\\" in ref or "\0" in ref:
        return None
    parts = ref.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    path = Path(os.getenv("SNAPSHOT_ROOT", "/snapshots"))
    for part in parts:
        path = path / part
        if path.is_symlink():
            return None
    return path if path.is_dir() or path.is_file() else None


def clean(path):
    if not isinstance(path, str) or not path.strip() or len(path) > 1000:
        raise SnapshotError("path must be a repository-relative file path")
    if path.startswith("/") or "\\" in path or "\0" in path or re.match(r"^[A-Za-z]:", path):
        raise SnapshotError("absolute paths are not allowed; use a repository-relative path")
    parts = [p for p in path.strip().split("/") if p not in ("", ".")]
    if ".." in parts or not parts:
        raise SnapshotError("path must stay inside the repository")
    return "/".join(parts)


class Snapshot:
    def __init__(self, head, base=None, exclude=(), history=None):
        self.roots = {"head": Path(head), "base": Path(base) if base else None}
        self.exclude = list(exclude)
        self.history = Path(history) if history else None
        self._files = {}

    def visible(self, rel):
        return not any(fnmatchcase(rel, p) for p in self.exclude)

    def root(self, revision):
        if revision not in ("head", "base"):
            raise SnapshotError('revision must be "head" or "base"')
        if self.roots[revision] is None:
            raise SnapshotError("base snapshot unavailable; only head can be read")
        return self.roots[revision]

    def locate(self, revision, path):
        rel = clean(path)
        target = self.root(revision)
        if not self.visible(rel):
            raise SnapshotError(f"{rel} not found at {revision}")
        for part in rel.split("/"):
            target = target / part
            if target.is_symlink():
                raise SnapshotError(f"{rel} is behind a symlink and cannot be read")
        if not target.is_file():
            raise SnapshotError(f"{rel} not found at {revision}")
        return rel, target

    def lines(self, revision, rel):
        target = self.root(revision) / rel
        try:
            if target.stat().st_size > MAX_FILE:
                return None
            data = target.read_bytes()
        except OSError:
            return None
        if b"\0" in data[:4096]:
            return None
        return data.decode("utf-8", "replace").splitlines()

    def text(self, path, revision):
        try:
            return self.lines(revision, self.locate(revision, path)[0]) or []
        except SnapshotError:
            return []

    def files(self, revision):
        if revision not in self._files:
            root, found = self.root(revision), []
            for folder, dirs, names in os.walk(root):
                dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(folder, d)))
                for name in sorted(names):
                    full = os.path.join(folder, name)
                    rel = Path(full).relative_to(root).as_posix()
                    if os.path.islink(full) or not self.visible(rel) or os.path.getsize(full) > MAX_FILE:
                        continue
                    found.append(rel)
                if len(found) >= MAX_FILES:
                    break
            self._files[revision] = found[:MAX_FILES]
        return self._files[revision]

    def commits(self):
        try:
            entries = json.loads(self.history.read_text()) if self.history else None
        except (OSError, ValueError):
            return None
        return entries if isinstance(entries, list) else None

    def scan(self, revision, pattern, limit, regex=False, glob=None):
        allowed = set(self.files(revision))
        if glob:
            allowed = {rel for rel in allowed if fnmatchcase(rel, glob)}
        hits = []
        for hit in self.matches(revision, pattern, regex, allowed):
            hits.append(hit)
            if len(hits) >= limit:
                return hits, True
        return hits, False

    def matches(self, revision, pattern, regex, allowed):
        if shutil.which("rg"):
            yield from self.ripgrep(revision, pattern, regex, allowed)
            return
        if regex:
            try:
                test = re.compile(pattern).search
            except re.error as error:
                raise SnapshotError(f"invalid regex: {error}") from None
        else:
            test = lambda line: pattern in line  # noqa: E731
        deadline = time.monotonic() + SEARCH_SECONDS
        for rel in sorted(allowed):
            if time.monotonic() > deadline:
                raise SnapshotError("search timed out; narrow the pattern or path_glob")
            for i, line in enumerate(self.lines(revision, rel) or (), 1):
                if test(line):
                    yield rel, i, line

    def ripgrep(self, revision, pattern, regex, allowed):
        command = ["rg", "--json", "--no-config", "--no-messages", "--no-ignore", "--hidden", "--no-follow",
                   "--max-filesize", str(MAX_FILE), "--max-count", "200", "--sort", "path"]
        command += ([] if regex else ["-F"]) + ["-e", pattern]
        deadline = time.monotonic() + SEARCH_SECONDS
        proc = subprocess.Popen(command, cwd=self.root(revision), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
        binary = {}
        try:
            for raw in proc.stdout:
                if time.monotonic() > deadline:
                    raise SnapshotError("search timed out; narrow the pattern or path_glob")
                event = json.loads(raw)
                if event.get("type") != "match":
                    continue
                data = event["data"]
                rel = data["path"].get("text", "").removeprefix("./")
                if rel not in allowed:
                    continue
                if rel not in binary:
                    binary[rel] = self.lines(revision, rel) is None
                if not binary[rel]:
                    yield rel, data["line_number"], data["lines"].get("text", "").rstrip("\r\n")
            proc.wait(timeout=SEARCH_SECONDS)
            if proc.returncode == 2 and "regex" in (message := proc.stderr.read()):
                reason = [line.strip() for line in message.splitlines() if line.strip().startswith("error")]
                raise SnapshotError(f"invalid pattern: {(reason or ['regex parse error'])[-1][:200]}")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
            proc.stderr.close()
