"""The two statistics the radar needs: a two-proportion test and a correction for many tests."""

from __future__ import annotations

import math


def two_proportion_p(x1: int, n1: int, x2: int, n2: int) -> float:
    """Two-sided p-value for "x1 of n1 and x2 of n2 are the same proportion".

    z = (p1 - p2) / sqrt(p (1 - p) (1/n1 + 1/n2)), with p the pooled proportion (x1 + x2) / (n1 + n2).
    The normal approximation is weak when any expected count (n1 p, n1 (1-p), n2 p, n2 (1-p)) is below
    about 5. The radar only tests entities with 30 or more mentions, which keeps clear of that.
    """
    if n1 <= 0 or n2 <= 0 or not (0 <= x1 <= n1 and 0 <= x2 <= n2):
        raise ValueError(f"need 0 <= x <= n and n > 0, got {x1}/{n1} and {x2}/{n2}")
    pooled = (x1 + x2) / (n1 + n2)
    standard_error = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if standard_error == 0:  # nobody or everybody mentions it in both periods
        return 1.0
    z = (x1 / n1 - x2 / n2) / standard_error
    return math.erfc(abs(z) / math.sqrt(2))


def benjamini_hochberg(pvalues: list[float]) -> list[float]:
    """Adjusted p-values, in the input order (the same result as R's `p.adjust(method="BH")`).

    With m tests, the p-value of rank i (smallest first) becomes the smallest p(j) * m / j over j >= i.
    Keeping those below 0.10 means about 10% of the calls kept are expected to be false alarms.
    """
    total = len(pvalues)
    largest_first = sorted(range(total), key=lambda i: pvalues[i], reverse=True)
    adjusted = [1.0] * total
    smallest_so_far = 1.0
    for position, index in enumerate(largest_first):
        rank = total - position
        smallest_so_far = min(smallest_so_far, pvalues[index] * total / rank)
        adjusted[index] = smallest_so_far
    return adjusted
