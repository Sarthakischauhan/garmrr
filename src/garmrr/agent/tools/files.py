"""Read-only tools over a snapshot, for a review without a sandbox. With one the agent has a shell."""

from core_harness import Tool

from garmrr.agent.snapshot import SnapshotError, clean

PER_CALL = 32_000
LINE = 300


def clip(line):
    return line if len(line) <= LINE else line[:LINE] + " …"


def number(value, default):
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise SnapshotError("line numbers must be integers") from None


def string(text):
    return {"type": "string", "description": text}


REVISION = {"type": "string", "enum": ["head", "base"], "description": "head (the PR) or base (before the PR). Default head."}


class RepoTools:
    def __init__(self, snapshot, max_calls=None, max_bytes=None, output_bytes=PER_CALL):
        self.snapshot = snapshot
        self.max_calls, self.max_bytes, self.output_bytes = max_calls, max_bytes, output_bytes
        self.calls = self.used = 0

    def run(self, name, fn):
        if (self.max_calls is not None and self.calls >= self.max_calls) or (
            self.max_bytes is not None and self.used >= self.max_bytes
        ):
            text = (
                f"budget exhausted: {self.calls} tool calls and {self.used} bytes used. "
                "Do not call more tools; finish the review with the evidence you have."
            )
        else:
            self.calls += 1
            try:
                text = fn()
            except SnapshotError as error:
                text = f"error: {error}"
            except Exception as error:
                text = f"error: {name} failed ({type(error).__name__})"
            room = self.output_bytes
            if self.max_bytes is not None:
                left = self.max_bytes - self.used
                room = left if room is None else min(room, left)
            data = text.encode()
            if room is not None and len(data) > room:
                note = "\n[output truncated by the byte budget]"
                keep = max(0, room - len(note))
                text = (data[:keep].decode("utf-8", "ignore") + note).encode()[:room].decode("utf-8", "ignore")
            self.used += len(text.encode())
        return text

    def read_file(self, path, start_line=1, end_line=None, revision="head"):
        return self.run("read_file", lambda: self.excerpt(path, start_line, end_line, revision))

    def excerpt(self, path, start_line, end_line, revision):
        rel, _ = self.snapshot.locate(revision, path)
        lines = self.snapshot.lines(revision, rel)
        if lines is None:
            raise SnapshotError(f"{rel} is binary or larger than 1 MB")
        start = max(1, number(start_line, 1))
        end = min(number(end_line, start + 199), start + 399, len(lines))
        if start > len(lines):
            return f"{rel}@{revision} has {len(lines)} lines; start_line {start} is past the end"
        if end < start:
            raise SnapshotError("end_line must not be before start_line")
        body = [f"{rel}@{revision}:{n}: {clip(lines[n - 1])}" for n in range(start, end + 1)]
        if end < len(lines):
            body.append(f"[{rel}@{revision} has {len(lines)} lines; continue with start_line={end + 1}]")
        return "\n".join(body)

    def search_code(self, pattern, path_glob=None, revision="head", regex=False):
        def go():
            if not isinstance(pattern, str) or not pattern or len(pattern) > 200:
                raise SnapshotError("pattern must be 1 to 200 characters")
            hits, more = self.snapshot.scan(revision, pattern, 50, regex=bool(regex), glob=path_glob or None)
            if not hits:
                return f"no matches for {pattern!r} at {revision}"
            out, last = [], None
            for rel in dict.fromkeys(rel for rel, _, _ in hits):
                lines = self.snapshot.lines(revision, rel) or []
                wanted = {n for r, n, _ in hits if r == rel}
                shown = sorted({i for n in wanted for i in range(n - 2, n + 3) if 1 <= i <= len(lines)})
                for i in shown:
                    if last is not None and (last[0] != rel or i != last[1] + 1):
                        out.append("--")
                    mark = ":" if i in wanted else "-"
                    out.append(f"{rel}@{revision}:{i}{mark} {clip(lines[i - 1])}")
                    last = rel, i
            if more:
                out.append("[50 matches shown; narrow the pattern or path_glob for more]")
            return "\n".join(out)

        return self.run("search_code", go)

    def git_history(self, path):
        def go():
            rel = clean(path)
            if not self.snapshot.visible(rel):
                raise SnapshotError(f"{rel} not found")
            entries = self.snapshot.commits()
            if entries is None:
                return "history unavailable"
            rows = [e for e in entries if isinstance(e, dict) and e.get("path") == rel][:10]
            if not rows:
                return f"no recorded commits for {rel} (history covers only changed files)"
            return "\n".join(
                f"{str(e.get('sha', ''))[:10]} {str(e.get('date', ''))[:10]} "
                + clip(" ".join(str(e.get("message", "")).split("\n", 1)[0].split()))
                for e in rows
            )

        return self.run("git_history", go)

    def tools(self):
        line = lambda text: {"type": "integer", "minimum": 1, "description": text}  # noqa: E731
        path = string("Repository-relative file path, for example src/app.py.")
        specs = [
            (self.read_file, "Read lines of a file at head (the PR) or base. Returns up to 400 lines prefixed "
             "path@revision:LINE. Use it to check a hypothesis about code outside the patch.",
             {"path": path, "start_line": line("First line, default 1."),
              "end_line": line("Last line, default start_line + 199, at most start_line + 399."),
              "revision": REVISION}, ["path"]),
            (self.search_code, "Search the repository text. Fixed-string by default; set regex true for a regular "
             "expression. Returns up to 50 matches with 2 lines of context, prefixed path@revision:LINE.",
             {"pattern": string("Text or regex to find, at most 200 characters."),
              "path_glob": string("Optional glob on the repository path, for example src/*.py. A star also matches slashes."),
              "revision": REVISION, "regex": {"type": "boolean", "description": "Treat pattern as a regex. Default false."}},
             ["pattern"]),
            (self.git_history, "Recent commits that touched a changed file: sha, date and subject, up to 10.",
             {"path": path}, ["path"]),
        ]
        return [
            Tool(fn, name=fn.__name__, description=text,
                 parameters={"type": "object", "properties": props, "required": required})
            for fn, text, props, required in specs
        ]
