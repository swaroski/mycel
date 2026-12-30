"""Statistics from data or from printed numbers. Each function gives the usual way first, then the
variants that papers use without saying so, as (way, lowest, value, highest)."""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import numpy as np

Way = tuple[str, float, float, float]
TWO, ONE = "two-sided", "one-sided"
ONE_GROUP = ("count", "percent", "sum", "mean", "median", "sd", "se", "min", "max")
KNOWN = (*ONE_GROUP, "difference", "d", "t", "f", "r", "chi2", "p", "p of t", "p of f", "p of r", "p of chi2")
WHOLE = {"n", "n1", "n2", "items", "tails", "df1"}
GIVEN = {*WHOLE, "t", "f", "z", "chi2", "r", "df", "df2", "mean", "mean1", "mean2", "sd", "sd1", "sd2"}


class Cannot(Exception):
    """Why a claim cannot be checked."""


def half(number: Decimal) -> float:
    """Half a unit of the last decimal."""
    return 0.5 * 10.0 ** int(number.as_tuple().exponent)


def p_value(kind: str, x: float, df: float = 0, df2: float = 0) -> float:
    from scipy import stats

    if kind == "t":
        return float(2 * stats.t.sf(abs(x), df))
    if kind == "z":
        return float(2 * stats.norm.sf(abs(x)))
    return float(stats.f.sf(x, df, df2) if kind == "f" else stats.chi2.sf(x, df))


def _exact(way: str, value: float) -> Way:
    return way, value, value, value


def _both_signs(ways: list[Way]) -> list[Way]:
    return ways + [(f"{way}, groups the other way round".removeprefix(", "), -high, -value, -low) for way, low, value, high in ways]


def _sides(ways: list[Way], tails: float | None = None) -> list[Way]:
    one = [(f"{ONE}, {way}".removesuffix(", "), low / 2, value / 2, high / 2) for way, low, value, high in ways]
    two = [(f"{TWO}, {way}".removesuffix(", "), low, value, high) for way, low, value, high in ways]
    return one if tails == 1 else two if tails == 2 else two + one


def _two_groups(n1: float, m1: float, s1: float, n2: float, m2: float, s2: float) -> dict[str, tuple[float, float]]:
    """The t and its degrees of freedom, with equal and with unequal spread."""
    a, b = s1 * s1 / n1, s2 * s2 / n2
    pooled = ((n1 - 1) * s1 * s1 + (n2 - 1) * s2 * s2) / (n1 + n2 - 2)
    if a + b == 0:
        raise Cannot("the values do not vary")
    return {"": ((m1 - m2) / math.sqrt(pooled * (1 / n1 + 1 / n2)), n1 + n2 - 2), "Welch": ((m1 - m2) / math.sqrt(a + b), (a + b) ** 2 / (a * a / (n1 - 1) + b * b / (n2 - 1)))}


def _effect(n1: float, m1: float, s1: float, n2: float, m2: float, s2: float) -> dict[str, float]:
    pooled = math.sqrt(((n1 - 1) * s1 * s1 + (n2 - 1) * s2 * s2) / (n1 + n2 - 2))
    if pooled == 0 or s2 == 0:
        raise Cannot("the values do not vary")
    d = (m1 - m2) / pooled
    return {"": d, "Hedges' correction": d * (1 - 3 / (4 * (n1 + n2) - 9)), "spread of the second group": (m1 - m2) / s2}


def from_data(statistic: str, groups: list[Any], second: list[Any] | None, empty: int) -> list[Way]:
    """`groups` holds the values of each group, `second` those of the other column."""
    from scipy import stats

    kind = statistic.removeprefix("p of ")
    if kind == "chi2":
        table = np.array(groups, dtype=float)
        if min(table.shape) < 2 or (table.sum(axis=0) == 0).any() or (table.sum(axis=1) == 0).any():
            raise Cannot("a table needs two rows and two columns with something in them")
        ways = []
        for way, correct in (("", False), ("Yates' correction", True))[: 2 if table.shape == (2, 2) else 1]:
            x, p, _, _ = stats.chi2_contingency(table, correction=correct)
            ways.append(_exact(way, float(p if statistic != kind else x)))
        return ways
    one = np.array(groups[0], dtype=float)
    if statistic in ONE_GROUP and len(one) < (2 if statistic in ("sd", "se") else 1):
        raise Cannot("there are too few values")
    if statistic in ("sd", "se"):
        by = math.sqrt(len(one)) if statistic == "se" else 1.0
        return [_exact("", float(one.std(ddof=1)) / by), _exact("divided by n, not n - 1", float(one.std()) / by)]
    if statistic == "percent":  # 1 for every row that has the value, 0 for every other
        return [_exact("", float(one.mean() * 100)), *([_exact("of all rows, empty ones too", float(one.sum() * 100 / (len(one) + empty)))] if empty else [])]
    if statistic in ONE_GROUP:
        simple = {"count": np.sum, "sum": np.sum, "mean": np.mean, "median": np.median, "min": np.min, "max": np.max}
        return [_exact("", float(simple[statistic](one)))]
    if min(len(g) for g in groups) < (3 if kind == "r" else 2):
        raise Cannot("there are too few values")
    if kind == "f":
        if len(groups) < 2:
            raise Cannot("this needs two groups or more")
        if all(np.ptp(g) == 0 for g in groups):
            raise Cannot("the values do not vary")
        x, p = stats.f_oneway(*groups)
        return [_exact("", float(p if statistic != kind else x))]
    if kind == "r":
        two = np.array(second, dtype=float)
        if np.ptp(one) == 0 or np.ptp(two) == 0:
            raise Cannot("the values do not vary")
        found = {"": float(stats.pearsonr(one, two)[0]), "Spearman": float(stats.spearmanr(one, two)[0])}
        if statistic == kind:
            return [_exact(way, r) for way, r in found.items()]
        return _sides([_exact(way, p_from_r(r, len(one))) for way, r in found.items()])
    if second is not None:
        gap = one - np.array(second, dtype=float)
        if statistic == "difference":
            return _both_signs([_exact("", float(gap.mean()))])
        if np.ptp(gap) == 0:
            raise Cannot("the differences do not vary")
        if statistic == "d":
            return _both_signs([_exact("", float(gap.mean() / gap.std(ddof=1)))])
        t, p = stats.ttest_1samp(gap, 0)
        return _both_signs([_exact("", float(t))]) if statistic == kind else _sides([_exact("", float(p))])
    if len(groups) != 2:
        raise Cannot(f"this needs two groups, and there are {len(groups)}")
    two = np.array(groups[1], dtype=float)
    if statistic == "difference":
        return _both_signs([_exact("", float(one.mean() - two.mean()))])
    six = (len(one), float(one.mean()), float(one.std(ddof=1)), len(two), float(two.mean()), float(two.std(ddof=1)))
    if statistic == "d":
        return _both_signs([_exact(way, d) for way, d in _effect(*six).items()])
    tests = _two_groups(*six)
    if statistic == kind:
        return _both_signs([_exact(way, t) for way, (t, _) in tests.items()])
    return _sides([_exact(way, p_value("t", t, df)) for way, (t, df) in tests.items()])


def p_from_r(r: float, n: float) -> float:
    return 0.0 if abs(r) >= 1 - 1e-12 else p_value("t", r * math.sqrt((n - 2) / (1 - r * r)), n - 2)


def _spread(names: list[str], given: dict[str, Decimal], work: Callable[..., float]) -> tuple[float, float, float]:
    """The lowest, the plain and the highest result when every printed number may be off by its rounding."""
    choices = []
    for name in names:
        v, h = float(given[name]), 0.0 if name in WHOLE or name.startswith("df") else half(given[name])
        low, high = v - h, v + h
        if name in ("f", "chi2") or name.startswith("sd"):
            low = max(low, 0.0)
        choices.append(sorted({low, v, high, *([0.0] if low < 0 < high else [])}))
    results = [work(*c) for c in itertools.product(*choices)]
    return min(results), work(*(float(given[n]) for n in names)), max(results)


def _need(given: dict[str, Decimal], *names: str) -> list[str]:
    if missing := [n for n in names if n not in given]:
        raise Cannot(f"`given` lacks {', '.join(missing)}")
    return list(names)


def from_numbers(statistic: str, given: dict[str, Decimal], reported: Decimal) -> list[Way]:
    n, unit, told = int(given.get("n", 0)), 2 * half(reported), float(reported)
    if statistic.startswith("p"):
        if statistic == "percent":
            return [_exact("", _nearest(told / 100, int(given[_need(given, "n")[0]]), unit / 100) * 100)]
        tails = float(given["tails"]) if "tails" in given else None
        for kind in ("t", "z", "r"):
            if kind in given:
                names = _need(given, kind, *({"t": ["df"], "z": [], "r": ["n"]}[kind]))
                work = (lambda r, n: p_from_r(r, n)) if kind == "r" else (lambda x, df=0.0, kind=kind: p_value(kind, x, df))
                return _sides([("", *_spread(names, given, work))], tails)
        if "f" in given:
            return [("", *_spread(_need(given, "f", "df1", "df2"), given, lambda x, a, b: p_value("f", x, a, b)))]
        if "chi2" in given:
            return [("", *_spread(_need(given, "chi2", "df"), given, lambda x, df: p_value("chi2", x, df)))]
        raise Cannot("`given` lacks the t, f, z, r or chi2 that the p belongs to")
    if statistic in ("t", "d", "difference"):
        if statistic == "difference":
            return _both_signs([("", *_spread(_need(given, "mean1", "mean2"), given, lambda a, b: a - b))])
        six = _need(given, "n1", "mean1", "sd1", "n2", "mean2", "sd2")
        ways = ("", "Welch") if statistic == "t" else ("", "Hedges' correction", "spread of the second group")
        return _both_signs([(way, *_spread(six, given, (lambda *v, way=way: _two_groups(*v)[way][0]) if statistic == "t" else (lambda *v, way=way: _effect(*v)[way]))) for way in ways])
    if statistic == "se":
        return [("", *_spread(_need(given, "sd", "n"), given, lambda sd, n: sd / math.sqrt(n)))]
    if statistic == "mean":
        _need(given, "n", "items")
        return [_exact("", _nearest(told, n * int(given["items"]), unit))]
    if statistic == "sd":
        _need(given, "n", "mean", "items")
        if given["items"] != 1 or n < 2:
            raise Cannot("this test needs items=1 and at least two answers")
        return [_exact("", _nearest_sd(told, unit, n, given["mean"], n - 1)), _exact("divided by n, not n - 1", _nearest_sd(told, unit, n, given["mean"], n))]
    raise Cannot(f"{statistic} cannot be computed from numbers alone")


def _nearest(told: float, parts: int, unit: float) -> float:
    """The nearest value that a total of whole numbers can have."""
    if parts * unit >= 1:
        raise Cannot("with so many answers every number with these decimals is possible")
    low = math.floor(told * parts)
    return min((low / parts, (low + 1) / parts), key=lambda v: (round(abs(v - told), 12), v))


def _nearest_sd(told: float, unit: float, n: int, mean: Decimal, by: int) -> float:
    """The nearest spread of n whole numbers with this mean. Their squares add up to a whole number
    that is odd when their sum is odd, and no smaller than for numbers as equal as possible."""
    if told > 0 and told * by * unit >= 1:
        raise Cannot("with so many answers every number with these decimals is possible")
    told, middle, h, best = max(told, 0.0), float(mean), half(mean) + 1e-9, math.inf
    for total in range(math.ceil((middle - h) * n), math.floor((middle + h) * n) + 1):
        each, more = divmod(total, n)
        least = (n - more) * each**2 + more * (each + 1) ** 2
        low = math.floor(told * told * by + total * total / n)
        low -= (low - total) % 2
        for squares in (low, low + 2):
            sd = math.sqrt((max(squares, least) * n - total * total) / (n * by))
            best = min(best, sd, key=lambda v: (round(abs(v - told), 12), v))
    if best == math.inf:
        raise Cannot(f"no whole numbers have the mean {mean} with n={n}, so check the mean first")
    return best
