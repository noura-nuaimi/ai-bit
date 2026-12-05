"""The source register: which publishers AI Bit may read and what it may do with their text.

Every source in sources.json records two separate permissions:

* access  - how the items may be retrieved automatically (an RSS feed or an official API)
* reuse   - what may be done with the retrieved text (show an excerpt, write a summary,
            write a quiz, send the text to a model outside this computer)

The collector and the generator ask this module before they act, so a permission
is enforced by code and not by convention.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

from .config import ROOT

CATEGORIES = {
    "trends": "AI Trends",
    "tools": "Top Tools",
    "enterprise": "Enterprise AI",
    "global": "Global AI News",
    "events": "AI Events",
    "research": "Research & Papers",
    "arabworld": "AI in the Arab World",
}

ACCESS_TYPES = {"rss", "arxiv", "huggingface", "ai_deadlines", "local_events", "github_releases"}


@dataclass
class Source:
    id: str
    name: str
    region: str
    access_type: str
    endpoint: str
    access_evidence: str
    licence: str
    reuse_evidence: str
    attribution: str
    checked_on: str
    allow_excerpt: bool = False        # show the publisher's own description
    excerpt_words: int = 45            # longest excerpt shown, in words
    allow_summary: bool = False        # publish a model-written summary
    allow_quiz: bool = False           # publish a model-written quiz
    allow_external_model: bool = False  # send text to a model outside this computer
    needs_ai_filter: bool = True       # general feed: keep only AI-related items
    fixed_category: str | None = None  # e.g. an events feed is always "events"
    categories: list = field(default_factory=list)  # categories the classifier may choose from
    enabled: bool = True
    notes: str = ""
    params: dict = field(default_factory=dict)

    def may_generate(self, provider_is_external: bool) -> bool:
        """True when a model may read this source's text to write a summary."""
        if not self.allow_summary:
            return False
        return self.allow_external_model or not provider_is_external


class SourceError(ValueError):
    pass


def load_sources(path: Path = ROOT / "sources.json") -> list[Source]:
    """Read and validate the register. A malformed entry stops the run."""
    entries = json.loads(Path(path).read_text())
    sources, seen = [], set()
    for entry in entries:
        try:
            source = Source(**entry)
        except TypeError as exc:
            raise SourceError(f"Bad source entry {entry.get('id')!r}: {exc}") from exc
        if source.id in seen:
            raise SourceError(f"Duplicate source id {source.id!r}")
        seen.add(source.id)
        if source.access_type not in ACCESS_TYPES:
            raise SourceError(f"{source.id}: unknown access type {source.access_type!r}")
        if source.access_type == "local_events":         # a hand-kept list inside this project
            if ".." in source.endpoint or not (ROOT / source.endpoint).is_file():
                raise SourceError(f"{source.id}: events file {source.endpoint!r} not found in the project")
        elif not source.endpoint.startswith("https://"):
            raise SourceError(f"{source.id}: endpoint must use https")
        if not source.access_evidence.startswith("https://") or not source.reuse_evidence.startswith("https://"):
            raise SourceError(f"{source.id}: access and reuse evidence links are required")
        if source.fixed_category and source.fixed_category not in CATEGORIES:
            raise SourceError(f"{source.id}: unknown category {source.fixed_category!r}")
        unknown = set(source.categories) - set(CATEGORIES)
        if unknown or "events" in source.categories:
            raise SourceError(f"{source.id}: bad categories {sorted(unknown) or ['events']} "
                              "(events only come from event feeds)")
        if not source.fixed_category and not source.categories:
            raise SourceError(f"{source.id}: give either fixed_category or categories")
        if not 0 < source.excerpt_words <= 60:
            raise SourceError(f"{source.id}: excerpt_words must be between 1 and 60")
        if (source.allow_quiz or source.allow_external_model) and not source.allow_summary:
            raise SourceError(f"{source.id}: quiz or external model use requires allow_summary")
        sources.append(source)
    return sources
