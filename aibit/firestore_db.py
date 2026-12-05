"""Firestore storage for the hosted version.

It offers the same methods as `db.Storage` (SQLite), so the service, the rules
and the daily pipeline run unchanged. Each reader's progress lives under
users/{uid}, which is what keeps a phone and a laptop in step.

Collections:
    editions/{date}                     edition record
    stories/{id}                        one story (embedding stored as a list)
    users/{uid}                         name, xp, streak, last_visit, interests
    users/{uid}/reads/{story_id}
    users/{uid}/likes/{story_id}
    users/{uid}/quiz/{story_id}_{attempt}
    users/{uid}/xp_log/{auto id}
"""
import time
from datetime import datetime, timezone

import numpy as np
from google.api_core.exceptions import AlreadyExists, Conflict
from google.cloud import firestore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _story(snapshot) -> dict:
    story = snapshot.to_dict()
    story["id"] = snapshot.id
    story["vector"] = np.array(story["vector"], dtype=np.float32)
    story.setdefault("question", None)
    story.setdefault("options", None)
    story.setdefault("answer_index", None)
    story.setdefault("evidence", None)
    story.setdefault("detail", None)
    story.setdefault("place", "")
    story.setdefault("in_uae", False)
    return story


class FirestoreStorage:
    def __init__(self, client: firestore.Client | None = None):
        self.db = client or firestore.Client()
        # An edition and its stories never change after they are saved, so they are
        # read from Firestore once and then kept in memory. This is what makes
        # opening the app and switching dates quick.
        self._editions: dict[str, dict] = {}        # date -> edition record
        self._stories: dict[str, list[dict]] = {}   # date -> stories shown on that date
        self._by_id: dict[str, dict] = {}           # story id -> story
        self._dates: tuple[float, list[str]] | None = None   # (when read, dates)

    def _user(self, user_id: str):
        return self.db.collection("users").document(user_id)

    # ---- editions and stories -------------------------------------------------

    def edition_exists(self, date: str) -> bool:
        return self.edition_meta(date) is not None

    def known_story_ids(self) -> set[str]:
        return {doc.id for doc in self.db.collection("stories").select([]).stream()}

    def save_edition(self, date: str, model: str, reports: list[dict], stories: list[dict]) -> None:
        batch = self.db.batch()
        for s in stories:
            data = {key: value for key, value in s.items() if key != "id"}
            data["vector"] = [float(x) for x in s["vector"]]
            data["edition_date"] = date
            batch.set(self.db.collection("stories").document(s["id"]), data)
        # The edition record is written last, so a half-written edition is never shown as ready.
        batch.set(self.db.collection("editions").document(date),
                  {"created_at": _now(), "model": model, "reports": reports})
        batch.commit()
        self._dates = None                           # the list of dates has changed

    def get_setting(self, key: str) -> str | None:
        snapshot = self.db.collection("app_settings").document(key).get()
        return snapshot.to_dict().get("value") if snapshot.exists else None

    def set_setting(self, key: str, value: str | None) -> None:
        ref = self.db.collection("app_settings").document(key)
        if value is None:
            ref.delete()
        else:
            ref.set({"value": value})

    def delete_editions(self) -> None:
        """Remove every edition and story (readers and their XP are kept). Used before rebuilding a week."""
        for name in ("stories", "editions"):
            for doc in self.db.collection(name).stream():
                self.db.collection(name).document(doc.id).delete()
        self._editions, self._stories, self._by_id, self._dates = {}, {}, {}, None

    def edition_dates(self) -> list[str]:
        if self._dates is None or time.monotonic() - self._dates[0] > 60:    # a new date appears once a day
            dates = sorted(doc.id for doc in self.db.collection("editions").select([]).stream())
            self._dates = (time.monotonic(), dates)
        return list(self._dates[1])

    def edition_meta(self, date: str) -> dict | None:
        if date not in self._editions:
            snapshot = self.db.collection("editions").document(date).get()
            if not snapshot.exists:
                return None                          # not cached: it may be created later
            self._editions[date] = {"date": date, **snapshot.to_dict()}
        return self._editions[date]

    def stories_for(self, date: str) -> list[dict]:
        """The stories of one edition. A story, or an event, belongs to one edition only."""
        if date in self._stories:
            return self._stories[date]
        stories = self.db.collection("stories")
        found = {doc.id: _story(doc) for doc in stories.where("edition_date", "==", date).stream()}
        ordered = sorted(found.values(), key=lambda s: s["published_at"], reverse=True)
        if self.edition_exists(date):
            self._stories[date] = ordered
            self._by_id.update({s["id"]: s for s in ordered})
        return ordered

    def story(self, story_id: str) -> dict | None:
        if story_id not in self._by_id:
            snapshot = self.db.collection("stories").document(story_id).get()
            if not snapshot.exists:
                return None
            self._by_id[story_id] = _story(snapshot)
        return self._by_id[story_id]

    # ---- readers ------------------------------------------------------------------

    def user(self, user_id: str, name: str = "Reader") -> dict:
        ref = self._user(user_id)
        snapshot = ref.get()
        if not snapshot.exists:
            ref.set({"name": name, "xp": 0, "streak": 0, "last_visit": None,
                     "interests": [], "created_at": _now()})
            snapshot = ref.get()
        return {"id": user_id, "email_digest": True, "picks": {}, "pilot": None, **snapshot.to_dict()}

    def all_users(self) -> list[dict]:
        return [{"id": doc.id, "email_digest": True, "picks": {}, "pilot": None, **doc.to_dict()}
                for doc in self.db.collection("users").stream()]

    def activity(self, user_id: str) -> dict:
        """When this reader read and answered, for timing the pilot task."""
        reads = [{"story_id": d.id, "at": d.get("read_at")} for d in self._user(user_id).collection("reads").stream()]
        quiz = [{"story_id": d.get("story_id"), "attempt": d.get("attempt"), "correct": d.get("correct"),
                 "at": d.get("answered_at")} for d in self._user(user_id).collection("quiz").stream()]
        return {"reads": reads, "quiz": quiz}

    def digest_readers(self) -> list[dict]:
        """Readers who have an email address and want the morning email."""
        readers = []
        for doc in self.db.collection("users").stream():
            data = doc.to_dict()
            if data.get("email") and data.get("email_digest", True):
                readers.append({"name": data.get("name"), "email": data["email"], "streak": data.get("streak", 0), "xp": data.get("xp", 0)})
        return readers

    def update_user(self, user_id: str, **fields) -> None:
        allowed = {"name", "xp", "streak", "last_visit", "interests", "email", "email_digest", "picks", "pilot"}
        if set(fields) - allowed:
            raise ValueError(f"cannot update {sorted(set(fields) - allowed)}")
        self._user(user_id).update(fields)

    def add_xp(self, user_id: str, day: str, delta: int, reason: str) -> None:
        """Change the reader's XP (never below zero) and keep a dated record of why."""
        if delta == 0:
            return
        ref = self._user(user_id)

        @firestore.transactional
        def change(transaction):
            current = ref.get(transaction=transaction).to_dict().get("xp", 0)
            transaction.update(ref, {"xp": max(0, current + delta)})

        change(self.db.transaction())
        ref.collection("xp_log").add({"day": day, "delta": delta, "reason": reason, "created_at": _now()})

    def xp_log(self, user_id: str) -> list[dict]:
        docs = self._user(user_id).collection("xp_log").order_by("created_at").stream()
        return [{"day": d.get("day"), "delta": d.get("delta"), "reason": d.get("reason")} for d in docs]

    def mark_read(self, user_id: str, story_id: str) -> bool:
        """Record a read. Returns False when the story was already read."""
        try:
            self._user(user_id).collection("reads").document(story_id).create({"read_at": _now()})
            return True
        except (AlreadyExists, Conflict):
            return False

    def set_like(self, user_id: str, story_id: str, liked: bool) -> None:
        ref = self._user(user_id).collection("likes").document(story_id)
        if liked:
            ref.set({"liked_at": _now()})
        else:
            ref.delete()

    def read_ids(self, user_id: str) -> set[str]:
        return {doc.id for doc in self._user(user_id).collection("reads").select([]).stream()}

    def liked_ids(self, user_id: str) -> set[str]:
        return {doc.id for doc in self._user(user_id).collection("likes").select([]).stream()}

    def visit_days(self, user_id: str) -> set[str]:
        docs = self._user(user_id).collection("xp_log").where("reason", "==", "daily visit").stream()
        return {doc.get("day") for doc in docs}

    def quiz_answers(self, user_id: str, story_id: str | None = None) -> list[dict]:
        query = self._user(user_id).collection("quiz")
        if story_id:
            query = query.where("story_id", "==", story_id)
        answers = [doc.to_dict() for doc in query.stream()]
        return sorted(answers, key=lambda a: a["attempt"])

    def record_quiz_answer(self, user_id: str, story_id: str, attempt: int, choice: int, correct: bool) -> None:
        self._user(user_id).collection("quiz").document(f"{story_id}_{attempt}").set(
            {"story_id": story_id, "attempt": attempt, "choice": choice,
             "correct": bool(correct), "answered_at": _now()})

    def vectors(self, story_ids: set[str]) -> list[np.ndarray]:
        if not story_ids:
            return []
        missing = [self.db.collection("stories").document(i) for i in story_ids if i not in self._by_id]
        for doc in (self.db.get_all(missing) if missing else []):
            if doc.exists:
                self._by_id[doc.id] = _story(doc)
        return [self._by_id[i]["vector"] for i in story_ids if i in self._by_id]
