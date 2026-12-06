"""Collect candidate stories from the sources in the register.

The collector only calls the feed or API endpoint recorded for each source.
It never opens article pages, so it reads exactly what the publisher chose
to syndicate. Each access type has one small parser that turns the response
into Item objects.
"""
import calendar
import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urlparse

import feedparser
import httpx

from .config import ROOT
from .sources import Source

USER_AGENT = "AIBit/1.0 (course project; daily feed reader)"
MAX_BYTES = 3_000_000

# A general news feed is filtered with these terms before anything else happens.
AI_TERMS = re.compile(
    r"\bAI\b|artificial intelligence|machine learning|deep learning|neural network|"
    r"language model|\bLLMs?\b|generative|chatbot|agentic|robotics|computer vision|"
    r"الذكاء الاصطناعي",
    re.IGNORECASE,
)


@dataclass
class Item:
    """One candidate story exactly as the source supplied it."""
    source_id: str
    title: str
    url: str
    published: datetime
    text: str                 # the publisher's description or abstract (may be empty)
    is_event: bool = False
    place: str = ""           # city and country, for events that have one
    group: str = ""           # e.g. the developer: only the newest item of a group is kept

    @property
    def id(self) -> str:
        return hashlib.sha256(self.url.encode()).hexdigest()[:16]


@dataclass
class SourceReport:
    """What happened when one source was read. Shown on the status page."""
    source_id: str
    status: str               # "ok", "empty" or "error"
    returned: int = 0
    kept: int = 0
    message: str = ""


class _TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)
        self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_text(value: str | None) -> str:
    """Remove HTML tags and scripts and collapse whitespace."""
    parser = _TextOnly()
    parser.feed(value or "")
    return " ".join("".join(parser.parts).split())


FEED_FOOTER = re.compile(r"\s*(\[…\]|\[\.\.\.\])?\s*The post .{0,300}? appeared first on [^.]{1,80}\.\s*$")


def feed_text(value: str | None) -> str:
    """A feed description without the "The post ... appeared first on ..." line some sites append."""
    return FEED_FOOTER.sub("", clean_text(value)).strip()


LEAD_WORDS = 50

# Topics AI Bit does not show, whatever the source. The app is a learning tool that
# is shared with classmates and friends, so stories unsuited to that audience are
# left out even when they are genuine AI news.
BLOCKED_TOPICS = re.compile(
    r"\b(nudif\w*|nud(e|es|ity)|porn\w*|sexual\w*|sex|sexting|sextortion|explicit (image|images|content|material)|"
    r"intimate (image|images)|child abuse|csam|rape|suicid\w*|self[- ]harm|escort)\b", re.IGNORECASE)


def is_blocked(title: str, text: str) -> bool:
    """True when the headline or description touches a topic AI Bit does not show."""
    return bool(BLOCKED_TOPICS.search(f"{title} {text}"))


def is_ai_related(title: str, text: str) -> bool:
    """A story counts as AI news when an AI term is in the headline or the opening lines.

    A mention deep inside a long text (a fundraising post, a round-up) is not enough.
    """
    lead = " ".join(text.split()[:LEAD_WORDS])
    return bool(AI_TERMS.search(f"{title} {lead}"))


def _safe_url(url: str) -> bool:
    parsed = urlparse(url or "")
    return parsed.scheme == "https" and bool(parsed.hostname)


def parse_feed(payload: bytes, source: Source) -> list[Item]:
    """Parse an RSS or Atom response (also used for the arXiv API, which returns Atom)."""
    if b"<!ENTITY" in payload.upper():
        raise ValueError("entity declarations are not accepted")
    feed = feedparser.parse(payload)
    if not feed.version:                     # an HTML page or an error message, not RSS or Atom
        raise ValueError("response is not a feed")
    items = []
    for entry in feed.entries:
        url = (entry.get("link") or "").strip()
        stamp = entry.get("published_parsed") or entry.get("updated_parsed")
        if not _safe_url(url) or not stamp:
            continue
        published = datetime.fromtimestamp(calendar.timegm(stamp), timezone.utc)
        items.append(Item(
            source_id=source.id,
            title=clean_text(entry.get("title")),
            url=url,
            published=published,
            text=feed_text(entry.get("summary")),
            is_event=source.fixed_category == "events",
        ))
    return items


def parse_huggingface(payload: bytes, source: Source) -> list[Item]:
    """Parse the Hugging Face Hub model list. Only factual metadata is used."""
    items = []
    for model in json.loads(payload):
        model_id = model.get("id") or model.get("modelId")
        created = model.get("createdAt")
        if not model_id or not created:
            continue
        author, _, name = model_id.partition("/")
        task = (model.get("pipeline_tag") or "model").replace("-", " ")
        items.append(Item(
            source_id=source.id,
            title=f"{author} releases {name}",
            url=f"https://huggingface.co/{model_id}",
            published=datetime.fromisoformat(created.replace("Z", "+00:00")),
            text=f"{author} published the {task} model {name} on the Hugging Face Hub.",
            group=author,
        ))
    return items


COMMIT_LINE = re.compile(r"\b(feat|fix|chore|docs|refactor|release|test|tests|ci|build|perf|style|revert|bump)"
                         r"(\([^)]*\))?!?:|\bMerge (branch|pull request|\S+/\S+)|\bby @\w+ in\b|#\d{2,}", re.IGNORECASE)


def reads_like_prose(text: str) -> bool:
    """True for a written description; False for a change log (commit messages, merges, pull-request lists)."""
    if not text or COMMIT_LINE.search(text):
        return False
    return bool(re.search(r"[a-z][.!?](\s|$)", text))       # it has at least one finished sentence


def parse_github_releases(payload: bytes, source: Source) -> list[Item]:
    """Parse one repository's releases from the GitHub API: the version, its date and its opening note."""
    items = []
    for release in json.loads(payload):
        url, published, tag = release.get("html_url") or "", release.get("published_at"), release.get("tag_name")
        if not _safe_url(url) or not published or not tag or release.get("draft") or release.get("prerelease"):
            continue
        if re.search(r"(dev|rc|alpha|beta|a|b)\d+$", tag, re.IGNORECASE):
            continue                           # a test version, not a release
        owner, repo = url.split("/")[3:5]
        version = re.split(r"==|@", tag)[-1]             # "langchain==1.6.0" is shown as "1.6.0"
        note = first_paragraph(release.get("body") or "")
        if not reads_like_prose(note):
            note = ""                          # a list of code changes is not a description
        items.append(Item(
            source_id=source.id,
            title=f"{repo} {version} released",
            url=url,
            published=datetime.fromisoformat(published.replace("Z", "+00:00")),
            text=note or f"{owner} published version {version} of the open-source tool {repo} on GitHub.",
            group=f"{owner}/{repo}",
        ))
    return items


def first_paragraph(markdown: str) -> str:
    """The first paragraph of plain prose in a model page (README.md), or "" if there is none.

    Settings at the top, headings, pictures, badges, tables, lists and code are skipped."""
    text = re.sub(r"\A---.*?\n---\s*\n", "", markdown, flags=re.DOTALL)       # the settings block
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)                      # code
    text = re.sub(r"<[^>]+>", " ", text)                                        # HTML tags
    for block in re.split(r"\n\s*\n", text):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines or any(line.startswith(("#", "|", "!", "[!", "-", "*", ">", "```", "@")) for line in lines):
            continue
        prose = " ".join(lines)
        prose = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", prose)                    # pictures
        prose = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", prose)                # links keep their words
        prose = re.sub(r"[*_`]+", "", prose).strip()
        if len(prose.split()) >= 8 and prose[0].isalpha():
            return clean_text(prose)
    return ""


def add_model_descriptions(items: list[Item], fetch: Callable[[str], bytes]) -> None:
    """Give each Hugging Face item the opening of the developer's own description, when there is one."""
    for item in items:
        try:
            description = first_paragraph(fetch(item.url + "/raw/main/README.md").decode("utf-8", "replace"))
        except Exception:                      # no model page, or it could not be read: keep the facts
            continue
        if description:
            item.text = description


UAE_PLACES = re.compile(r"\b(UAE|United Arab Emirates|Abu Dhabi|Dubai|Sharjah|Al Ain|Ajman|Fujairah|"
                        r"Ras Al Khaimah|Umm Al Quwain)\b", re.IGNORECASE)


def in_uae(place: str) -> bool:
    """True when an event's place names the UAE or one of its cities."""
    return bool(UAE_PLACES.search(place or ""))


def parse_ai_deadlines(payload: bytes, source: Source) -> list[Item]:
    """Parse one conference file from the open ai-deadlines calendar (MIT licence).

    Only facts are used: the name, the dates and the place. The card sentence is
    written here from those facts.
    """
    import yaml
    items = []
    for entry in yaml.safe_load(payload) or []:
        start, link = str(entry.get("start") or ""), entry.get("link") or ""
        if not start or not _safe_url(link):
            continue
        try:
            when = datetime.fromisoformat(start[:10]).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        name = f"{entry.get('title', 'Conference')} {entry.get('year', '')}".strip()
        full_name = entry.get("full_name") or name
        place = ", ".join(str(part) for part in (entry.get("city"), entry.get("country")) if part)
        described = name if full_name == name else f"{name} ({full_name})"
        text = f"{described} takes place {entry.get('date') or 'on ' + start[:10]}"
        text += f" in {place}." if place else "."
        items.append(Item(source_id=source.id, title=f"{name}: {full_name}" if full_name != name else name,
                          url=link, published=when, text=text, is_event=True, place=place))
    return items


PARSERS: dict[str, Callable[[bytes, Source], list[Item]]] = {
    "rss": parse_feed,
    "arxiv": parse_feed,
    "huggingface": parse_huggingface,
    "ai_deadlines": parse_ai_deadlines,
    "github_releases": parse_github_releases,
    "local_events": parse_ai_deadlines,     # the hand-kept list uses the same fields
}


def endpoints_for(source: Source, now: datetime, window_days: int) -> list[str]:
    """The addresses to read for one source.

    Most sources have one. Hugging Face and GitHub are asked once per developer or
    project. `{from}` and `{to}` in an address are replaced by the start and end of
    the date window (arXiv uses them), so a run for an earlier day asks for that day."""
    stamp, utc = "%Y%m%d%H%M", now.astimezone(timezone.utc)     # arXiv expects GMT
    endpoint = (source.endpoint.replace("{from}", (utc - timedelta(days=window_days)).strftime(stamp))
                .replace("{to}", utc.strftime(stamp)))
    authors = source.params.get("authors")
    if source.access_type == "huggingface" and authors:
        return [f"{endpoint}?author={a}&sort=createdAt&direction=-1&limit=10" for a in authors]
    files = source.params.get("files")
    if source.access_type == "ai_deadlines" and files:
        return [f"{endpoint}/{name}.yml" for name in files]
    repos = source.params.get("repos")
    if source.access_type == "github_releases" and repos:
        return [f"{endpoint}/{repo}/releases?per_page=10" for repo in repos]
    return [endpoint]


ARXIV_PAUSE = 3.5


def http_fetch(url: str) -> bytes:
    """Download one endpoint over HTTPS with a size limit."""
    if "arxiv.org" in url:
        time.sleep(ARXIV_PAUSE)               # arXiv asks for at most one request every three seconds
    with httpx.Client(timeout=25, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        response = client.get(url)
        response.raise_for_status()
        if len(response.content) > MAX_BYTES:
            raise ValueError("response exceeds the size limit")
        return response.content


def select_items(items: list[Item], source: Source, now: datetime,
                 window_days: int, limit: int, known: frozenset | set = frozenset()) -> list[Item]:
    """Apply the date window, the AI filter and the per-source limit.

    `known` holds the ids of stories an earlier edition already showed. They are left
    out before the limit is applied, so a source that published nothing new today (arXiv
    at the weekend) still offers its next unused items from the last seven days."""
    earliest = now - timedelta(days=window_days)
    kept = []
    for item in items:
        if item.id in known and not item.is_event:
            continue          # events stay: the edition decides whether one may be shown again
        if item.is_event:
            if item.published < now - timedelta(days=1):
                continue          # the event has passed
        elif not earliest <= item.published <= now + timedelta(minutes=10):
            continue
        if not item.title or is_blocked(item.title, item.text):
            continue
        if source.needs_ai_filter and not is_ai_related(item.title, item.text):
            continue
        kept.append(item)
    # News: newest first. Events: the closest upcoming date first.
    kept.sort(key=lambda i: i.published, reverse=source.fixed_category != "events")
    # One developer or project gives one item: its newest inside the window.
    seen, unique = set(), []
    for item in kept:
        if item.group and item.group in seen:
            continue
        seen.add(item.group)
        unique.append(item)
    if source.fixed_category == "events":
        return unique          # every upcoming event stays a candidate; an edition takes the five closest new ones
    return unique[:limit]


def collect(sources: list[Source], now: datetime, window_days: int = 7, limit: int = 6,
            fetch: Callable[[str], bytes] = http_fetch,
            known: frozenset | set = frozenset()) -> tuple[list[Item], list[SourceReport]]:
    """Read every enabled source once. One failing source never stops the others."""
    all_items: dict[str, Item] = {}
    reports = []
    for source in sources:
        if not source.enabled:
            continue
        try:
            found: list[Item] = []
            urls = endpoints_for(source, now, window_days)
            failures = 0
            for url in urls:
                try:
                    if source.access_type == "local_events":      # a file in this project, not the web
                        payload = (ROOT / url).read_bytes()
                    else:
                        payload = fetch(url)
                    found.extend(PARSERS[source.access_type](payload, source))
                except Exception:
                    # A source read through several addresses (one per developer or
                    # conference) keeps going when one of them is missing.
                    failures += 1
                    if failures == len(urls):
                        raise
            fallback = source.params.get("fallback_endpoint")
            if not found and fallback:
                # The dated question gave nothing (arXiv sometimes answers with an empty
                # list): ask for the newest items instead; the date window is applied below.
                found.extend(PARSERS[source.access_type](fetch(fallback), source))
            kept = select_items(found, source, now, window_days, limit, known)
            if source.access_type == "huggingface":
                add_model_descriptions(kept, fetch)
            for item in kept:
                all_items.setdefault(item.url, item)     # the same link is stored once
            reports.append(SourceReport(source.id, "ok" if found else "empty", len(found), len(kept)))
        except Exception as exc:                          # network, parse or HTTP error
            reports.append(SourceReport(source.id, "error", message=f"{type(exc).__name__}: {exc}"[:200]))
    return list(all_items.values()), reports
