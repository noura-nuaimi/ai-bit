"""Build the daily edition: collect, classify, write summaries and quizzes, store.

`build_edition` is the whole daily job. It runs at most once per date: when an
edition already exists it returns immediately, so opening the app never starts
a second collection.
"""
import math
import re
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from . import generator
from .classifier import EmbeddingClassifier
from .collector import Item, collect, http_fetch, in_uae
from .config import Settings
from .db import Storage
from .embeddings import Embedder
from .sources import Source

def edition_date(now: datetime, settings: Settings) -> str:
    """The calendar date in the edition time zone."""
    return now.astimezone(ZoneInfo(settings.timezone)).date().isoformat()


def edition_is_due(now: datetime, settings: Settings) -> bool:
    """True once the local clock has passed the configured edition time."""
    local = now.astimezone(ZoneInfo(settings.timezone))
    hour, minute = (int(part) for part in settings.edition_time.split(":"))
    return (local.hour, local.minute) >= (hour, minute)


DETAIL_WORDS = 250      # source text shown when a card is opened (open-licence sources only)


def _excerpt(text: str, limit: int) -> str:
    """The opening of the publisher's own description: whole sentences, at most `limit` words.

    It never stops in the middle of a sentence unless the very first sentence is
    longer than the limit, and it is never the full article."""
    if len(text.split()) <= limit:
        return text.strip()
    kept, count = [], 0
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        words = len(sentence.split())
        if count + words > limit:
            break
        kept.append(sentence)
        count += words
    if kept:
        return " ".join(kept)
    return " ".join(text.split()[:limit]) + "…"


def make_story(item: Item, source: Source, category: str, needs_review: bool, vector,
               settings: Settings, call: Callable | None) -> dict:
    """Turn one collected item into a stored story, respecting the source's permissions."""
    story = {
        "id": item.id, "source_id": source.id, "source_name": source.name,
        "attribution": source.attribution, "licence": source.licence,
        "category": category, "needs_review": needs_review,
        "title": item.title, "url": item.url, "published_at": item.published.isoformat(),
        "is_event": item.is_event, "place": item.place, "in_uae": in_uae(item.place),
        "vector": vector,
        "brief": "", "brief_origin": "link-only",
    }
    if source.allow_excerpt and item.text:
        story["brief"], story["brief_origin"] = _excerpt(item.text, source.excerpt_words), "publisher"

    # A model only sees the text when this source permits it for this provider.
    if source.may_generate(generator.provider_is_external(settings)) and settings.llm_provider != "none":
        try:
            result = generator.generate(item.title, item.text, settings, call)
        except Exception as exc:                      # model offline, timeout, bad key
            result = generator.Generated(quiz_withheld_reason=f"model error: {type(exc).__name__}")
        if result.summary:
            story["brief"], story["brief_origin"] = result.summary, "model"
            # The licence allows reuse, so the reader can open the source text itself on the card.
            story["detail"] = _excerpt(item.text, DETAIL_WORDS)
        if result.has_quiz and source.allow_quiz:
            story.update(question=result.question, options=result.options,
                         answer_index=result.answer_index, evidence=result.evidence)
        else:
            story["quiz_withheld_reason"] = result.quiz_withheld_reason or "source does not permit quizzes"
    else:
        story["quiz_withheld_reason"] = "source does not permit model use"
    return story


SUMMARY_SOURCE_CAP = 3     # stories per open-licence source in an edition's first pass
# Categories whose permitted sources publish rarely are spread over more editions.
SLOW_CATEGORIES = {"global": 6}
REPEATED_EVENTS = 2        # shown again when an edition would otherwise have no event


def choose_for_edition(candidates: list[tuple], per_category: int, spread_days: int = 1) -> list[tuple]:
    """Keep at most `per_category` stories per category.

    `candidates` holds (item, source, category, needs_review, vector) tuples.
    Stories that can carry a summary and quiz come first, then publisher text,
    then headline-only; newer before older (events: the closest date first). No
    source takes more than a few places in a category while others are waiting.

    A category with little to offer is spread over the coming days: an edition
    takes one part in `spread_days` of what is waiting (at least one, at most the cap), and
    the rest stays available for the next editions. A story still appears once
    only, but a quiet category is not used up on one day and then left empty.
    """
    def richness(source: Source) -> int:
        return 2 if source.allow_summary else 1 if source.allow_excerpt else 0

    chosen = []
    for category in sorted({c[2] for c in candidates}):
        pool = [c for c in candidates if c[2] == category]
        if category == "events":
            pool.sort(key=lambda c: c[0].published)                # the closest date first
        else:
            pool.sort(key=lambda c: (richness(c[1]), c[0].published), reverse=True)
        days = max(spread_days, SLOW_CATEGORIES.get(category, 1)) if spread_days > 1 else 1
        limit = min(per_category, max(1, math.ceil(len(pool) / days)))
        picked, per_source = [], {}
        for candidate in pool:                                   # first pass: a few per source
            if category == "events":
                break                                            # events: simply the closest dates
            # First pass: a few per source, so one busy feed cannot fill a tab. Sources whose
            # licence allows a summary and quiz may give three, the others two.
            most = SUMMARY_SOURCE_CAP if candidate[1].allow_summary else 2
            if len(picked) < limit and per_source.get(candidate[1].id, 0) < most:
                picked.append(candidate)
                per_source[candidate[1].id] = per_source.get(candidate[1].id, 0) + 1
        for candidate in pool:                                   # second pass: fill what is left
            if len(picked) < limit and candidate not in picked:
                picked.append(candidate)
        chosen.extend(picked)
    return chosen


def build_edition(now: datetime, settings: Settings, storage: Storage, embedder: Embedder,
                  sources: list[Source], fetch: Callable[[str], bytes] = http_fetch,
                  call: Callable | None = None) -> dict:
    """Create today's edition if it does not exist yet. Returns a short report."""
    date = edition_date(now, settings)
    if storage.edition_exists(date):
        return {"date": date, "created": False, "stories": len(storage.stories_for(date))}

    known = set(storage.known_story_ids())                        # never repeat an earlier story
    items, reports = collect(sources, now, settings.window_days, settings.max_per_source, fetch, known)

    # An event is shown once. Events already shown are set aside and used only if this
    # edition would otherwise have none: an upcoming event is still worth a reminder.
    seen_events = sorted((i for i in items if i.is_event and i.id in known), key=lambda i: i.published)
    items = [i for i in items if not (i.is_event and i.id in known)]

    by_id = {source.id: source for source in sources}
    vectors = embedder.embed([f"{item.title}. {item.text}" for item in items])
    allowed = [by_id[item.source_id].categories for item in items]
    classes = EmbeddingClassifier(embedder).classify_vectors(vectors, allowed)

    candidates = []
    for item, vector, result in zip(items, vectors, classes):
        source = by_id[item.source_id]
        category = source.fixed_category or result.category
        needs_review = False if source.fixed_category else result.needs_review
        candidates.append((item, source, category, needs_review, vector))

    # The language model is only called for the stories that made the edition.
    stories = [make_story(item, source, category, needs_review, vector, settings, call)
               for item, source, category, needs_review, vector
               in choose_for_edition(candidates, settings.max_per_category, settings.spread_days)]

    if seen_events and not any(story["category"] == "events" for story in stories):
        again = seen_events[:REPEATED_EVENTS]
        for item, vector in zip(again, embedder.embed([f"{i.title}. {i.text}" for i in again])):
            story = make_story(item, by_id[item.source_id], "events", False, vector, settings, call)
            story["id"] = f"{story['id']}-{date}"          # a new card; the first one stays in its own edition
            stories.append(story)

    storage.save_edition(date, generator.model_label(settings),
                         [report.__dict__ for report in reports], stories)
    return {"date": date, "created": True, "stories": len(stories), "candidates": len(candidates),
            "per_category": {c: sum(s["category"] == c for s in stories) for c in sorted({s["category"] for s in stories})},
            "model": generator.model_label(settings),
            "model_summaries": sum(s["brief_origin"] == "model" for s in stories),
            "publisher_excerpts": sum(s["brief_origin"] == "publisher" for s in stories),
            "quizzes": sum(bool(s.get("question")) for s in stories),
            "model_errors": sum("model error" in (s.get("quiz_withheld_reason") or "") for s in stories),
            "sources": [report.__dict__ for report in reports]}
