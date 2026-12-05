"""SQLite storage for editions, stories and reader progress.

The rest of the app talks to the `Storage` class only, so another database
(the hosted version uses Firestore) can provide the same methods.
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS editions (
    date TEXT PRIMARY KEY,            -- YYYY-MM-DD in the edition time zone
    created_at TEXT NOT NULL,
    model TEXT NOT NULL,              -- language model used, e.g. "ollama:qwen2.5:7b"
    reports TEXT NOT NULL             -- JSON list: what each source returned
);
CREATE TABLE IF NOT EXISTS stories (
    id TEXT PRIMARY KEY,              -- hash of the link, so a link is stored once
    edition_date TEXT NOT NULL REFERENCES editions(date),
    source_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    attribution TEXT NOT NULL,
    licence TEXT NOT NULL,
    category TEXT NOT NULL,
    needs_review INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    published_at TEXT NOT NULL,
    brief TEXT NOT NULL,              -- text shown on the card
    brief_origin TEXT NOT NULL,       -- "model", "publisher" or "link-only"
    question TEXT,
    options TEXT,                     -- JSON list of four answers
    answer_index INTEGER,
    evidence TEXT,
    quiz_withheld_reason TEXT,
    is_event INTEGER NOT NULL DEFAULT 0,
    place TEXT NOT NULL DEFAULT '',   -- city and country of an event
    in_uae INTEGER NOT NULL DEFAULT 0,
    vector BLOB NOT NULL,             -- float32 embedding used for ranking
    detail TEXT                       -- source text shown when a card is opened (open licences only)
);
CREATE INDEX IF NOT EXISTS stories_by_edition ON stories(edition_date);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0,
    last_visit TEXT,
    interests TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    email TEXT,                        -- hosted accounts only
    email_digest INTEGER NOT NULL DEFAULT 1,
    picks TEXT NOT NULL DEFAULT '{}',  -- For You picks per edition date
    pilot TEXT                         -- pilot-study ratings
);
CREATE TABLE IF NOT EXISTS reads (
    user_id TEXT NOT NULL, story_id TEXT NOT NULL, read_at TEXT NOT NULL,
    PRIMARY KEY (user_id, story_id)
);
CREATE TABLE IF NOT EXISTS likes (
    user_id TEXT NOT NULL, story_id TEXT NOT NULL,
    PRIMARY KEY (user_id, story_id)
);
CREATE TABLE IF NOT EXISTS quiz_answers (
    user_id TEXT NOT NULL, story_id TEXT NOT NULL, attempt INTEGER NOT NULL,
    choice INTEGER NOT NULL, correct INTEGER NOT NULL, answered_at TEXT NOT NULL,
    PRIMARY KEY (user_id, story_id, attempt)
);
CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS xp_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL, day TEXT NOT NULL, delta INTEGER NOT NULL,
    reason TEXT NOT NULL, created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _story(row: sqlite3.Row) -> dict:
    story = dict(row)
    story["vector"] = np.frombuffer(story["vector"], dtype=np.float32)
    story["options"] = json.loads(story["options"]) if story["options"] else None
    story["needs_review"] = bool(story["needs_review"])
    story["is_event"] = bool(story["is_event"])
    story["in_uae"] = bool(story["in_uae"])
    return story


class Storage:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # Databases made before the morning email existed get the two new columns.
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(users)")}
        if "email" not in columns:
            self.db.execute("ALTER TABLE users ADD COLUMN email TEXT")
            self.db.execute("ALTER TABLE users ADD COLUMN email_digest INTEGER NOT NULL DEFAULT 1")
        if "detail" not in {row["name"] for row in self.db.execute("PRAGMA table_info(stories)")}:
            self.db.execute("ALTER TABLE stories ADD COLUMN detail TEXT")
        if "picks" not in columns:
            self.db.execute("ALTER TABLE users ADD COLUMN picks TEXT NOT NULL DEFAULT '{}'")
            self.db.execute("ALTER TABLE users ADD COLUMN pilot TEXT")

    # ---- editions and stories -------------------------------------------------

    def edition_exists(self, date: str) -> bool:
        return self.db.execute("SELECT 1 FROM editions WHERE date = ?", (date,)).fetchone() is not None

    def known_story_ids(self) -> set[str]:
        return {row["id"] for row in self.db.execute("SELECT id FROM stories")}

    def save_edition(self, date: str, model: str, reports: list[dict], stories: list[dict]) -> None:
        """Store an edition and its stories in one transaction."""
        with self.db:
            self.db.execute("INSERT INTO editions VALUES (?, ?, ?, ?)",
                            (date, _now(), model, json.dumps(reports)))
            for s in stories:
                self.db.execute(
                    "INSERT OR IGNORE INTO stories VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (s["id"], date, s["source_id"], s["source_name"], s["attribution"], s["licence"],
                     s["category"], int(s["needs_review"]), s["title"], s["url"], s["published_at"],
                     s["brief"], s["brief_origin"], s.get("question"),
                     json.dumps(s["options"]) if s.get("options") else None,
                     s.get("answer_index"), s.get("evidence"), s.get("quiz_withheld_reason"),
                     int(s.get("is_event", False)), s.get("place", ""), int(s.get("in_uae", False)),
                     np.asarray(s["vector"], dtype=np.float32).tobytes(), s.get("detail")))

    def get_setting(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_setting(self, key: str, value: str | None) -> None:
        with self.db:
            self.db.execute("DELETE FROM app_settings WHERE key = ?", (key,))
            if value is not None:
                self.db.execute("INSERT INTO app_settings VALUES (?, ?)", (key, value))

    def delete_editions(self) -> None:
        """Remove every edition and story (readers and their XP are kept). Used before rebuilding a week."""
        with self.db:
            self.db.execute("DELETE FROM stories")
            self.db.execute("DELETE FROM editions")

    def edition_dates(self) -> list[str]:
        return [r["date"] for r in self.db.execute("SELECT date FROM editions ORDER BY date")]

    def edition_meta(self, date: str) -> dict | None:
        row = self.db.execute("SELECT * FROM editions WHERE date = ?", (date,)).fetchone()
        if row is None:
            return None
        meta = dict(row)
        meta["reports"] = json.loads(meta["reports"])
        return meta

    def stories_for(self, date: str) -> list[dict]:
        """The stories of one edition. A story, or an event, belongs to one edition only."""
        rows = self.db.execute(
            "SELECT * FROM stories WHERE edition_date = ? ORDER BY published_at DESC", (date,)).fetchall()
        return [_story(r) for r in rows]

    def story(self, story_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM stories WHERE id = ?", (story_id,)).fetchone()
        return _story(row) if row else None

    # ---- readers ------------------------------------------------------------------

    def user(self, user_id: str, name: str = "Reader") -> dict:
        """Return the reader, creating the record on first use."""
        row = self.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            with self.db:
                self.db.execute("INSERT INTO users (id, name, created_at) VALUES (?, ?, ?)",
                                (user_id, name, _now()))
            row = self.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        user = dict(row)
        user["interests"] = json.loads(user["interests"])
        user["email_digest"] = bool(user["email_digest"])
        user["picks"] = json.loads(user["picks"])
        user["pilot"] = json.loads(user["pilot"]) if user["pilot"] else None
        return user

    def all_users(self) -> list[dict]:
        return [self.user(row["id"]) for row in self.db.execute("SELECT id FROM users").fetchall()]

    def activity(self, user_id: str) -> dict:
        """When this reader read and answered, for timing the pilot task."""
        reads = self.db.execute("SELECT story_id, read_at AS at FROM reads WHERE user_id = ?", (user_id,))
        quiz = self.db.execute("SELECT story_id, attempt, correct, answered_at AS at FROM quiz_answers WHERE user_id = ?", (user_id,))
        return {"reads": [dict(r) for r in reads], "quiz": [dict(r) for r in quiz]}

    def digest_readers(self) -> list[dict]:
        """Readers who have an email address and want the morning email."""
        rows = self.db.execute("SELECT name, email, streak, xp FROM users WHERE email IS NOT NULL AND email_digest = 1")
        return [dict(row) for row in rows]

    def update_user(self, user_id: str, **fields) -> None:
        allowed = {"name", "xp", "streak", "last_visit", "interests", "email", "email_digest", "picks", "pilot"}
        for key in ("picks", "pilot"):
            if key in fields:
                fields[key] = json.dumps(fields[key])
        if "email_digest" in fields:
            fields["email_digest"] = int(fields["email_digest"])
        if "interests" in fields:
            fields["interests"] = json.dumps(fields["interests"])
        for key, value in fields.items():
            if key not in allowed:
                raise ValueError(f"cannot update {key}")
            with self.db:
                self.db.execute(f"UPDATE users SET {key} = ? WHERE id = ?", (value, user_id))

    def add_xp(self, user_id: str, day: str, delta: int, reason: str) -> None:
        """Change the reader's XP (never below zero) and keep a dated record of why."""
        if delta == 0:
            return
        with self.db:
            self.db.execute("UPDATE users SET xp = MAX(0, xp + ?) WHERE id = ?", (delta, user_id))
            self.db.execute("INSERT INTO xp_log (user_id, day, delta, reason, created_at) VALUES (?,?,?,?,?)",
                            (user_id, day, delta, reason, _now()))

    def xp_log(self, user_id: str) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT day, delta, reason FROM xp_log WHERE user_id = ? ORDER BY id", (user_id,))]

    def mark_read(self, user_id: str, story_id: str) -> bool:
        """Record a read. Returns False when the story was already read."""
        with self.db:
            cursor = self.db.execute("INSERT OR IGNORE INTO reads VALUES (?, ?, ?)",
                                     (user_id, story_id, _now()))
        return cursor.rowcount == 1

    def set_like(self, user_id: str, story_id: str, liked: bool) -> None:
        with self.db:
            if liked:
                self.db.execute("INSERT OR IGNORE INTO likes VALUES (?, ?)", (user_id, story_id))
            else:
                self.db.execute("DELETE FROM likes WHERE user_id = ? AND story_id = ?", (user_id, story_id))

    def read_ids(self, user_id: str) -> set[str]:
        return {r["story_id"] for r in self.db.execute("SELECT story_id FROM reads WHERE user_id = ?", (user_id,))}

    def liked_ids(self, user_id: str) -> set[str]:
        return {r["story_id"] for r in self.db.execute("SELECT story_id FROM likes WHERE user_id = ?", (user_id,))}

    def visit_days(self, user_id: str) -> set[str]:
        return {r["day"] for r in self.db.execute(
            "SELECT DISTINCT day FROM xp_log WHERE user_id = ? AND reason = 'daily visit'", (user_id,))}

    def quiz_answers(self, user_id: str, story_id: str | None = None) -> list[dict]:
        query = "SELECT story_id, attempt, choice, correct FROM quiz_answers WHERE user_id = ?"
        args: tuple = (user_id,)
        if story_id:
            query, args = query + " AND story_id = ?", (user_id, story_id)
        return [dict(r) for r in self.db.execute(query + " ORDER BY attempt", args)]

    def record_quiz_answer(self, user_id: str, story_id: str, attempt: int, choice: int, correct: bool) -> None:
        with self.db:
            self.db.execute("INSERT INTO quiz_answers VALUES (?, ?, ?, ?, ?, ?)",
                            (user_id, story_id, attempt, choice, int(correct), _now()))

    def vectors(self, story_ids: set[str]) -> list[np.ndarray]:
        if not story_ids:
            return []
        marks = ",".join("?" * len(story_ids))
        rows = self.db.execute(f"SELECT vector FROM stories WHERE id IN ({marks})", tuple(story_ids))
        return [np.frombuffer(r["vector"], dtype=np.float32) for r in rows]
