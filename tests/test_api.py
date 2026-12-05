"""The HTTP layer, called the way the web page calls it."""
import pytest
from fastapi.testclient import TestClient

from aibit.api import create_app
from aibit.pipeline import build_edition
from conftest import GOOD_ANSWER, NOW, RSS, make_source


@pytest.fixture
def client(storage, embedder, settings):
    sources = [make_source()]
    build_edition(NOW, settings, storage, embedder, sources,
                  fetch=lambda url: RSS, call=lambda prompt, s: GOOD_ANSWER)
    return TestClient(create_app(settings, storage, embedder, sources, clock=lambda: NOW))


def test_edition_endpoint_returns_stories_progress_and_dates(client):
    data = client.get("/api/edition").json()
    assert data["date"] == "2026-12-04" and len(data["stories"]) == 2
    assert data["progress"]["xp"] == 5 and data["dates"] == ["2026-12-04"]
    assert "vector" not in data["stories"][0]
    assert data["stories"][0]["quiz"]["answer_index"] is None


def test_read_then_quiz_flow(client):
    story = client.get("/api/edition").json()["stories"][0]
    read = client.post(f"/api/stories/{story['id']}/read").json()
    assert read["xp_earned"] == story["xp"]
    answer = client.post(f"/api/stories/{story['id']}/quiz", json={"choice": 2}).json()
    assert answer["correct"] and answer["progress"]["xp"] == 5 + story["xp"] + 5


def test_bad_requests_return_400(client):
    story = client.get("/api/edition").json()["stories"][0]
    assert client.post(f"/api/stories/{story['id']}/quiz", json={"choice": 2}).status_code == 400
    assert client.post("/api/stories/nope/read").status_code == 400
    assert client.put("/api/profile", json={"interests": ["sports"]}).status_code == 400


def test_like_and_profile(client):
    story = client.get("/api/edition").json()["stories"][0]
    assert client.post(f"/api/stories/{story['id']}/like", json={"liked": True}).json() == {"liked": True}
    liked = [s for s in client.get("/api/edition").json()["stories"] if s["liked"]]
    assert [s["id"] for s in liked] == [story["id"]]
    assert client.put("/api/profile", json={"name": "Noura", "interests": ["research"]}).json()["name"] == "Noura"


def test_status_lists_sources_with_permissions(client):
    status = client.get("/api/status").json()
    assert status["edition_exists"] and status["sources"][0]["allow_summary"] is True
    assert status["sources"][0]["reuse_evidence"].startswith("https://")


def test_past_date_can_be_requested(client):
    data = client.get("/api/edition", params={"date": "2026-12-01"}).json()
    assert data["exists"] is False and data["stories"] == []


def test_app_starts_with_the_daily_scheduler(storage, embedder, settings):
    app = create_app(settings, storage, embedder, [make_source()], clock=lambda: NOW.replace(hour=0),
                     run_scheduler=True)                       # 04:00 in Dubai: nothing is due yet
    assert TestClient(app).get("/api/config").json()["mode"] == "local"


def test_reads_likes_and_quiz_answers_survive_a_restart(tmp_path, embedder, settings):
    """Everything the reader does is stored: a new server on the same database shows it all."""
    from aibit.db import Storage
    sources = [make_source()]
    path = tmp_path / "saved.sqlite3"

    first = Storage(path)
    build_edition(NOW, settings, first, embedder, sources, fetch=lambda url: RSS, call=lambda prompt, s: GOOD_ANSWER)
    client = TestClient(create_app(settings, first, embedder, sources, clock=lambda: NOW))
    story = client.get("/api/edition").json()["stories"][0]
    assert client.post(f"/api/stories/{story['id']}/read").json()["xp_earned"] > 0
    assert client.post(f"/api/stories/{story['id']}/like", json={"liked": True}).json()["liked"] is True
    client.post(f"/api/stories/{story['id']}/quiz", json={"choice": 0})
    client.put("/api/profile", json={"interests": ["tools", "global"], "name": "Noura"})
    before = client.get("/api/edition").json()

    restarted = TestClient(create_app(settings, Storage(path), embedder, sources, clock=lambda: NOW))
    after = restarted.get("/api/edition").json()
    saved = next(s for s in after["stories"] if s["id"] == story["id"])
    assert saved["read"] and saved["liked"] and saved["quiz"]["attempts_used"] == 1
    assert after["progress"]["xp"] == before["progress"]["xp"] > 5
    assert after["progress"]["interests"] == ["global", "tools"] and after["progress"]["name"] == "Noura"
    assert restarted.post(f"/api/stories/{story['id']}/read").json()["xp_earned"] == 0     # no XP twice


def test_rewards_endpoint_unlocks_first_read(client):
    story = client.get("/api/edition").json()["stories"][0]
    locked = {r["id"]: r["unlocked"] for r in client.get("/api/rewards").json()}
    client.post(f"/api/stories/{story['id']}/read")
    unlocked = {r["id"]: r["unlocked"] for r in client.get("/api/rewards").json()}
    assert locked["first_read"] is False and unlocked["first_read"] is True and unlocked["master"] is False


def test_owner_can_rebuild_a_past_day_with_only_that_days_news(storage, embedder, settings):
    """An edition built for an earlier date must not contain anything published after it."""
    feed = RSS.replace(b"Fri, 04 Dec 2026 06:00:00 +0000", b"Mon, 30 Nov 2026 01:00:00 +0000", 1)
    sources = [make_source()]
    app = create_app(settings, storage, embedder, sources, clock=lambda: NOW)
    import aibit.api as api_module
    original = api_module.build_edition
    api_module.build_edition = lambda *a, **k: original(*a, fetch=lambda url: feed, call=lambda p, s: GOOD_ANSWER, **k)
    try:
        client = TestClient(app)
        assert client.post("/api/admin/delete-editions").json() == {"deleted": True}
        report = client.post("/api/admin/build?date=2026-11-30").json()
    finally:
        api_module.build_edition = original
    assert report["date"] == "2026-11-30" and report["stories"] == 1      # the 4 December story is not included
    assert all(s["published_at"] <= "2026-11-30T02:00" for s in storage.stories_for("2026-11-30"))


def hosted_client(storage, embedder, tmp_path, signed_in_as: str):
    from conftest import make_settings
    hosted = make_settings(tmp_path, mode="hosted", admin_emails=("owner@example.org",), cron_token="secret")
    build_edition(NOW, hosted, storage, embedder, [make_source()], fetch=lambda url: RSS, call=lambda p, s: GOOD_ANSWER)
    return TestClient(create_app(hosted, storage, embedder, [make_source()], clock=lambda: NOW,
                                 current_user=lambda: signed_in_as))


def test_admin_page_is_only_for_the_owner_and_shows_what_readers_did(storage, embedder, tmp_path):
    for uid, email in (("owner", "owner@example.org"), ("friend", "friend@example.org")):
        storage.user(uid, name=uid.title())
        storage.update_user(uid, email=email)
    friend = hosted_client(storage, embedder, tmp_path, "friend")
    story = friend.get("/api/edition").json()["stories"][0]
    friend.post(f"/api/stories/{story['id']}/read")
    assert friend.get("/api/edition").json()["progress"]["is_admin"] is False
    assert friend.get("/api/admin/overview").status_code == 403
    assert friend.put("/api/admin/prompt", json={"prompt": "x {title} {text}"}).status_code == 403

    from conftest import make_settings
    hosted = make_settings(tmp_path, mode="hosted", admin_emails=("owner@example.org",), cron_token="secret")
    owner = TestClient(create_app(hosted, storage, embedder, [make_source()], clock=lambda: NOW, current_user=lambda: "owner"))
    assert owner.get("/api/edition").json()["progress"]["is_admin"] is True
    overview = owner.get("/api/admin/overview").json()
    row = next(r for r in overview["readers"] if r["email"] == "friend@example.org")
    assert row["stories_read"] == 1 and row["stage"] == "Baby" and row["last_action"]
    assert overview["prompt_version"] == "summary_quiz_v2"


def test_owner_can_change_the_prompt_and_go_back_to_the_file(storage, embedder, tmp_path):
    from aibit import generator
    from conftest import make_settings
    storage.user("owner"); storage.update_user("owner", email="owner@example.org")
    hosted = make_settings(tmp_path, mode="hosted", admin_emails=("owner@example.org",))
    owner = TestClient(create_app(hosted, storage, embedder, [make_source()], clock=lambda: NOW, current_user=lambda: "owner"))
    try:
        assert owner.put("/api/admin/prompt", json={"prompt": "no placeholders"}).status_code == 400
        changed = owner.put("/api/admin/prompt", json={"prompt": "Summarise {title}: {text}"}).json()
        assert changed["prompt_version"] == "edited on the admin page"
        assert generator.fill_prompt("T", "S") == "Summarise T: S" and storage.get_setting("prompt")
        assert owner.put("/api/admin/prompt", json={"prompt": None}).json()["prompt_version"] == "summary_quiz_v2"
        assert storage.get_setting("prompt") is None and "Source text" in generator.load_prompt()
    finally:
        generator.set_prompt_override(None)


def test_local_version_has_no_admin(client):
    assert client.get("/api/edition").json()["progress"]["is_admin"] is False
    assert client.get("/api/admin/overview").status_code == 403
