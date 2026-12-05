"""What a reader can do: open the app, read, like, answer a quiz, set interests.

Each method combines the stored data (db.py) with the rules (game.py, ranker.py).
The web API is a thin layer over this class, and the tests call it directly.
"""
import json
import os
import random
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from . import game, ranker
from .classifier import CATEGORY_DESCRIPTIONS
from .db import Storage
from .embeddings import Embedder
from .sources import CATEGORIES


PICKS_KEPT = 7     # days of For You picks remembered per reader


class ReaderError(ValueError):
    """A request that cannot be carried out, e.g. a quiz with no attempts left."""


class ReaderService:
    def __init__(self, storage: Storage, embedder: Embedder, admin_emails: tuple = ()):
        self.storage = storage
        self.embedder = embedder
        self.admin_emails = tuple(admin_emails)
        self._category_vectors: dict | None = None

    @property
    def category_vectors(self) -> dict:
        """One vector per category, used to turn chosen interests into a profile.

        The hosted image stores them in a file when it is built, so opening the
        app never has to load the language model."""
        if self._category_vectors is None:
            saved = Path(os.environ.get("AIBIT_MODEL_CACHE", "")) / "category_vectors.json"
            if os.environ.get("AIBIT_MODEL_CACHE") and saved.is_file():
                data = json.loads(saved.read_text())
                self._category_vectors = {k: np.array(v, dtype=np.float32) for k, v in data.items()}
            else:
                vectors = self.embedder.embed(list(CATEGORY_DESCRIPTIONS.values()))
                self._category_vectors = dict(zip(CATEGORY_DESCRIPTIONS, vectors))
        return self._category_vectors

    # ---- visits and progress ---------------------------------------------------------

    def open_app(self, user_id: str, today: str) -> dict:
        """Apply the daily visit bonus and any missed-day deduction."""
        user = self.storage.user(user_id)
        last = date.fromisoformat(user["last_visit"]) if user["last_visit"] else None
        visit = game.apply_visit(last, user["streak"], user["xp"], date.fromisoformat(today))
        if visit.first_visit_today:
            # The penalty is taken first so the log shows exactly what was deducted.
            self.storage.add_xp(user_id, today, -visit.penalty, f"missed {visit.missed_days} day(s)")
            self._give_xp(user_id, today, game.XP_DAILY_VISIT, "daily visit")
            self.storage.update_user(user_id, streak=visit.streak, last_visit=today)
        return {"missed_days": visit.missed_days, "first_visit_today": visit.first_visit_today}

    def progress(self, user_id: str, today: str) -> dict:
        user = self.storage.user(user_id)
        bit = game.bit_state(user["xp"])
        visited = self.storage.visit_days(user_id)
        day = date.fromisoformat(today)
        last_seven = [(day - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]
        return {
            "name": user["name"], "xp": user["xp"], "streak": user["streak"],
            "level": bit.level, "stage": bit.stage, "stage_number": bit.stage_number,
            "next_level_xp": bit.next_level_xp, "interests": user["interests"],
            "email_digest": bool(user.get("email_digest", True)),
            "pilot_done": bool((user.get("pilot") or {}).get("ratings")),
            "is_admin": bool(user.get("email")) and user["email"].lower() in self.admin_emails,
            "articles_read": len(self.storage.read_ids(user_id)),
            "last_seven_days": [{"date": d, "visited": d in visited} for d in last_seven],
        }

    def rewards(self, user_id: str) -> list[dict]:
        """The reader's badges, worked out from what they have read and solved."""
        user = self.storage.user(user_id)
        bit = game.bit_state(user["xp"])
        read = [self.storage.story(story_id) for story_id in self.storage.read_ids(user_id)]
        categories = [story["category"] for story in read if story]
        answers = self.storage.quiz_answers(user_id)
        solved = {a["story_id"] for a in answers if a["correct"]}
        first_try = {a["story_id"] for a in answers if a["correct"] and a["attempt"] == 1}
        return game.rewards({
            "reads": len(read), "streak": user["streak"], "quizzes": len(solved), "first_try": len(first_try),
            "categories": set(categories), "arab_reads": categories.count("arabworld"),
            "research_reads": categories.count("research"), "likes": len(self.storage.liked_ids(user_id)),
            "level": bit.level, "stage_number": bit.stage_number,
        })

    def _unlocked(self, user_id: str) -> set[str]:
        return {r["id"] for r in self.rewards(user_id) if r["unlocked"]}

    def _new_rewards(self, user_id: str, before: set[str]) -> list[dict]:
        """Rewards unlocked by the action that just happened, for the pop-up."""
        return [r for r in self.rewards(user_id) if r["unlocked"] and r["id"] not in before]

    def _give_xp(self, user_id: str, day: str, amount: int, reason: str) -> int:
        """Add XP, never more than the daily cap allows. Returns what was actually given."""
        earned_today = sum(e["delta"] for e in self.storage.xp_log(user_id) if e["day"] == day and e["delta"] > 0)
        amount = game.within_daily_cap(earned_today, amount)
        self.storage.add_xp(user_id, day, amount, reason)
        return amount

    def set_profile(self, user_id: str, name: str | None, interests: list[str] | None,
                    email_digest: bool | None = None) -> None:
        self.storage.user(user_id)
        if email_digest is not None:
            self.storage.update_user(user_id, email_digest=email_digest)
        if name is not None:
            if not name.strip():
                raise ReaderError("name cannot be empty")
            self.storage.update_user(user_id, name=name.strip()[:40])
        if interests is not None:
            unknown = set(interests) - set(CATEGORIES)
            if unknown:
                raise ReaderError(f"unknown categories: {sorted(unknown)}")
            self.storage.update_user(user_id, interests=sorted(set(interests)))

    # ---- stories --------------------------------------------------------------------------

    def for_you(self, user_id: str, edition: str) -> list[str]:
        """The reader's six picks for one edition.

        They are chosen once, the first time the reader opens that edition, and then
        kept. Likes and reads during the day shape the next edition's picks, so the
        list does not keep changing while it is being read."""
        user = self.storage.user(user_id)
        picks = dict(user.get("picks") or {})
        if not self.storage.edition_exists(edition):
            return []
        stories = self.storage.stories_for(edition)
        # Saved picks are kept only while their stories still exist (an edition can be rebuilt).
        saved = [i for i in picks.get(edition, []) if i in {s["id"] for s in stories}]
        if saved:
            return saved
        read, liked = self.storage.read_ids(user_id), self.storage.liked_ids(user_id)
        candidates = [ranker.Candidate(s["id"], s["vector"], s["published_at"])
                      for s in stories if s["id"] not in read and not s["is_event"]]
        profile = ranker.build_profile(
            liked=self.storage.vectors(liked),
            read=self.storage.vectors(read - liked),
            interests=[self.category_vectors[c] for c in user["interests"]],
        )
        picks[edition] = ranker.rank_for_you(candidates, profile)
        newest = sorted(picks)[-PICKS_KEPT:]                       # keep the last few days only
        self.storage.update_user(user_id, picks={day: picks[day] for day in newest})
        return picks[edition]

    def calendar(self, read: set[str]) -> list[dict]:
        """For each edition: how many stories it had and how many of them this reader has read."""
        days = []
        for day in self.storage.edition_dates():
            stories = [s["id"] for s in self.storage.stories_for(day) if s.get("edition_date", day) == day]
            days.append({"date": day, "stories": len(stories), "read": sum(i in read for i in stories)})
        return days

    def admin_overview(self) -> list[dict]:
        """One row per reader for the owner: who they are, where their Bit is and what they have done."""
        rows = []
        for reader in self.storage.all_users():
            bit = game.bit_state(reader.get("xp", 0))
            activity = self.storage.activity(reader["id"])
            solved = {q["story_id"] for q in activity["quiz"] if q["correct"]}
            moments = [r["at"] for r in activity["reads"]] + [q["at"] for q in activity["quiz"]]
            pilot = reader.get("pilot")
            rows.append({
                "name": reader.get("name"), "email": reader.get("email"), "joined": (reader.get("created_at") or "")[:10],
                "last_visit": reader.get("last_visit"), "last_action": max(moments) if moments else None,
                "level": bit.level, "stage": bit.stage, "xp": bit.xp, "streak": reader.get("streak", 0),
                "stories_read": len(activity["reads"]), "quizzes_solved": len(solved),
                "likes": len(self.storage.liked_ids(reader["id"])), "interests": reader.get("interests", []),
                "pilot": (f"{pilot['useful_for_you']} vs {pilot['useful_newest']}"
                          + (f", task {pilot['task_seconds']} s" if pilot.get("task_seconds") else ""))
                         if pilot and pilot.get("ratings") else None,
            })
        return sorted(rows, key=lambda r: r["last_action"] or "", reverse=True)

    def set_everyone_xp(self, xp: int, day: str) -> int:
        """Owner action after a rule change: put every reader on the same XP. Returns how many readers."""
        readers = self.storage.all_users()
        for reader in readers:
            self.storage.add_xp(reader["id"], day, xp - reader.get("xp", 0), "reset after rule change")
        return len(readers)

    def edition_view(self, user_id: str, edition: str) -> dict:
        """Everything the page needs for one date. The correct answer is never sent in advance."""
        read, liked = self.storage.read_ids(user_id), self.storage.liked_ids(user_id)
        answers: dict[str, list[dict]] = {}
        for answer in self.storage.quiz_answers(user_id):
            answers.setdefault(answer["story_id"], []).append(answer)
        stories = []
        # A story belongs to one edition only, so a title never appears on two days.
        found = self.storage.stories_for(edition)
        for s in found:
            tries = answers.get(s["id"], [])
            finished = any(a["correct"] for a in tries) or len(tries) >= game.MAX_QUIZ_ATTEMPTS
            stories.append({
                "id": s["id"], "category": s["category"], "title": s["title"], "url": s["url"],
                "source": s["source_name"], "attribution": s["attribution"], "licence": s["licence"],
                "published_at": s["published_at"], "brief": s["brief"], "brief_origin": s["brief_origin"],
                "is_event": s["is_event"], "place": s.get("place", ""), "in_uae": bool(s.get("in_uae")),
                "detail": s.get("detail"),
                "read": s["id"] in read, "liked": s["id"] in liked,
                "xp": game.xp_for_read(s["category"]),
                "quiz": None if not s["question"] else {
                    "question": s["question"], "options": s["options"],
                    "attempts_used": len(tries), "finished": finished,
                    "solved": any(a["correct"] for a in tries),
                    "answer_index": s["answer_index"] if finished else None,
                    "evidence": s["evidence"] if finished else None,
                },
            })
        meta = self.storage.edition_meta(edition)
        return {
            "date": edition, "exists": meta is not None,
            "created_at": meta["created_at"] if meta else None,
            "model": meta["model"] if meta else None,
            "stories": stories, "for_you": self.for_you(user_id, edition),
            "dates": self.storage.edition_dates(),
            "calendar": self.calendar(read),
            "categories": CATEGORIES,
        }

    def read_story(self, user_id: str, story_id: str, today: str) -> dict:
        story = self._story(story_id)
        self.storage.user(user_id)
        earned, before = 0, self._unlocked(user_id)
        if self.storage.mark_read(user_id, story_id):          # XP is given once per story
            # The daily cap belongs to the story's own edition, so catching up on
            # yesterday's stories uses yesterday's allowance, not today's.
            earned = self._give_xp(user_id, story.get("edition_date") or today,
                                   game.xp_for_read(story["category"]), f"read {story_id}")
        return {"xp_earned": earned, "new_rewards": self._new_rewards(user_id, before)}

    def like_story(self, user_id: str, story_id: str, liked: bool) -> dict:
        self._story(story_id)
        self.storage.user(user_id)
        self.storage.set_like(user_id, story_id, liked)
        return {"liked": liked}

    def answer_quiz(self, user_id: str, story_id: str, choice: int, today: str) -> dict:
        story = self._story(story_id)
        if not story["question"]:
            raise ReaderError("this story has no quiz")
        if choice not in range(4):
            raise ReaderError("choice must be 0 to 3")
        if story_id not in self.storage.read_ids(user_id):
            raise ReaderError("read the story before taking its quiz")
        tries = self.storage.quiz_answers(user_id, story_id)
        if any(t["correct"] for t in tries) or len(tries) >= game.MAX_QUIZ_ATTEMPTS:
            raise ReaderError("this quiz is finished")
        attempt = len(tries) + 1
        correct = choice == story["answer_index"]
        before = self._unlocked(user_id)
        self.storage.record_quiz_answer(user_id, story_id, attempt, choice, correct)
        earned = self._give_xp(user_id, story.get("edition_date") or today,
                               game.xp_for_quiz(attempt, correct), f"quiz {story_id}")
        finished = correct or attempt >= game.MAX_QUIZ_ATTEMPTS
        return {
            "correct": correct, "xp_earned": earned, "finished": finished,
            "attempts_left": 0 if finished else game.MAX_QUIZ_ATTEMPTS - attempt,
            "answer_index": story["answer_index"] if finished else None,
            "evidence": story["evidence"] if finished else None,
            "new_rewards": self._new_rewards(user_id, before),
        }

    # ---- pilot study: a blind comparison of For You with newest-first ------------------------

    def pilot_lists(self, user_id: str) -> dict:
        """Six personalised picks and the six newest stories of the latest edition, as two id lists.

        Unlike the daily picks, this uses everything known about the reader right now."""
        dates = self.storage.edition_dates()
        if not dates:
            raise ReaderError("no edition yet")
        user = self.storage.user(user_id)
        read, liked = self.storage.read_ids(user_id), self.storage.liked_ids(user_id)
        stories = [s for s in self.storage.stories_for(dates[-1]) if not s["is_event"]]
        candidates = [ranker.Candidate(s["id"], s["vector"], s["published_at"]) for s in stories]
        profile = ranker.build_profile(
            liked=self.storage.vectors(liked), read=self.storage.vectors(read - liked),
            interests=[self.category_vectors[c] for c in user["interests"]])
        return {"date": dates[-1], "for_you": ranker.rank_for_you(candidates, profile),
                "newest": ranker.newest_first(candidates), "has_profile": profile is not None,
                "stories": {s["id"]: s for s in stories}}

    def pilot_challenge(self, user_id: str) -> list[dict]:
        """Three stories with a quiz from three different categories, for the timed task.

        Stories the reader has not finished come first, so the task is always doable."""
        dates = self.storage.edition_dates()
        if not dates:
            return []
        # Quizzes exist only for open-licence sources, so one edition may not have three
        # categories with a quiz. The last few editions are used, newest first.
        view = [s for day in reversed(dates[-4:]) for s in self.edition_view(user_id, day)["stories"]]
        with_quiz = [s for s in view if s["quiz"]]
        with_quiz.sort(key=lambda s: (s["quiz"]["finished"], s["read"]))      # untouched stories first (stable: newest first)
        chosen, used = [], set()
        for story in with_quiz:
            if story["category"] not in used and len(chosen) < 3:
                chosen.append(story)
                used.add(story["category"])
        for story in with_quiz:                 # fewer than three categories have a quiz: fill up anyway
            if story not in chosen and len(chosen) < 3:
                chosen.append(story)
        return chosen

    def pilot_form(self, user_id: str) -> dict:
        """The two lists merged and shuffled, so the reader cannot tell which list a story came from."""
        lists = self.pilot_lists(user_id)
        ids = sorted(set(lists["for_you"]) | set(lists["newest"]))
        random.Random(user_id).shuffle(ids)                      # the same order every time for one reader
        # Remember exactly which two lists were shown, so the answers are scored against
        # them even though reading during the timed task changes the reader's profile.
        earlier = self.storage.user(user_id).get("pilot") or {}
        self.storage.update_user(user_id, pilot={**earlier, "shown": {
            "date": lists["date"], "for_you": lists["for_you"], "newest": lists["newest"]}})
        return {"date": lists["date"], "has_profile": lists["has_profile"],
                "challenge": self.pilot_challenge(user_id), "stories": [
            {"id": i, "title": lists["stories"][i]["title"], "brief": lists["stories"][i]["brief"],
             "category": lists["stories"][i]["category"], "source": lists["stories"][i]["source_name"]} for i in ids]}

    def save_pilot(self, user_id: str, ratings: dict[str, bool], answers: dict[str, int],
                   task_seconds: int | None = None, task_stories: list[str] | None = None) -> dict:
        """Store one reader's ratings with the two lists they were drawn from."""
        lists = (self.storage.user(user_id).get("pilot") or {}).get("shown") or self.pilot_lists(user_id)
        shown = set(lists["for_you"]) | set(lists["newest"])
        if set(ratings) != shown:
            raise ReaderError("please rate every story in the list")
        categories = {i: (self.storage.story(i) or {}).get("category") for i in task_stories or []}
        result = {
            "date": lists["date"], "for_you": lists["for_you"], "newest": lists["newest"],
            "ratings": ratings, "answers": answers,
            "task_seconds": task_seconds, "task_stories": task_stories or [],
            "task_categories": sorted({c for c in categories.values() if c}),
            "useful_for_you": sum(ratings[i] for i in lists["for_you"]),
            "useful_newest": sum(ratings[i] for i in lists["newest"]),
        }
        self.storage.update_user(user_id, pilot=result)
        return {"saved": True}

    def _story(self, story_id: str) -> dict:
        story = self.storage.story(story_id)
        if story is None:
            raise ReaderError("unknown story")
        return story
