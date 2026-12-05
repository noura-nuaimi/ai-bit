"""The hosted storage (Firestore) must behave exactly like the local one (SQLite).

The same reader journey runs against both and the results are compared.
"""
from datetime import timedelta

import pytest

pytest.importorskip("google.cloud.firestore")
from google.cloud import firestore

from aibit.db import Storage
from aibit.firestore_db import FirestoreStorage
from aibit.pipeline import build_edition
from aibit.service import ReaderService
from conftest import GOOD_ANSWER, NOW, RSS, make_source
from fake_firestore import FakeFirestore

TODAY = NOW.date().isoformat() if NOW.hour >= 2 else None


def journey(storage, embedder, settings):
    """Build an edition, then read, like, answer and set interests as one reader."""
    report = build_edition(NOW, settings, storage, embedder, [make_source()],
                           fetch=lambda url: RSS, call=lambda prompt, s: GOOD_ANSWER)
    day = report["date"]
    reader = ReaderService(storage, embedder)
    reader.open_app("u", day)
    stories = sorted(storage.stories_for(day), key=lambda s: s["id"])
    first, second = stories[0], stories[1]
    reader.read_story("u", first["id"], day)
    reader.read_story("u", first["id"], day)                  # the second read must not pay again
    reader.like_story("u", second["id"], True)
    reader.answer_quiz("u", first["id"], first["answer_index"], day)
    reader.set_profile("u", "Noura", ["tools", "global"], email_digest=False)
    storage.update_user("u", email="noura@example.org")
    view = reader.edition_view("u", day)
    return {
        "progress": {k: v for k, v in reader.progress("u", day).items()},
        "stories": sorted((s["id"], s["read"], s["liked"], bool(s["quiz"] and s["quiz"]["solved"])) for s in view["stories"]),
        "dates": storage.edition_dates(), "for_you": sorted(view["for_you"]),
        "rewards": [r["id"] for r in reader.rewards("u") if r["unlocked"]],
        "digest": storage.digest_readers(), "exists": storage.edition_exists(day),
        "known": len(storage.known_story_ids()),
        "admin": [(r["name"], r["stories_read"], r["quizzes_solved"], r["likes"], r["stage"]) for r in reader.admin_overview()],
        "setting": (storage.set_setting("prompt", "p {title} {text}"), storage.get_setting("prompt"),
                    storage.set_setting("prompt", None), storage.get_setting("prompt")),
    }


def test_firestore_storage_matches_sqlite(embedder, settings, monkeypatch):
    monkeypatch.setattr(firestore, "transactional", lambda function: function)
    local = journey(Storage(":memory:"), embedder, settings)
    hosted = journey(FirestoreStorage(FakeFirestore()), embedder, settings)
    assert hosted == local
    assert local["progress"]["xp"] > 5 and local["progress"]["interests"] == ["global", "tools"]
    assert local["digest"] == []                 # the reader switched the email off


def test_firestore_storage_shows_a_new_edition_after_it_is_saved(embedder, settings, monkeypatch):
    """The in-memory copies must never hide an edition that is created later."""
    monkeypatch.setattr(firestore, "transactional", lambda function: function)
    storage = FirestoreStorage(FakeFirestore())
    tomorrow = (NOW + timedelta(days=1))
    assert not storage.edition_exists(tomorrow.date().isoformat()) and storage.edition_dates() == []
    build_edition(tomorrow, settings, storage, embedder, [make_source()],
                  fetch=lambda url: RSS, call=lambda prompt, s: GOOD_ANSWER)
    assert storage.edition_dates() != [] and storage.stories_for(storage.edition_dates()[0])
