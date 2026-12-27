"""One local SQLite database. It may vanish on restart, so GitHub stays the durable record."""

import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS done(id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, path TEXT, sha TEXT, status TEXT, created REAL,
    report TEXT, published INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS reviewed(path TEXT PRIMARY KEY, sha TEXT);
CREATE TABLE IF NOT EXISTS helped(id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS answered(id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS feedback(
    comment_id INTEGER PRIMARY KEY, repo TEXT, path TEXT, body TEXT, verdict TEXT);
"""


@contextmanager
def connect():
    path = Path(os.getenv("STATE_DB", "reviews.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        yield db
