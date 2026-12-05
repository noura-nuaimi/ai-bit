"""Assign each story to one of the seven AI Bit categories.

Two classifiers share the same interface so they can be compared:

* EmbeddingClassifier - compares the story with a written description of each
  category using the sentence encoder and picks the closest one.
* keyword_category    - a simple rule-based baseline used in the evaluation.
"""
import re
from dataclasses import dataclass

import numpy as np

from .embeddings import Embedder

# One description per category. The classifier never sees training labels;
# changing a description changes the behaviour, so these are versioned with the code.
CATEGORY_DESCRIPTIONS = {
    "trends": "New AI models, model releases, benchmarks, breakthroughs and the direction of artificial intelligence technology.",
    "tools": "AI tools, apps, products, software libraries, open-source model releases and developer platforms people can use.",
    "enterprise": "Companies and organisations adopting AI in business: partnerships, investment, deployment, productivity, industry and the workforce.",
    "global": "AI policy, regulation, government strategy, international cooperation, safety, ethics and society around the world.",
    "events": "Upcoming AI conferences, summits, workshops, exhibitions, webinars and calls for participation with dates and venues.",
    "research": "Scientific research papers and preprints: methods, experiments, datasets, algorithms and academic results in machine learning.",
    "arabworld": "Artificial intelligence in the United Arab Emirates, Abu Dhabi, Dubai, Saudi Arabia, the Gulf and the Arab world, including Arabic language AI.",
}

# Below this gap between the best and second-best category the story is marked for review.
REVIEW_MARGIN = 0.03

KEYWORD_RULES = [
    ("arabworld", r"\bUAE\b|emirat|abu dhabi|dubai|saudi|qatar|gulf|arab|MBZUAI|\bG42\b|egypt|jordan"),
    ("events", r"conference|summit|workshop|webinar|exhibition|festival|\bexpo\b|register now|call for papers"),
    ("research", r"arxiv|\bpaper\b|preprint|we propose|\bstudy\b|researchers|dataset|benchmark|experiments"),
    ("tools", r"\btool\b|\bapp\b|open[- ]source|library|\bSDK\b|\bAPI\b|plugin|hugging face|releases? "),
    ("enterprise", r"compan(y|ies)|enterprise|business|partnership|invest|startup|customers|workforce|industry"),
    ("global", r"government|regulat|policy|minister|\bEU\b|commission|law|treaty|safety institute|national"),
]


@dataclass
class Classification:
    category: str
    confidence: float      # similarity to the chosen category
    needs_review: bool     # True when two categories were almost equally close


class EmbeddingClassifier:
    def __init__(self, embedder: Embedder, descriptions: dict[str, str] = CATEGORY_DESCRIPTIONS):
        self.embedder = embedder
        self.categories = list(descriptions)
        self.category_vectors = embedder.embed([descriptions[c] for c in self.categories])

    def classify_vectors(self, story_vectors: np.ndarray,
                         allowed: list[list[str]] | None = None) -> list[Classification]:
        """Classify stories that have already been embedded.

        `allowed[i]` lists the categories story i may receive (the source register
        sets this). Without it every category is a candidate.
        """
        results = []
        if len(story_vectors) == 0:
            return results
        scores = story_vectors @ self.category_vectors.T      # cosine similarity
        for index, row in enumerate(scores):
            options = allowed[index] if allowed and allowed[index] else self.categories
            ranked = sorted(options, key=lambda c: row[self.categories.index(c)], reverse=True)
            best = row[self.categories.index(ranked[0])]
            second = row[self.categories.index(ranked[1])] if len(ranked) > 1 else -1.0
            results.append(Classification(
                category=ranked[0],
                confidence=float(best),
                needs_review=bool(best - second < REVIEW_MARGIN),
            ))
        return results

    def classify(self, texts: list[str], allowed: list[list[str]] | None = None) -> list[Classification]:
        return self.classify_vectors(self.embedder.embed(texts), allowed)


def keyword_category(text: str) -> str:
    """Baseline: the first rule that matches wins; anything else is an AI trend."""
    for category, pattern in KEYWORD_RULES:
        if re.search(pattern, text, re.IGNORECASE):
            return category
    return "trends"
