"""Everything garmrr remembers about reviews. No other module writes review SQL."""

import json
import time
import uuid
from contextlib import contextmanager

from garmrr.server.repositories.database import SCHEMA


class Reviews:
    def __init__(self, db):
        self.db = db
        db.executescript(SCHEMA)

    def is_done(self, key):
        return self.db.execute("SELECT 1 FROM done WHERE id=?", (key,)).fetchone() is not None

    def mark_done(self, *keys):
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO done VALUES (?)", [(k,) for k in keys])

    def complete(self, keys, scope, sha):
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO done VALUES (?)", [(k,) for k in keys])
            self.db.execute("INSERT OR REPLACE INTO reviewed VALUES (?,?)", (scope, sha))

    def last_sha(self, scope):
        row = self.db.execute("SELECT sha FROM reviewed WHERE path=?", (scope,)).fetchone()
        return row and row[0]

    def unhelped(self, ids):
        return [i for i in ids if not self.db.execute("SELECT 1 FROM helped WHERE id=?", (i,)).fetchone()]

    def mark_helped(self, ids):
        with self.db:
            self.db.executemany("INSERT INTO helped VALUES (?)", [(i,) for i in ids])

    def is_answered(self, comment_id):
        return self.db.execute("SELECT 1 FROM answered WHERE id=?", (comment_id,)).fetchone() is not None

    def mark_answered(self, comment_id):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO answered VALUES (?)", (comment_id,))

    def save_feedback(self, repo, rows):
        with self.db:
            self.db.executemany(
                "INSERT INTO feedback VALUES (?,?,?,?,?) ON CONFLICT(comment_id) DO UPDATE SET verdict=excluded.verdict",
                [(comment, repo, path, body, verdict) for comment, path, body, verdict in rows],
            )

    def feedback_counts(self, repo):
        return dict(self.db.execute("SELECT verdict, COUNT(*) FROM feedback WHERE repo=? GROUP BY verdict", (repo,)))

    def rejected(self, repo, limit=15):
        rows = self.db.execute(
            "SELECT body FROM feedback WHERE repo=? AND verdict='rejected' ORDER BY comment_id DESC LIMIT ?", (repo, limit))
        return [body for (body,) in rows]

    @contextmanager
    def run(self, path, sha):
        key = uuid.uuid4().hex
        data = {"id": key, "session": None, "status": "interrupted", "published": 0}
        with self.db:
            self.db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,0)", (key, path, sha, "running", time.time(), "{}"))
        try:
            yield data
        except BaseException as exc:
            data.update(status="failed", error=type(exc).__name__)
            raise
        finally:
            with self.db:
                self.db.execute("UPDATE runs SET report=?,status=?,published=? WHERE id=?",
                                (json.dumps(data), data["status"], data["published"], key))
            print(json.dumps({"run": key, "status": data["status"], "published": data["published"]}), flush=True)

    def reports(self, path):
        rows = self.db.execute("SELECT report FROM runs WHERE path=? AND status!='running'", (path,))
        return [json.loads(report) for (report,) in rows]

    def finished_runs(self):
        return self.db.execute("SELECT id,path,status,report FROM runs WHERE status!='running' ORDER BY rowid").fetchall()

    def report(self, run_id):
        row = self.db.execute("SELECT report FROM runs WHERE id=?", (run_id,)).fetchone()
        return row and row[0]
