"""Choose the For You stories for one reader.

The reader profile is a single vector: a weighted average of the stories the
reader liked and read, plus the descriptions of the categories they chose as
interests. Unread stories in today's edition are ranked by similarity to it.

`newest_first` is the non-personalised baseline the proposal compares against.
"""
from dataclasses import dataclass

import numpy as np

FOR_YOU_SIZE = 6

# An explicit signal counts more than a passive one.
WEIGHT_LIKE = 3.0
WEIGHT_INTEREST = 2.0
WEIGHT_READ = 1.0


@dataclass
class Candidate:
    story_id: str
    vector: np.ndarray
    published: str        # ISO timestamp, used by the baseline and to break ties


def build_profile(liked: list[np.ndarray], read: list[np.ndarray],
                  interests: list[np.ndarray]) -> np.ndarray | None:
    """Return the reader's profile vector, or None when nothing is known yet."""
    parts = [(WEIGHT_LIKE, v) for v in liked]
    parts += [(WEIGHT_READ, v) for v in read]
    parts += [(WEIGHT_INTEREST, v) for v in interests]
    if not parts:
        return None
    profile = sum(weight * vector for weight, vector in parts)
    norm = np.linalg.norm(profile)
    return profile / norm if norm else None


def newest_first(candidates: list[Candidate], size: int = FOR_YOU_SIZE) -> list[str]:
    """Baseline: the most recently published stories."""
    ordered = sorted(candidates, key=lambda c: c.published, reverse=True)
    return [c.story_id for c in ordered[:size]]


def rank_for_you(candidates: list[Candidate], profile: np.ndarray | None,
                 size: int = FOR_YOU_SIZE) -> list[str]:
    """Personalised picks. A new reader with no profile gets the newest stories."""
    if profile is None:
        return newest_first(candidates, size)
    scored = [(float(c.vector @ profile), c.published, c.story_id) for c in candidates]
    scored.sort(reverse=True)
    return [story_id for _, _, story_id in scored[:size]]
