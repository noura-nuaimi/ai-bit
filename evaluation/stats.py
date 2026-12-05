"""Small statistics used by the evaluation, written out so every number can be checked by hand."""
import math


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion (Wilson score). Works for small samples."""
    if total == 0:
        return 0.0, 0.0
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, centre - half), min(1.0, centre + half)


def cohen_kappa(first: list, second: list) -> float:
    """Agreement between two raters beyond what chance would give (1 = perfect, 0 = chance)."""
    assert len(first) == len(second) and first, "both raters must label the same items"
    total = len(first)
    observed = sum(a == b for a, b in zip(first, second)) / total
    expected = sum((first.count(label) / total) * (second.count(label) / total)
                   for label in set(first) | set(second))
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def rate(successes: int, total: int) -> dict:
    """A proportion with its interval, ready to print."""
    low, high = wilson_interval(successes, total)
    return {"count": successes, "total": total, "rate": successes / total if total else 0.0,
            "ci95": [round(low, 3), round(high, 3)]}


def show(result: dict) -> str:
    return (f"{result['count']}/{result['total']} = {result['rate']:.0%} "
            f"(95% CI {result['ci95'][0]:.0%} to {result['ci95'][1]:.0%})")
