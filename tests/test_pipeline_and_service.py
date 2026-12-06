"""The daily job and the reader's actions, run against an in-memory database."""
from datetime import timedelta

import pytest

from aibit.pipeline import build_edition, edition_date, edition_is_due
from aibit.service import ReaderError, ReaderService
from conftest import GOOD_ANSWER, LONG_TEXT, NOW, RSS, make_settings, make_source

TODAY = "2026-12-04"


def build(storage, embedder, settings, sources=None, answer=GOOD_ANSWER, now=NOW, calls=None):
    def call(prompt, _settings):
        if calls is not None:
            calls.append(prompt)
        return answer
    return build_edition(now, settings, storage, embedder, sources or [make_source()],
                         fetch=lambda url: RSS, call=call)


def test_edition_date_and_due_time_use_dubai_time(settings):
    late_evening_utc = NOW.replace(hour=21)                     # 01:00 next day in Dubai
    assert edition_date(late_evening_utc, settings) == "2026-12-05"
    assert not edition_is_due(late_evening_utc, settings)       # before 06:00 local
    assert edition_is_due(NOW, settings)                        # 12:00 local


def test_edition_is_built_once_per_day(storage, embedder, settings):
    calls = []
    first = build(storage, embedder, settings, calls=calls)
    second = build(storage, embedder, settings, calls=calls)
    assert first["created"] and first["stories"] == 2
    assert not second["created"] and len(calls) == 2            # the model was not called again


def test_next_day_does_not_repeat_yesterdays_stories(storage, embedder, settings):
    build(storage, embedder, settings)
    tomorrow = build(storage, embedder, settings, now=NOW + timedelta(days=1))
    assert tomorrow["created"] and tomorrow["stories"] == 0
    assert storage.edition_dates() == ["2026-12-04", "2026-12-05"]


def test_open_source_gets_model_summary_and_quiz(storage, embedder, settings):
    build(storage, embedder, settings)
    story = storage.stories_for(TODAY)[0]
    assert story["brief_origin"] == "model" and story["question"] and story["answer_index"] == 2


def test_display_only_source_is_never_sent_to_the_model(storage, embedder, settings):
    calls = []
    source = make_source(allow_summary=False, allow_quiz=False, allow_external_model=False)
    build(storage, embedder, settings, [source], calls=calls)
    story = storage.stories_for(TODAY)[0]
    assert calls == []
    assert story["brief_origin"] == "publisher" and story["question"] is None


def test_link_only_source_shows_no_publisher_text(storage, embedder, settings):
    source = make_source(allow_excerpt=False, allow_summary=False, allow_quiz=False,
                         allow_external_model=False)
    build(storage, embedder, settings, [source])
    story = storage.stories_for(TODAY)[0]
    assert story["brief"] == "" and story["brief_origin"] == "link-only"


def test_restricted_source_shows_a_short_excerpt_and_no_model_text(storage, embedder, settings):
    calls = []
    source = make_source(excerpt_words=30, allow_summary=False, allow_quiz=False, allow_external_model=False)
    build(storage, embedder, settings, [source], calls=calls)
    story = storage.stories_for(TODAY)[0]
    assert calls == [] and story["brief_origin"] == "publisher"
    # Whole sentences only, within the limit: two of the three sentences fit in 30 words.
    assert len(story["brief"].split()) <= 30 and story["brief"].endswith("three benchmarks.")


def test_excerpt_keeps_whole_sentences_and_only_cuts_an_overlong_first_sentence():
    from aibit.pipeline import _excerpt
    assert _excerpt("One short line.", 30) == "One short line."
    assert _excerpt("First sentence here. Second sentence follows. Third one too.", 6) == "First sentence here. Second sentence follows."
    assert _excerpt("A single sentence that keeps going far beyond the small limit", 5) == "A single sentence that keeps…"


def test_local_only_source_is_blocked_when_the_provider_is_external(storage, embedder, tmp_path):
    calls = []
    openai_settings = make_settings(tmp_path, llm_provider="openai", openai_api_key="test")
    build(storage, embedder, openai_settings, [make_source(allow_external_model=False)], calls=calls)
    assert calls == [] and storage.stories_for(TODAY)[0]["brief_origin"] == "publisher"


def test_model_failure_falls_back_to_the_publisher_excerpt(storage, embedder, settings):
    def broken(prompt, _settings):
        raise ConnectionError("Ollama is not running")
    build_edition(NOW, settings, storage, embedder, [make_source()], fetch=lambda url: RSS, call=broken)
    story = storage.stories_for(TODAY)[0]
    assert story["brief_origin"] == "publisher" and "model error" in story["quiz_withheld_reason"]


def test_fixed_category_overrides_the_classifier(storage, embedder, settings):
    build(storage, embedder, settings, [make_source(fixed_category="arabworld")])
    assert {s["category"] for s in storage.stories_for(TODAY)} == {"arabworld"}


@pytest.fixture
def reader(storage, embedder, settings):
    build(storage, embedder, settings)
    return ReaderService(storage, embedder)


def first_story(reader):
    return reader.storage.stories_for(TODAY)[0]


def test_daily_visit_bonus_is_given_once(reader):
    reader.open_app("u", TODAY)
    reader.open_app("u", TODAY)
    assert reader.progress("u", TODAY)["xp"] == 5
    assert reader.progress("u", TODAY)["streak"] == 1


def test_missed_days_are_deducted_and_logged(reader):
    reader.open_app("u", "2026-12-01")
    reader.storage.add_xp("u", "2026-12-01", 100, "test")
    result = reader.open_app("u", TODAY)                        # 2 and 3 December missed
    assert result["missed_days"] == 2
    assert reader.progress("u", TODAY)["xp"] == 5 + 100 - 20 + 5
    assert {"day": TODAY, "delta": -20, "reason": "missed 2 day(s)"} in reader.storage.xp_log("u")


def test_reading_earns_xp_once(reader):
    story = first_story(reader)
    assert reader.read_story("u", story["id"], TODAY)["xp_earned"] > 0
    assert reader.read_story("u", story["id"], TODAY)["xp_earned"] == 0


def test_quiz_needs_a_read_and_allows_two_attempts(reader):
    story = first_story(reader)
    with pytest.raises(ReaderError):
        reader.answer_quiz("u", story["id"], 2, TODAY)
    reader.read_story("u", story["id"], TODAY)
    wrong = reader.answer_quiz("u", story["id"], 0, TODAY)
    assert not wrong["correct"] and wrong["attempts_left"] == 1 and wrong["answer_index"] is None
    right = reader.answer_quiz("u", story["id"], 2, TODAY)
    assert right["correct"] and right["xp_earned"] == 3 and right["evidence"]
    with pytest.raises(ReaderError):
        reader.answer_quiz("u", story["id"], 2, TODAY)          # XP cannot be earned twice


def test_first_try_earns_full_quiz_xp(reader):
    story = first_story(reader)
    reader.read_story("u", story["id"], TODAY)
    assert reader.answer_quiz("u", story["id"], 2, TODAY)["xp_earned"] == 5


def test_edition_view_hides_the_answer_until_the_quiz_is_finished(reader):
    story = first_story(reader)
    quiz = next(s for s in reader.edition_view("u", TODAY)["stories"] if s["id"] == story["id"])["quiz"]
    assert quiz["answer_index"] is None and quiz["evidence"] is None
    reader.read_story("u", story["id"], TODAY)
    reader.answer_quiz("u", story["id"], 2, TODAY)
    quiz = next(s for s in reader.edition_view("u", TODAY)["stories"] if s["id"] == story["id"])["quiz"]
    assert quiz["answer_index"] == 2 and quiz["solved"]


def test_for_you_is_chosen_once_a_day_and_then_kept(reader):
    """Reading or liking during the day must not reshuffle today's picks."""
    picks = reader.for_you("u", TODAY)
    assert picks
    reader.read_story("u", picks[0], TODAY)
    reader.like_story("u", picks[-1], True)
    reader.set_profile("u", None, ["tools"])
    assert reader.for_you("u", TODAY) == picks                 # the read story stays in the list


def test_no_more_than_the_daily_cap_can_be_earned(reader):
    from aibit import game
    reader.open_app("u", TODAY)
    reader.storage.add_xp("u", TODAY, game.XP_DAILY_CAP - 6, "test")          # one XP short of the cap
    story = first_story(reader)
    assert reader.read_story("u", story["id"], TODAY)["xp_earned"] == 1      # only 1 XP is left today
    assert reader.answer_quiz("u", story["id"], 2, TODAY)["xp_earned"] == 0
    assert reader.progress("u", TODAY)["xp"] == game.XP_DAILY_CAP


def test_the_first_read_reports_a_new_reward_once(reader):
    story = first_story(reader)
    first = reader.read_story("u", story["id"], TODAY)
    assert [r["id"] for r in first["new_rewards"]] == ["first_read"]
    assert reader.read_story("u", story["id"], TODAY)["new_rewards"] == []


def test_pilot_form_mixes_both_lists_blind_and_scores_them(reader):
    form = reader.pilot_form("u")
    lists = reader.pilot_lists("u")
    shown = [s["id"] for s in form["stories"]]
    assert sorted(shown) == sorted(set(lists["for_you"]) | set(lists["newest"]))
    assert reader.pilot_form("u")["stories"] == form["stories"]            # the same order every time
    with pytest.raises(ReaderError):
        reader.save_pilot("u", {shown[0]: True}, {})                       # every story must be rated
    reader.save_pilot("u", {i: i in lists["for_you"] for i in shown}, {"easy": 5})
    saved = reader.storage.user("u")["pilot"]
    assert saved["useful_for_you"] == len(lists["for_you"]) and saved["answers"] == {"easy": 5}


def test_progress_is_kept_per_reader(reader):
    story = first_story(reader)
    reader.read_story("phone-and-mac-user", story["id"], TODAY)
    view_same = reader.edition_view("phone-and-mac-user", TODAY)
    view_other = reader.edition_view("someone-else", TODAY)
    assert next(s for s in view_same["stories"] if s["id"] == story["id"])["read"]
    assert not next(s for s in view_other["stories"] if s["id"] == story["id"])["read"]


def test_profile_validation(reader):
    reader.set_profile("u", "Noura", ["research", "arabworld"])
    assert reader.progress("u", TODAY)["interests"] == ["arabworld", "research"]
    with pytest.raises(ReaderError):
        reader.set_profile("u", None, ["sports"])
    with pytest.raises(ReaderError):
        reader.set_profile("u", "   ", None)


def test_unknown_story_is_rejected(reader):
    with pytest.raises(ReaderError):
        reader.read_story("u", "missing", TODAY)


def many_items_feed(count):
    items = "".join(
        f"<item><title>AI story number {i}</title><link>https://example.org/s{i}</link>"
        f"<pubDate>Fri, 04 Dec 2026 0{i % 8}:00:00 +0000</pubDate>"
        f"<description>Artificial intelligence update {i}. {LONG_TEXT}</description></item>"
        for i in range(count))
    return f'<rss version="2.0"><channel>{items}</channel></rss>'.encode()


def test_each_category_holds_at_most_five_stories_and_mixes_sources(storage, embedder, settings):
    settings.max_per_source = 8
    rich = make_source(id="rich", fixed_category="research", endpoint="https://example.org/rich")
    plain = make_source(id="plain", fixed_category="research", endpoint="https://example.org/plain",
                        allow_summary=False, allow_quiz=False, allow_external_model=False)
    feeds = {"https://example.org/rich": many_items_feed(8),
             "https://example.org/plain": many_items_feed(8).replace(b"/s", b"/p")}
    calls = []
    report = build_edition(NOW, settings, storage, embedder, [rich, plain],
                           fetch=lambda url: feeds[url], call=lambda p, s: calls.append(p) or GOOD_ANSWER)
    stories = storage.stories_for(TODAY)
    assert report["candidates"] == 16 and len(stories) == 5
    by_source = [s["source_id"] for s in stories]
    assert by_source.count("rich") == 3 and by_source.count("plain") == 2     # two each, then the richest
    assert len(calls) == 3                                                    # the model ran only for chosen stories


def test_stories_left_out_today_can_appear_tomorrow(storage, embedder, settings):
    settings.max_per_source = 8
    source = make_source(fixed_category="research")
    build_edition(NOW, settings, storage, embedder, [source], fetch=lambda url: many_items_feed(8),
                  call=lambda p, s: GOOD_ANSWER)
    tomorrow = build_edition(NOW + timedelta(days=1), settings, storage, embedder, [source],
                             fetch=lambda url: many_items_feed(8), call=lambda p, s: GOOD_ANSWER)
    assert tomorrow["stories"] == 3


def test_events_are_sorted_by_closest_date_and_uae_ones_carry_the_flag(settings):
    from datetime import timedelta
    from aibit.collector import Item
    from aibit.pipeline import choose_for_edition, make_story
    source = make_source(id="cal", fixed_category="events", allow_summary=False, allow_quiz=False)
    abroad = Item("cal", "Conf A", "https://example.org/a", NOW + timedelta(days=5), "A.", True, "Vienna, Austria")
    local = Item("cal", "Conf B", "https://example.org/b", NOW + timedelta(days=50), "B.", True, "Abu Dhabi, UAE")
    chosen = choose_for_edition([(abroad, source, "events", False, None), (local, source, "events", False, None)], 5)
    assert [c[0].title for c in chosen] == ["Conf A", "Conf B"]
    story = make_story(local, source, "events", False, None, settings, None)
    assert story["in_uae"] and story["place"] == "Abu Dhabi, UAE"


def test_a_story_is_never_shown_on_two_days(storage, embedder, settings):
    """Unique titles: a later edition shows only its own stories, even in a category that got nothing new."""
    from datetime import timedelta
    build(storage, embedder, settings, [make_source(fixed_category="global")])
    tomorrow = NOW + timedelta(days=1)
    other = make_source(id="other", endpoint="https://example.org/other", fixed_category="tools")
    feed = RSS.replace(b"example.org/", b"example.org/next-")           # new links, so they count as new stories
    build_edition(tomorrow, settings, storage, embedder, [other], fetch=lambda url: feed, call=lambda p, s: GOOD_ANSWER)
    reader = ReaderService(storage, embedder)
    first = {s["id"] for s in reader.edition_view("u", TODAY)["stories"]}
    second = reader.edition_view("u", tomorrow.date().isoformat())["stories"]
    assert {s["category"] for s in second} == {"tools"}
    assert first.isdisjoint({s["id"] for s in second})


def test_the_language_model_is_not_loaded_just_to_open_the_app(storage, settings):
    class NeverUsed:
        def embed(self, texts):
            raise AssertionError("opening the app must not need the model")
    reader = ReaderService(storage, NeverUsed())
    reader.open_app("u", TODAY)
    assert reader.for_you("u", TODAY) == []          # no interests chosen, so no vectors are needed


def test_the_daily_cap_belongs_to_the_storys_own_edition(storage, embedder, settings):
    """Catching up on yesterday's stories uses yesterday's allowance, not today's."""
    from datetime import timedelta
    from aibit import game
    build(storage, embedder, settings)                                    # the edition of TODAY
    tomorrow = (NOW + timedelta(days=1)).date().isoformat()
    reader = ReaderService(storage, embedder)
    reader.open_app("u", tomorrow)
    reader.storage.add_xp("u", tomorrow, game.XP_DAILY_CAP, "test")         # tomorrow's allowance is used up
    story = first_story(reader)                                            # a story from TODAY's edition
    assert reader.read_story("u", story["id"], tomorrow)["xp_earned"] > 0


def test_calendar_counts_read_stories_per_edition(reader):
    story = first_story(reader)
    reader.read_story("u", story["id"], TODAY)
    day = reader.edition_view("u", TODAY)["calendar"][0]
    assert day["date"] == TODAY and day["read"] == 1 and day["stories"] >= 1


def test_owner_can_put_every_reader_on_the_same_xp(reader):
    reader.open_app("a", TODAY)
    reader.storage.add_xp("b", TODAY, 0, "x"); reader.storage.user("b")
    reader.storage.add_xp("a", TODAY, 900, "old rules")
    assert reader.set_everyone_xp(200, TODAY) == 2
    assert reader.progress("a", TODAY)["xp"] == 200 and reader.progress("b", TODAY)["xp"] == 200


def test_picks_are_chosen_again_when_an_edition_was_rebuilt(reader):
    """Picks saved for stories that no longer exist must not leave For You empty."""
    reader.storage.user("u")
    reader.storage.update_user("u", picks={TODAY: ["gone-1", "gone-2"]})
    picks = reader.for_you("u", TODAY)
    assert picks and "gone-1" not in picks
    assert reader.for_you("u", TODAY) == picks


def test_pilot_challenge_offers_quiz_stories_from_different_categories(storage, embedder, settings):
    sources = [make_source(id=c, endpoint=f"https://example.org/{c}", fixed_category=c) for c in ("research", "global", "tools")]
    feeds = {s.endpoint: RSS.replace(b"example.org/", f"example.org/{s.id}-".encode()) for s in sources}
    build_edition(NOW, settings, storage, embedder, sources, fetch=lambda url: feeds[url], call=lambda p, s: GOOD_ANSWER)
    reader = ReaderService(storage, embedder)
    challenge = reader.pilot_challenge("u")
    assert len(challenge) == 3 and len({s["category"] for s in challenge}) == 3
    assert all(s["quiz"] and s["quiz"]["answer_index"] is None for s in challenge)       # the answer is not sent
    form = reader.pilot_form("u")
    reader.save_pilot("u", {s["id"]: True for s in form["stories"]}, {"easy": 5}, task_seconds=142,
                      task_stories=[s["id"] for s in challenge])
    saved = reader.storage.user("u")["pilot"]
    assert saved["task_seconds"] == 142 and len(saved["task_categories"]) == 3


def test_pilot_answers_are_scored_against_the_lists_that_were_shown(reader):
    """Reading during the timed task changes the profile; the saved lists must not change with it."""
    reader.set_profile("u", None, ["research"])
    form = reader.pilot_form("u")
    shown = [s["id"] for s in form["stories"]]
    for story in reader.storage.stories_for(TODAY)[:2]:
        reader.read_story("u", story["id"], TODAY)                     # the profile is different now
    assert reader.progress("u", TODAY)["pilot_done"] is False
    reader.save_pilot("u", {i: True for i in shown}, {"easy": 4}, task_seconds=90, task_stories=shown[:1])
    assert reader.progress("u", TODAY)["pilot_done"] is True
    assert reader.storage.user("u")["pilot"]["task_categories"]


def test_a_thin_category_is_spread_over_several_days_and_never_repeats(settings):
    """Six waiting stories are not all used on day one: each day takes a third of what is left."""
    from datetime import timedelta
    from aibit.collector import Item
    from aibit.pipeline import choose_for_edition
    source = make_source(id="gov", fixed_category="trends")
    waiting = [(Item("gov", f"Story {n}", f"https://example.org/{n}", NOW - timedelta(hours=n), "AI"), source, "trends", False, None)
               for n in range(6)]
    shown_per_day = []
    for _ in range(4):
        today = choose_for_edition(waiting, 5, spread_days=3)
        shown_per_day.append(len(today))
        waiting = [c for c in waiting if c not in today]                # a story is used once
    assert shown_per_day == [2, 2, 1, 1]                               # no day is empty while stories are waiting
    busy = [(Item("s", f"T{n}", f"https://example.org/b{n}", NOW, "AI"), make_source(id=f"s{n}"), "tools", False, None) for n in range(30)]
    assert len(choose_for_edition(busy, 5, spread_days=3)) == 5       # a busy category still shows five


def test_global_news_is_spread_thinner_because_its_sources_publish_rarely():
    from datetime import timedelta
    from aibit.collector import Item
    from aibit.pipeline import choose_for_edition
    source = make_source(id="gov", fixed_category="global")
    waiting = [(Item("gov", f"Story {n}", f"https://example.org/{n}", NOW - timedelta(hours=n), "AI"), source, "global", False, None)
               for n in range(6)]
    shown_per_day = []
    for _ in range(6):
        today = choose_for_edition(waiting, 5, spread_days=3)
        shown_per_day.append(len(today))
        waiting = [c for c in waiting if c not in today]
    assert shown_per_day == [1, 1, 1, 1, 1, 1]                        # six stories last six days


def test_an_edition_without_a_new_event_repeats_the_closest_upcoming_ones(storage, embedder, settings):
    """Events are shown once, but the Events tab is never empty while an event is still ahead."""
    from datetime import timedelta
    from aibit.sources import load_sources
    events = [s for s in load_sources() if s.id == "uae-events"]
    per_day = []
    for day in range(5):
        report = build_edition(NOW + timedelta(days=day), settings, storage, embedder, events, call=lambda p, s: GOOD_ANSWER)
        per_day.append(report["per_category"].get("events", 0))
    assert per_day[0] == 4                          # all four are new on the first day (the test settings do not spread)
    assert all(1 <= count <= 2 for count in per_day[1:])     # later editions repeat the closest ones instead of being empty
    dates = storage.edition_dates()
    assert len(storage.stories_for(dates[0])) == 4  # the first edition still has its own cards
    last = storage.stories_for(dates[-1])
    assert last and all(s["id"].endswith(dates[-1]) for s in last)
