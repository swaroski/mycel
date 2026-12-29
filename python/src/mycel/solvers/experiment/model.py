"""Differences between averages: Welch's interval, shuffled labels for the
chance figure, Holm's correction, and random-effects pooling of studies."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import stats

BLOCK = 1000


@dataclass
class Comparison:
    outcome: str
    group: str
    control: str
    n: tuple[int, int]
    difference: float
    error: float
    freedom: float
    p: float = 1.0
    corrected: float = 1.0

    def interval(self, level: float) -> tuple[float, float]:
        reach = float(stats.t.ppf((1 + level) / 2, self.freedom)) * self.error
        return self.difference - reach, self.difference + reach

    def detectable(self, level: float) -> float:
        """The true difference that a study of this size finds four times out of five."""
        return float(stats.t.ppf((1 + level) / 2, self.freedom) + stats.t.ppf(0.8, self.freedom)) * self.error


def compare(outcome: str, group: str, control: str, a: np.ndarray, b: np.ndarray, paired: bool) -> Comparison:
    # Taken from a common point first, so that long numbers keep their last digits.
    zero = b[0]
    a, b = a - zero, b - zero
    if paired:
        d = a - b
        return Comparison(outcome, group, control, (len(d), len(d)), float(d.mean()), float(d.std(ddof=1) / math.sqrt(len(d))), len(d) - 1)
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    freedom = (va + vb) ** 2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1)) if va + vb else len(a) + len(b) - 2
    return Comparison(outcome, group, control, (len(a), len(b)), float(a.mean() - b.mean()), math.sqrt(va + vb), float(freedom))


def _t(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    error = np.sqrt(a.var(axis=1, ddof=1) / a.shape[1] + b.var(axis=1, ddof=1) / b.shape[1])
    return np.divide(np.abs(a.mean(axis=1) - b.mean(axis=1)), error, out=np.zeros(len(a)), where=error > 0)


def shuffled(c: Comparison, a: np.ndarray, b: np.ndarray, paired: bool, shuffles: int, rng: np.random.Generator) -> float:
    """How often labels dealt at random give a difference at least this clear."""
    if c.error == 0:
        return 1.0 if c.difference == 0 else 1 / (shuffles + 1)
    seen, hits, zero = abs(c.difference) / c.error * (1 - 1e-9), 0, b[0]
    both = a - b if paired else np.concatenate([a, b]) - zero
    for first in range(0, shuffles, BLOCK):
        rows = min(BLOCK, shuffles - first)
        if paired:
            d = rng.choice((-1.0, 1.0), size=(rows, len(both))) * both
            error = d.std(axis=1, ddof=1) / math.sqrt(len(both))
            hits += int((np.divide(np.abs(d.mean(axis=1)), error, out=np.full(rows, np.inf), where=error > 0) >= seen).sum())
        else:
            mixed = rng.permuted(np.broadcast_to(both, (rows, len(both))), axis=1)
            hits += int((_t(mixed[:, : len(a)], mixed[:, len(a) :]) >= seen).sum())
    return (hits + 1) / (shuffles + 1)


def holm(comparisons: list[Comparison]) -> None:
    largest = 0.0
    for i, c in enumerate(sorted(comparisons, key=lambda c: c.p)):
        largest = max(largest, min(1.0, c.p * (len(comparisons) - i)))
        c.corrected = largest


def variance(groups: list[np.ndarray]) -> dict[str, float]:
    """One-way analysis of variance."""
    zero = groups[0][0]
    groups = [g - zero for g in groups]
    # A second pass on what is left after the average removes the rounding of the first.
    everything = np.concatenate(groups)
    middle = everything.mean()
    groups = [g - middle for g in groups]
    total = np.concatenate(groups).mean()
    means = [g.mean() + (g - g.mean()).mean() for g in groups]
    between = math.fsum(len(g) * (m - total) ** 2 for g, m in zip(groups, means))
    within = math.fsum(float(x) for g, m in zip(groups, means) for x in (g - m) ** 2)
    k, n = len(groups), len(everything)
    f = between / (k - 1) / (within / (n - k)) if within else math.inf
    return {"f": f, "between": k - 1, "within": n - k, "p": float(stats.f.sf(f, k - 1, n - k))}


def pool(studies: list[tuple[float, float]], level: float) -> dict[str, float]:
    """Random effects after DerSimonian and Laird: studies may differ in truth."""
    w = [1 / e**2 for _, e in studies]
    fixed = math.fsum(a * d for a, (d, _) in zip(w, studies)) / math.fsum(w)
    q = math.fsum(a * (d - fixed) ** 2 for a, (d, _) in zip(w, studies))
    k = len(studies)
    apart = max(0.0, (q - (k - 1)) / (math.fsum(w) - math.fsum(a * a for a in w) / math.fsum(w)))
    v = [1 / (e**2 + apart) for _, e in studies]
    middle = math.fsum(a * d for a, (d, _) in zip(v, studies)) / math.fsum(v)
    error = 1 / math.sqrt(math.fsum(v))
    reach = float(stats.norm.ppf((1 + level) / 2)) * error
    return {"difference": middle, "standard_error": error, "low": middle - reach, "high": middle + reach, "between_studies": apart, "q": q, "disagreement": max(0.0, 1 - (k - 1) / q) if q else 0.0, "p_disagreement": float(stats.chi2.sf(q, k - 1))}
