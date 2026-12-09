"""Database helpers: SQLite connection and table creation."""
import os
import sqlite3
from flask import g

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "complaints.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    employee_id   TEXT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    contact       TEXT,
    email         TEXT,
    role          TEXT NOT NULL DEFAULT 'employee' CHECK (role IN ('employee','admin')),
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS complaints (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    complaint_id TEXT NOT NULL UNIQUE,
    user_id      INTEGER NOT NULL REFERENCES users(id),
    category     TEXT NOT NULL CHECK (category IN ('Workplace','Residential Area')),
    title        TEXT NOT NULL,
    description  TEXT NOT NULL,
    location     TEXT,
    image        TEXT,
    priority     TEXT NOT NULL DEFAULT 'Medium' CHECK (priority IN ('Low','Medium','High','Urgent')),
    rating       INTEGER,
    feedback     TEXT,
    status       TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending','In Progress','Resolved')),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS complaint_updates (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    complaint_id INTEGER NOT NULL REFERENCES complaints(id),
    status       TEXT NOT NULL,
    remark       TEXT,
    updated_by   INTEGER NOT NULL REFERENCES users(id),
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    to_addr    TEXT NOT NULL,
    subject    TEXT NOT NULL,
    body       TEXT NOT NULL,
    status     TEXT NOT NULL,
    error      TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS complaint_supporters (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    complaint_id INTEGER NOT NULL REFERENCES complaints(id),
    user_id      INTEGER NOT NULL REFERENCES users(id),
    created_at   TEXT NOT NULL,
    UNIQUE (complaint_id, user_id)
);
"""


def get_db():
    """One connection per request."""
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create tables if they do not exist."""
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    if "email" not in [r[1] for r in con.execute("PRAGMA table_info(users)")]:
        con.execute("ALTER TABLE users ADD COLUMN email TEXT")
    # Upgrade an older database (from Review 2) by adding the new columns
    cols = [r[1] for r in con.execute("PRAGMA table_info(complaints)")]
    for name, ddl in (("priority", "TEXT NOT NULL DEFAULT 'Medium'"), ("rating", "INTEGER"), ("feedback", "TEXT")):
        if name not in cols:
            con.execute(f"ALTER TABLE complaints ADD COLUMN {name} {ddl}")
    con.commit()
    con.close()
