

def test_keyword_search_feeds_still_pass_the_ai_filter():
    """GOV.UK's keyword search matches a mention anywhere in a page, so its results
    must still be checked: a crossbow or tumble dryer story is not AI news."""
    from aibit.collector import is_ai_related
    from aibit.sources import load_sources

    govuk = next(s for s in load_sources() if s.id == "govuk")
    assert govuk.needs_ai_filter
    assert not is_ai_related("Tougher crossbow controls to protect lives",
                             "Sales of crossbows and broadhead arrows to be banned to keep the public safe.")
    assert not is_ai_related("Stakeholder views on tumble dryer safety",
                             "Invitation to OPSS stakeholders to share views about tumble dryers.")


def test_stories_already_shown_do_not_use_up_the_source_limit():
    """At the weekend arXiv's newest papers are the ones already shown. The collector
    must skip them and offer the next unused ones, not return nothing."""
    from datetime import datetime, timedelta, timezone
    from aibit.collector import Item, select_items
    from aibit.sources import load_sources

    now = datetime(2026, 12, 6, 2, 0, tzinfo=timezone.utc)
    source = next(s for s in load_sources() if s.id == "arxiv")
    items = [Item("arxiv", f"Paper {n}", f"https://arxiv.org/abs/{n}", now - timedelta(hours=30 + n), "A study.")
             for n in range(10)]
    shown = {item.id for item in items[:6]}
    fresh = select_items(items, source, now, 7, 6, shown)
    assert [item.title for item in fresh] == ["Paper 6", "Paper 7", "Paper 8", "Paper 9"]
