"""Text embeddings: turn a piece of text into a vector so texts can be compared.

The real embedder is a pretrained multilingual MiniLM sentence encoder that runs
on the CPU. The classifier and the ranker only need the `embed` method, so tests
use a small deterministic embedder and never download a model.
"""
import hashlib
import os
import re
from typing import Protocol

import numpy as np


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> np.ndarray:
        """Return one unit-length row vector per text."""


def _normalise(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


class MiniLMEmbedder:
    """Pretrained sentence encoder loaded through fastembed (ONNX, CPU only)."""

    def __init__(self, model_name: str):
        self.model_name = model_name
        self._model = None        # loaded on first use, so the server starts in seconds

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        if self._model is None:
            from fastembed import TextEmbedding   # imported here so tests do not need the model
            # AIBIT_MODEL_CACHE lets the hosted image ship with the model already downloaded.
            self._model = TextEmbedding(self.model_name, cache_dir=os.environ.get("AIBIT_MODEL_CACHE"))
        return _normalise(np.array(list(self._model.embed(texts)), dtype=np.float32))


class HashingEmbedder:
    """Bag-of-words embedder for tests: texts sharing words get similar vectors."""

    def __init__(self, size: int = 256):
        self.size = size

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors = np.zeros((len(texts), self.size), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                index = int(hashlib.md5(word.encode()).hexdigest(), 16) % self.size
                vectors[row, index] += 1.0
        return _normalise(vectors)
