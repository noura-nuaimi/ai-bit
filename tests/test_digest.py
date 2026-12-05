"""The morning email: what it contains, who gets it, and that it can never break an edition."""
from aibit.db import Storage
from aibit.digest import build_digest, send_digest, top_stories
from conftest import make_settings


def story(n, category, origin="model", is_event=False, question="Q?"):
    return {"id": str(n), "title": f"Story {n}", "category": category, "brief_origin": origin,
            "is_event": is_event, "source_name": "Open Lab", "question": question}


STORIES = [story(1, "research", "publisher", question=None), story(2, "research"), story(3, "tools"),
           story(4, "events", is_event=True, question=None), story(5, "global"), story(6, "trends")]


def mail_settings(tmp_path):
    return make_settings(tmp_path, mode="hosted", smtp_user="bit@example.org", smtp_password="x",
                         app_url="https://aibit.example.org")


def test_top_stories_are_three_news_items_from_different_categories():
    top = top_stories(STORIES)
    assert [s["id"] for s in top] == ["2", "3", "5"]          # summaries first, no event, no repeat category


def test_email_follows_the_design_and_sends_no_article_text(tmp_path):
    reader = {"name": "Noura Alnuaimi", "email": "noura@example.org", "streak": 4, "xp": 1200}
    message = build_digest("2026-12-05", STORIES, reader, mail_settings(tmp_path))
    text = message.get_body(("plain",)).get_content()
    assert message["Subject"] == "☀️ Your AIbit is ready — Saturday, 5 Dec 2026"
    assert message["To"] == "noura@example.org"
    assert "Story 2" in text and "https://aibit.example.org" in text
    assert "Good morning, Noura!" in text and "Toddler" in text
    assert "/bit-2.png" in message.get_body(("html",)).get_content()       # the picture matches the reader's stage
    assert "6 stories · 5 categories · 4 quizzes ready · Your streak: 4 days" in text


def test_only_readers_with_an_address_who_want_it_are_emailed(tmp_path):
    storage = Storage(":memory:")
    for uid, email, wants in (("a", "a@example.org", True), ("b", "b@example.org", False), ("c", None, True)):
        storage.user(uid)
        storage.update_user(uid, email=email, email_digest=wants)
    assert [r["email"] for r in storage.digest_readers()] == ["a@example.org"]


def test_nothing_is_sent_without_mail_settings_and_failures_do_not_raise(tmp_path):
    storage = Storage(":memory:")
    assert send_digest("2026-12-05", storage, make_settings(tmp_path))["sent"] == 0

    class Fake:
        def stories_for(self, date): return STORIES
        def digest_readers(self): return [{"name": "N", "email": "n@example.org", "streak": 1}]

    sent = []
    assert send_digest("2026-12-05", Fake(), mail_settings(tmp_path), send=lambda m, s: sent.extend(m))["sent"] == 1
    assert len(sent) == 1

    def broken(messages, settings):
        raise OSError("mail server down")
    assert send_digest("2026-12-05", Fake(), mail_settings(tmp_path), send=broken)["note"].startswith("email failed")
