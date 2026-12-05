"""Shared test helpers. No test touches the network or downloads a model."""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from aibit.config import Settings
from aibit.db import Storage
from aibit.embeddings import HashingEmbedder
from aibit.sources import Source

NOW = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)      # 12:00 in Dubai

LONG_TEXT = ("Researchers at the Example Institute trained a language model on 40 languages. "
             "The model answers questions in Arabic and English and was tested on three benchmarks. "
             "The team reports that the model uses half the memory of earlier systems.")

RSS = f"""<rss version="2.0"><channel><title>Test feed</title>
<item><title>New AI language model released</title><link>https://example.org/a</link>
  <pubDate>Fri, 04 Dec 2026 06:00:00 +0000</pubDate>
  <description>&lt;p&gt;{LONG_TEXT}&lt;/p&gt;&lt;script&gt;bad()&lt;/script&gt;</description></item>
<item><title>Old AI story</title><link>https://example.org/old</link>
  <pubDate>Fri, 04 Dec 2020 06:00:00 +0000</pubDate><description>artificial intelligence</description></item>
<item><title>AI story with unsafe link</title><link>javascript:alert(1)</link>
  <pubDate>Fri, 04 Dec 2026 06:00:00 +0000</pubDate><description>x</description></item>
<item><title>Football results</title><link>https://example.org/sport</link>
  <pubDate>Fri, 04 Dec 2026 05:00:00 +0000</pubDate><description>The team won.</description></item>
<item><title>Machine learning helps hospitals</title><link>https://example.org/b</link>
  <pubDate>Thu, 03 Dec 2026 06:00:00 +0000</pubDate><description>{LONG_TEXT}</description></item>
</channel></rss>""".encode()

HF_JSON = json.dumps([
    {"id": "tiiuae/Falcon-Test", "createdAt": "2026-12-03T10:00:00.000Z", "pipeline_tag": "text-generation"},
    {"id": "tiiuae/no-date"},
]).encode()

GOOD_ANSWER = json.dumps({
    "summary": "Researchers trained a language model on 40 languages. It uses half the memory of earlier systems.",
    "question": "How many languages was the model trained on?",
    "options": ["4", "14", "40", "400"],
    "answer_index": 2,
    "evidence": "trained a language model on 40 languages",
})


def make_source(**changes) -> Source:
    values = dict(
        id="open", name="Open Source", region="Test", access_type="rss",
        endpoint="https://example.org/feed", access_evidence="https://example.org/terms",
        licence="CC BY 4.0", reuse_evidence="https://example.org/terms",
        attribution="From Open Source (CC BY 4.0).", checked_on="2026-12-04",
        allow_excerpt=True, allow_summary=True, allow_quiz=True, allow_external_model=True,
        categories=["trends", "research", "global"],
    )
    values.update(changes)
    return Source(**values)


def make_settings(tmp_path: Path, **changes) -> Settings:
    values = dict(
        data_dir=tmp_path, timezone="Asia/Dubai", edition_time="06:00", llm_provider="ollama",
        ollama_url="http://127.0.0.1:11434", ollama_model="test-model", openai_api_key="",
        openai_model="test-openai", embedding_model="test", max_per_source=6, window_days=7,
        spread_days=1,              # most tests look at one edition; the spreading rule has its own test
    )
    values.update(changes)
    return Settings(**values)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture
def storage():
    return Storage(":memory:")


@pytest.fixture
def embedder():
    return HashingEmbedder()
