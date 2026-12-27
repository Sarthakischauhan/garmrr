"""The diff of one changed file. garmrr keeps track of what did not fit in the first message and nobody opened."""

from core_harness import Tool

from garmrr.agent.models.diff import changes

CHARS = 28000
ROW = 4000


def parts(row, most):
    if len(row) <= most or most < 2:
        return [row]
    return [row[:most], *("…" + row[at:at + most - 1] for at in range(most, len(row), most - 1))]


class ReadDiff:
    def __init__(self, files, rest, limit=None):
        self.room = min(CHARS, max(1, limit - 200)) if limit else CHARS
        self.rows = {path: [part for row in rows for part in parts(row, min(ROW, self.room))] for path, rows in changes(files)[0]}
        self.hidden = {file["filename"]: set(range(len(self.rows[file["filename"]]))) for file in rest}

    @property
    def unread(self):
        return [path for path, rows in self.hidden.items() if rows]

    async def read_diff(self, path=None, start=1):
        if path not in self.rows:
            return f"error: {path} is not a changed file"
        if type(start) is not int or not 1 <= start <= len(self.rows[path]):
            return f"error: start must be 1 to {len(self.rows[path])}"
        shown, size = [], 0
        for n, row in enumerate(self.rows[path][start - 1:], start - 1):
            if shown and size + len(row) > self.room:
                shown.append(f"[{len(self.rows[path])} rows in all. Continue with start={n + 1}]")
                break
            shown.append(row)
            size += len(row) + 1
            self.hidden.get(path, set()).discard(n)
        return "\n".join(shown)

    def tool(self):
        return Tool(self.read_diff, name="read_diff", parallel=True, description=(
            "Read the diff of one changed file, with the line numbers that report needs. Files in patches are already shown."
        ), parameters={"type": "object", "required": ["path"], "properties": {
            "path": {"type": "string", "description": "Path of a changed file"},
            "start": {"type": "integer", "minimum": 1, "description": "First row to show, for a long diff. Default 1"},
        }})
