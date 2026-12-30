"""Relationships between two columns, each written as a statement that can turn
out wrong. They are found on some rows and tested on others."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats


@dataclass
class Column:
    name: str
    values: np.ndarray  # numbers, or category numbers with -1 for none
    kinds: list[str]  # the categories, empty for a column of numbers


@dataclass
class Hypothesis:
    a: str
    b: str
    kind: str  # rise, higher or oftener
    sign: int
    group: str = ""  # the category of `a` that differs from the others
    value: str = ""  # the category of `b` that is more or less common there
    found: float = 0.0
    chance: float = 1.0
    tested: float = 0.0
    p: float = 1.0
    corrected: float = 1.0
    rows: int = 0

    def text(self) -> str:
        if self.kind == "rise":
            return f"Where {self.a} is higher, {self.b} is {'higher' if self.sign > 0 else 'lower'}"
        if self.kind == "higher":
            return f"{self.b} is {'higher' if self.sign > 0 else 'lower'} where {self.a} is {self.group}"
        return f"{self.b} is {self.value} {'more' if self.sign > 0 else 'less'} often where {self.a} is {self.group}"


def both(a: Column, b: Column, rows: np.ndarray) -> np.ndarray:
    """The rows in which both were measured."""
    there = lambda c: c.values[rows] >= 0 if c.kinds else np.isfinite(c.values[rows])  # noqa: E731
    return rows[there(a) & there(b)]


def measure(h: Hypothesis, a: Column, b: Column, rows: np.ndarray) -> tuple[float, float]:
    """How strong the relationship is on these rows, from -1 to 1, and how
    often chance alone gives one as strong in the direction that was said."""
    x, y = a.values[rows], b.values[rows]
    if h.kind == "rise":
        if len(rows) < 4 or len(np.unique(x)) < 2 or len(np.unique(y)) < 2:
            return 0.0, 1.0
        r = stats.spearmanr(x, y, alternative="greater" if h.sign > 0 else "less")
        return float(r.statistic), float(r.pvalue)
    inside = x == a.kinds.index(h.group)
    n, m = int(inside.sum()), int((~inside).sum())
    if not n or not m:
        return 0.0, 1.0
    if h.kind == "higher":
        u = stats.mannwhitneyu(y[inside], y[~inside], alternative="greater" if h.sign > 0 else "less", method="asymptotic")
        # The chance that one from the group is higher than one from the others, less the chance that it is lower.
        return float(2 * u.statistic / (n * m) - 1), float(u.pvalue)
    is_ = y == b.kinds.index(h.value)
    table = [[int((inside & is_).sum()), int((inside & ~is_).sum())], [int((~inside & is_).sum()), int((~inside & ~is_).sum())]]
    p = stats.fisher_exact(table, alternative="greater" if h.sign > 0 else "less")[1]
    return table[0][0] / n - table[1][0] / m, float(p)


def proposals(a: Column, b: Column, rows: np.ndarray, least: int) -> Hypothesis | None:
    """The clearest statement about two columns on these rows. `least` rows are
    needed in a group."""
    rows = both(a, b, rows)
    if len(rows) < 2 * least:
        return None
    if a.kinds and not b.kinds or not a.kinds and not b.kinds:
        pass
    elif not a.kinds:
        a, b = b, a
    kind = "rise" if not a.kinds else "oftener" if b.kinds else "higher"
    if kind == "rise":
        tries = [Hypothesis(a.name, b.name, kind, 1)]
    else:
        size = np.bincount(a.values[rows].astype(int), minlength=len(a.kinds))
        groups = [g for i, g in enumerate(a.kinds) if size[i] >= least and len(rows) - size[i] >= least]
        # Of two groups or two values, saying it about one says it about the other.
        groups = groups[:1] if len(a.kinds) == 2 else groups
        values = [""] if kind == "higher" else b.kinds[:1] if len(b.kinds) == 2 else b.kinds
        tries = [Hypothesis(a.name, b.name, kind, 1, g, v) for g in groups for v in values]
    best = None
    for h in tries:
        h.found, _ = measure(h, a, b, rows)
        h.sign = 1 if h.found > 0 else -1
        h.chance = min(1.0, 2 * len(tries) * measure(h, a, b, rows)[1])
        if h.found and (best is None or h.chance < best.chance):
            best = h
    return best


def ranks(c: Column, rows: np.ndarray) -> np.ndarray:
    return stats.rankdata(c.values[rows])


def without(y: np.ndarray, c: Column, rows: np.ndarray) -> np.ndarray:
    """What is left of `y` once a third column has explained what it can."""
    if c.kinds:
        group = c.values[rows].astype(int)
        size = np.bincount(group)
        return y - (np.bincount(group, y) / np.maximum(size, 1))[group]
    x = ranks(c, rows) - (len(rows) + 1) / 2
    y = y - y.mean()
    return y - x * float(x @ y) / float(x @ x) if x.any() else y


def explained(h: Hypothesis, columns: dict[str, Column], rows: np.ndarray) -> list[tuple[str, float]]:
    """Columns that take away more than half of a relationship, with what is left of it."""
    a, b, out = columns[h.a], columns[h.b], []

    def signal(c: Column, at: np.ndarray, name: str) -> np.ndarray:
        return (c.values[at] == c.kinds.index(name)).astype(float) if c.kinds else ranks(c, at)

    for c in columns.values():
        if c.name in (h.a, h.b):
            continue
        at = both(a, b, rows)
        at = both(c, c, at)
        if len(at) < 20 or len(at) < 0.8 * h.rows:
            continue
        x, y = signal(a, at, h.group), signal(b, at, h.value)
        if x.std() == 0 or y.std() == 0:
            continue
        plain = float(np.corrcoef(x, y)[0, 1])
        x, y = without(x, c, at), without(y, c, at)
        left = float(np.corrcoef(x, y)[0, 1]) if x.std() > 1e-9 and y.std() > 1e-9 else 0.0
        if abs(left) < abs(plain) / 2 or left * plain < 0:
            out.append((c.name, round(left / plain, 3)))
    return sorted(out, key=lambda x: x[1])
