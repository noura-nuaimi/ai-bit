import json
from datetime import datetime, timezone

import pytest

from aibit.collector import clean_text, collect, is_ai_related, parse_feed, parse_huggingface, select_items
from aibit.sources import SourceError, load_sources
from conftest import HF_JSON, NOW, RSS, make_source


def test_real_register_is_valid_and_complete():
    sources = load_sources()
    assert len(sources) >= 10
    for source in sources:
        assert source.endpoint.startswith("https://") or source.access_type == "local_events"
        assert source.access_evidence and source.reuse_evidence and source.checked_on


def test_register_rejects_quiz_without_summary_permission(tmp_path):
    entry = make_source(allow_summary=False, allow_quiz=True).__dict__
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([entry]))
    with pytest.raises(SourceError):
        load_sources(path)


def test_register_rejects_plain_http_and_duplicates(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([make_source(endpoint="http://example.org/feed").__dict__]))
    with pytest.raises(SourceError):
        load_sources(path)
    path.write_text(json.dumps([make_source().__dict__, make_source().__dict__]))
    with pytest.raises(SourceError):
        load_sources(path)


def test_model_use_depends_on_source_and_provider():
    open_source = make_source()
    local_only = make_source(allow_external_model=False)
    display_only = make_source(allow_summary=False, allow_quiz=False, allow_external_model=False)
    assert open_source.may_generate(provider_is_external=True)
    assert local_only.may_generate(provider_is_external=False)
    assert not local_only.may_generate(provider_is_external=True)
    assert not display_only.may_generate(provider_is_external=False)


def test_clean_text_removes_tags_and_scripts():
    assert clean_text("<p>New <b>AI</b> tools</p><script>bad()</script>") == "New AI tools"


def test_ai_filter_matches_terms_not_substrings():
    assert is_ai_related("UAE launches AI strategy", "")
    assert is_ai_related("", "A new machine learning method")
    assert is_ai_related("الذكاء الاصطناعي في التعليم", "")
    assert not is_ai_related("Rain expected in Dubai", "Captain said the team will train")


def test_ai_filter_ignores_a_mention_deep_in_a_long_text():
    donation = "Your donation is matched this week. " * 20 + "We also work on AI policy."
    assert not is_ai_related("Get amped: your donation gets a free match", donation)
    assert is_ai_related("Get amped", "Our new AI policy work needs your support. " + donation)


def test_register_rejects_events_as_a_classifier_choice(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([make_source(categories=["trends", "events"]).__dict__]))
    with pytest.raises(SourceError):
        load_sources(path)
    path.write_text(json.dumps([make_source(categories=[]).__dict__]))
    with pytest.raises(SourceError):
        load_sources(path)


def test_feed_parser_skips_unsafe_links_and_keeps_dates():
    items = parse_feed(RSS, make_source())
    assert [i.url for i in items] == ["https://example.org/a", "https://example.org/old",
                                      "https://example.org/sport", "https://example.org/b"]
    assert items[0].published.isoformat() == "2026-12-04T06:00:00+00:00"
    assert "bad()" not in items[0].text


def test_feed_parser_rejects_web_pages_and_entities():
    with pytest.raises(ValueError):
        parse_feed(b"<html><body>Not a feed</body></html>", make_source())
    with pytest.raises(ValueError):
        parse_feed(b'<!DOCTYPE rss [<!ENTITY x "y">]><rss/>', make_source())


def test_selection_applies_window_filter_and_limit():
    source = make_source()
    items = parse_feed(RSS, source)
    kept = select_items(items, source, NOW, window_days=7, limit=6)
    assert [i.url for i in kept] == ["https://example.org/a", "https://example.org/b"]   # newest first
    assert len(select_items(items, source, NOW, window_days=7, limit=1)) == 1


def test_event_feed_keeps_future_dates_and_drops_past_events():
    feed = b"""<rss version="2.0"><channel>
    <item><title>AI summit</title><link>https://example.org/e1</link><pubDate>Mon, 01 Mar 2027 09:00:00 +0000</pubDate></item>
    <item><title>AI workshop</title><link>https://example.org/e2</link><pubDate>Tue, 01 Dec 2026 09:00:00 +0000</pubDate></item>
    </channel></rss>"""
    source = make_source(fixed_category="events")
    kept = select_items(parse_feed(feed, source), source, NOW, window_days=7, limit=6)
    assert [i.url for i in kept] == ["https://example.org/e1"]


def test_huggingface_parser_uses_facts_only():
    items = parse_huggingface(HF_JSON, make_source(access_type="huggingface"))
    assert len(items) == 1
    assert items[0].title == "tiiuae releases Falcon-Test"
    assert items[0].url == "https://huggingface.co/tiiuae/Falcon-Test"


def test_collect_survives_a_failing_source_and_removes_duplicates():
    good, same, broken = make_source(id="good"), make_source(id="same"), make_source(id="broken")

    def fetch(url):
        raise ConnectionError("offline")

    def fetch_mixed(url):
        return RSS

    items, reports = collect([good, same], NOW, fetch=fetch_mixed)
    assert len(items) == 2                                     # the same links are stored once
    items, reports = collect([broken], NOW, fetch=fetch)
    assert items == [] and reports[0].status == "error"


def test_empty_feed_is_reported_as_empty_not_as_an_error():
    items, reports = collect([make_source()], NOW, fetch=lambda url: b'<rss version="2.0"><channel/></rss>')
    assert items == [] and reports[0].status == "empty"


def test_collect_skips_disabled_sources():
    items, reports = collect([make_source(enabled=False)], NOW, fetch=lambda url: RSS)
    assert items == [] and reports == []


CONFERENCE_YAML = b"""
- title: NeurIPS
  year: 2025
  id: neurips25
  link: https://neurips.cc/
  date: December 2-7, 2025
  start: '2025-12-02'
  city: San Diego
  country: USA
- title: NeurIPS
  year: 2026
  id: neurips26
  full_name: Conference on Neural Information Processing Systems
  link: https://neurips.cc/
  date: December 6-12, 2026
  start: '2026-12-06'
  end: '2026-12-12'
  city: Sydney
  country: Australia
- title: Broken
  year: 2027
  link: not-a-link
"""


def test_conference_calendar_gives_upcoming_events_from_facts():
    from aibit.collector import parse_ai_deadlines
    source = make_source(access_type="ai_deadlines", fixed_category="events", categories=[],
                         needs_ai_filter=False)
    items = parse_ai_deadlines(CONFERENCE_YAML, source)
    assert len(items) == 2 and all(item.is_event for item in items)
    upcoming = select_items(items, source, NOW, window_days=7, limit=6)
    assert [item.title for item in upcoming] == ["NeurIPS 2026: Conference on Neural Information Processing Systems"]
    assert upcoming[0].text == ("NeurIPS 2026 (Conference on Neural Information Processing Systems) takes place "
                                "December 6-12, 2026 in Sydney, Australia.")


def test_one_missing_file_does_not_stop_a_multi_file_source():
    source = make_source(access_type="ai_deadlines", fixed_category="events", categories=[],
                         needs_ai_filter=False, endpoint="https://example.org/conf",
                         params={"files": ["neurips", "missing"]})

    def fetch(url):
        if url.endswith("missing.yml"):
            raise ConnectionError("404")
        return CONFERENCE_YAML

    items, reports = collect([source], NOW, fetch=fetch)
    assert len(items) == 1 and reports[0].status == "ok"


def test_uae_events_are_recognised_from_their_place():
    from aibit.collector import in_uae
    assert in_uae("Abu Dhabi, UAE") and in_uae("Dubai, United Arab Emirates")
    assert not in_uae("Vienna, Austria") and not in_uae("")


def test_hand_kept_uae_events_are_read_from_the_project_without_the_network():
    from aibit.collector import collect, in_uae
    from aibit.sources import load_sources
    source = next(s for s in load_sources() if s.id == "uae-events")

    def no_network(url):
        raise AssertionError("the hand-kept list must not use the network")

    items, reports = collect([source], NOW, fetch=no_network)
    assert reports[0].status == "ok" and items
    assert all(item.is_event and in_uae(item.place) and item.url.startswith("https://") for item in items)


def test_hugging_face_cards_use_the_opening_of_the_model_description():
    from aibit.collector import collect, first_paragraph
    page = b"---\nlicense: mit\n---\n# Name\n\n![logo](x.png)\n\nWe are introducing a small speech model with **open weights** and [data](https://e.org).\n\n## Use\n"
    assert first_paragraph(page.decode()) == "We are introducing a small speech model with open weights and data."
    assert first_paragraph("# Title only\n\n- a list item\n") == ""
    source = make_source(id="hf", access_type="huggingface", endpoint="https://huggingface.co/api/models",
                         needs_ai_filter=False, fixed_category="tools")
    listing = json.dumps([{"id": "lab/tiny-speech", "createdAt": "2026-12-03T10:00:00Z", "pipeline_tag": "automatic-speech-recognition"}]).encode()

    def fetch(url):
        if url.endswith("README.md"):
            return page
        return listing

    items, _ = collect([source], NOW, fetch=fetch)
    assert items[0].title == "lab releases tiny-speech" and items[0].text.startswith("We are introducing")

    def no_page(url):
        if url.endswith("README.md"):
            raise OSError("no model page")
        return listing

    items, _ = collect([source], NOW, fetch=no_page)
    assert "published the" in items[0].text            # falls back to the plain facts


def test_date_window_is_written_into_the_address_for_sources_that_ask_for_it():
    from aibit.collector import endpoints_for
    source = make_source(endpoint="https://export.arxiv.org/api/query?search_query=cat:cs.AI+AND+submittedDate:[{from}+TO+{to}]")
    url = endpoints_for(source, datetime(2026, 11, 30, 2, 0, tzinfo=timezone.utc), 7)[0]
    assert "submittedDate:[202611230200+TO+202611300200]" in url


def test_github_releases_give_one_item_per_project_and_skip_previews():
    from aibit.collector import collect
    source = make_source(id="gh", access_type="github_releases", endpoint="https://api.github.com/repos",
                         needs_ai_filter=False, fixed_category="tools", params={"repos": ["lab/tool"]})
    releases = json.dumps([
        {"tag_name": "v3.0.0-rc1", "prerelease": True, "published_at": "2026-12-03T12:00:00Z",
         "html_url": "https://github.com/lab/tool/releases/tag/v3.0.0-rc1", "body": "Preview."},
        {"tag_name": "v2.1.0", "published_at": "2026-12-02T12:00:00Z",
         "html_url": "https://github.com/lab/tool/releases/tag/v2.1.0",
         "body": "## Highlights\n\nThis release adds faster loading of large language models and fixes two memory problems.\n\n- item"},
        {"tag_name": "v2.0.0", "published_at": "2026-11-29T12:00:00Z",
         "html_url": "https://github.com/lab/tool/releases/tag/v2.0.0", "body": ""},
    ]).encode()
    items, reports = collect([source], NOW, fetch=lambda url: releases)
    assert [i.title for i in items] == ["tool v2.1.0 released"]            # newest full release only
    assert items[0].text.startswith("This release adds faster loading")
    # Built for an earlier day, the same feed gives the release that existed on that day.
    earlier, _ = collect([source], datetime(2026, 11, 30, 2, 0, tzinfo=timezone.utc), fetch=lambda url: releases)
    assert [i.title for i in earlier] == ["tool v2.0.0 released"]
    assert "published version v2.0.0" in earlier[0].text


def test_feed_footer_lines_are_removed_from_descriptions():
    from aibit.collector import feed_text
    assert feed_text("<p>A real summary.</p><p>The post <a>Title</a> appeared first on <a>Site</a>.</p>") == "A real summary."
    assert feed_text("Plain text stays as it is.") == "Plain text stays as it is."


def test_stories_on_blocked_topics_are_left_out_whatever_the_source():
    from datetime import timedelta
    from aibit.collector import Item, is_blocked, select_items
    assert is_blocked("EU ban on AI nudification apps starts to apply", "")
    assert is_blocked("New rules for platforms", "The law covers sexually explicit deepfakes made with AI.")
    assert not is_blocked("New AI language model released", "It answers questions in Arabic and English.")
    assert not is_blocked("Sussex researchers train a model on Essex data", "")          # no false alarm on place names
    source = make_source(needs_ai_filter=False)
    items = [Item("s", "EU ban on AI nudification apps starts to apply", "https://example.org/1", NOW - timedelta(hours=2), "AI"),
             Item("s", "New AI language model released", "https://example.org/2", NOW - timedelta(hours=3), "AI")]
    assert [i.title for i in select_items(items, source, NOW, 7, 6)] == ["New AI language model released"]


def test_release_notes_that_are_only_a_change_log_fall_back_to_the_plain_facts():
    from aibit.collector import parse_github_releases, reads_like_prose
    log = ("release(langchain): 1.5.3.dev1 release(langchain): 1.6.0a1 refactor(langchain): drop loading from tool search "
           "Merge byhow/langchain/tool-search-5 into ccurme/langchain/tool-search-8 fix(langchain): stop widening search")
    assert not reads_like_prose(log)
    assert not reads_like_prose("Bump numpy from 2.1 to 2.2 by @bot in #4521")
    assert not reads_like_prose("")
    assert reads_like_prose("This release adds faster loading of large models and fixes two memory problems.")
    source = make_source(id="gh", access_type="github_releases", fixed_category="tools", needs_ai_filter=False)
    payload = json.dumps([{"tag_name": "langchain==1.6.0", "published_at": "2026-12-03T12:00:00Z",
                           "html_url": "https://github.com/langchain-ai/langchain/releases/tag/langchain%3D%3D1.6.0",
                           "body": log}]).encode()
    item = parse_github_releases(payload, source)[0]
    assert item.title == "langchain 1.6.0 released"
    assert item.text == "langchain-ai published version 1.6.0 of the open-source tool langchain on GitHub."


def test_an_empty_dated_answer_falls_back_to_the_newest_items():
    from aibit.collector import collect
    source = make_source(endpoint="https://export.arxiv.org/api/query?q=[{from}+TO+{to}]",
                         params={"fallback_endpoint": "https://export.arxiv.org/api/query?q=plain"})
    empty = b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>arXiv</title></feed>'
    asked = []

    def fetch(url):
        asked.append(url)
        return RSS if url.endswith("q=plain") else empty

    items, reports = collect([source], NOW, fetch=fetch)
    assert len(asked) == 2 and "TO" in asked[0] and items and reports[0].status == "ok"


def test_test_versions_of_a_tool_are_not_announced():
    from aibit.collector import parse_github_releases
    source = make_source(id="gh", access_type="github_releases", fixed_category="tools", needs_ai_filter=False)
    release = lambda tag: {"tag_name": tag, "published_at": "2026-12-03T12:00:00Z",
                           "html_url": f"https://github.com/lab/tool/releases/tag/{tag}", "body": ""}
    payload = json.dumps([release("1.5.3.dev1"), release("1.6.0a1"), release("v2.0.0rc2"), release("v1.5.2")]).encode()
    assert [i.title for i in parse_github_releases(payload, source)] == ["tool v1.5.2 released"]


def test_an_event_is_shown_in_one_edition_only(tmp_path):
    from datetime import timedelta
    from aibit.db import Storage
    storage = Storage(":memory:")
    event = {"id": "e1", "source_id": "cal", "source_name": "Cal", "attribution": "", "licence": "", "category": "events",
             "needs_review": False, "title": "Conf", "url": "https://example.org/e", "brief": "", "brief_origin": "publisher",
             "published_at": (NOW + timedelta(days=30)).isoformat(), "is_event": True, "vector": [0.0] * 4}
    storage.save_edition("2026-12-04", "none", [], [event])
    storage.save_edition("2026-12-05", "none", [], [])
    assert [s["id"] for s in storage.stories_for("2026-12-04")] == ["e1"]
    assert storage.stories_for("2026-12-05") == []
