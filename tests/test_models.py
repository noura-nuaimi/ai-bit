"""Classifier, ranker and generator tests."""
import json

import numpy as np

from aibit import generator, ranker
from aibit.classifier import EmbeddingClassifier, keyword_category
from conftest import GOOD_ANSWER, LONG_TEXT


def test_classifier_picks_the_closest_description(embedder):
    classifier = EmbeddingClassifier(embedder, {
        "research": "scientific research papers experiments datasets",
        "events": "upcoming conferences summits workshops",
    })
    results = classifier.classify(["Upcoming workshops and summits on robots", "New experiments on datasets in papers"])
    assert [r.category for r in results] == ["events", "research"]


def test_classifier_flags_a_tie_for_review(embedder):
    classifier = EmbeddingClassifier(embedder, {"a": "alpha beta", "b": "alpha gamma"})
    assert classifier.classify(["alpha"])[0].needs_review
    assert not classifier.classify(["beta beta beta"])[0].needs_review


def test_classifier_only_uses_the_categories_the_source_allows(embedder):
    classifier = EmbeddingClassifier(embedder, {
        "events": "conference summit workshop", "trends": "new model release", "global": "government policy law",
    })
    text = ["A summit and workshop about a conference"]
    assert classifier.classify(text)[0].category == "events"
    assert classifier.classify(text, allowed=[["trends", "global"]])[0].category in ("trends", "global")
    assert classifier.classify(text, allowed=[["global"]])[0].category == "global"


def test_classifier_handles_no_stories(embedder):
    assert EmbeddingClassifier(embedder).classify([]) == []


def test_keyword_baseline():
    assert keyword_category("Abu Dhabi launches AI programme") == "arabworld"
    assert keyword_category("We propose a new benchmark") == "research"
    assert keyword_category("Something new in AI") == "trends"


def _candidates(embedder):
    texts = {"health": "hospital doctors medicine patients", "law": "court regulation law policy",
             "chips": "chips hardware processors memory"}
    vectors = embedder.embed(list(texts.values()))
    days = {"health": "2026-12-01", "law": "2026-12-02", "chips": "2026-12-03"}
    return [ranker.Candidate(name, vector, days[name]) for name, vector in zip(texts, vectors)]


def test_new_reader_gets_newest_first(embedder):
    candidates = _candidates(embedder)
    assert ranker.build_profile([], [], []) is None
    assert ranker.rank_for_you(candidates, None) == ["chips", "law", "health"]
    assert ranker.newest_first(candidates, size=2) == ["chips", "law"]


def test_ranking_follows_what_the_reader_liked(embedder):
    candidates = _candidates(embedder)
    liked = embedder.embed(["patients and doctors in a hospital"])
    profile = ranker.build_profile(liked=list(liked), read=[], interests=[])
    assert ranker.rank_for_you(candidates, profile)[0] == "health"


def test_a_like_outweighs_a_read(embedder):
    candidates = _candidates(embedder)
    liked, read = embedder.embed(["law court policy"]), embedder.embed(["chips hardware"])
    profile = ranker.build_profile(liked=list(liked), read=list(read), interests=[])
    assert ranker.rank_for_you(candidates, profile)[0] == "law"
    assert np.isclose(np.linalg.norm(profile), 1.0)


def test_for_you_never_exceeds_six(embedder):
    vectors = embedder.embed([f"story number {i}" for i in range(10)])
    candidates = [ranker.Candidate(str(i), v, f"2026-12-{i + 1:02d}") for i, v in enumerate(vectors)]
    assert len(ranker.rank_for_you(candidates, vectors[0])) == 6


def test_valid_answer_is_accepted():
    result = generator.validate(GOOD_ANSWER, LONG_TEXT)
    assert result.summary and result.has_quiz and result.answer_index == 2


def test_quiz_is_withheld_when_evidence_is_not_in_the_source():
    answer = json.loads(GOOD_ANSWER) | {"evidence": "the model was trained on 400 languages"}
    result = generator.validate(json.dumps(answer), LONG_TEXT)
    assert result.summary and not result.has_quiz
    assert "evidence" in result.quiz_withheld_reason


def test_quiz_is_withheld_for_bad_shapes():
    base = json.loads(GOOD_ANSWER)
    for change in ({"options": ["4", "40"]}, {"options": ["40", "40", "4", "400"]},
                   {"answer_index": 7}, {"answer_index": True}, {"question": None}):
        assert not generator.validate(json.dumps(base | change), LONG_TEXT).has_quiz


def test_broken_json_gives_no_summary_and_no_quiz():
    result = generator.validate("Sure! Here is your summary", LONG_TEXT)
    assert result.summary is None and not result.has_quiz


def test_overlong_summary_is_dropped():
    answer = json.loads(GOOD_ANSWER) | {"summary": "word " * 200}
    assert generator.validate(json.dumps(answer), LONG_TEXT).summary is None


def test_short_source_text_is_never_sent(settings):
    calls = []
    result = generator.generate("Title", "Too short.", settings, call=lambda p, s: calls.append(p))
    assert calls == [] and not result.has_quiz


def test_generate_fills_the_prompt_with_the_source_text(settings):
    prompts = []

    def call(prompt, _settings):
        prompts.append(prompt)
        return GOOD_ANSWER

    result = generator.generate("A title", LONG_TEXT, settings, call=call)
    assert result.has_quiz and "A title" in prompts[0] and LONG_TEXT in prompts[0]


def test_provider_labels(settings):
    assert generator.model_label(settings) == "ollama:test-model"
    assert not generator.provider_is_external(settings)
    settings.llm_provider = "openai"
    assert generator.provider_is_external(settings)
