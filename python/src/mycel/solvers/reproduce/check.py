"""Judges the verdicts from the files. It imports nothing from the solver and uses no statistics
library: sums are exact, and chances come from the incomplete beta and gamma functions."""

from __future__ import annotations

import csv
import itertools
import math
import re
import statistics
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from typing import Any

from mycel.core import Check, Problem


class _No(Exception):
    pass


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if not isinstance(v, list)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str) -> float:
    raw = raw.replace(",", "").strip("$£€ ")
    try:
        value = -float(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else float(raw)
    except ValueError:
        raise _No from None
    if not math.isfinite(value) or "_" in raw:
        raise _No
    return value


def _printed(raw: str) -> tuple[str, Decimal]:
    raw = raw.replace("\u2212", "-").replace(",", "").strip().rstrip("% ")
    sign = raw[0] if raw[0] in "<>" else "="
    return sign, Decimal(raw.lstrip("<>= "))


def _half(d: Decimal) -> float:
    return float(Decimal(5).scaleb(int(d.as_tuple().exponent) - 1))


def _p(kind: str, x: float, a: float = 0, b: float = 0) -> float:
    from scipy.special import betainc, gammaincc

    if kind == "t":
        return float(betainc(a / 2, 0.5, a / (a + x * x)))
    if kind == "z":
        return math.erfc(abs(x) / math.sqrt(2))
    return float(betainc(b / 2, a / 2, b / (b + a * x)) if kind == "f" else gammaincc(a / 2, x / 2))


def _squares(v: list[float]) -> float:
    m = math.fsum(v) / len(v)
    return math.fsum((x - m) ** 2 for x in v)


def _line(x: list[float], y: list[float]) -> float:
    a, b = math.fsum(x) / len(x), math.fsum(y) / len(y)
    return math.fsum((p - a) * (q - b) for p, q in zip(x, y)) / math.sqrt(_squares(x) * _squares(y))


def _ranks(v: list[float]) -> list[float]:
    count, first, at = Counter(v), {}, 1
    for value in sorted(count):
        first[value] = at + (count[value] - 1) / 2
        at += count[value]
    return [first[x] for x in v]


def _pair(v: tuple[float, ...], welch: bool) -> tuple[float, float]:
    n1, m1, s1, n2, m2, s2 = v
    if welch:
        u, w = s1**2 / n1, s2**2 / n2
        return (m1 - m2) / math.sqrt(u + w), (u + w) ** 2 / (u**2 / (n1 - 1) + w**2 / (n2 - 1))
    inside = (s1**2 * (n1 - 1) + s2**2 * (n2 - 1)) / (n1 + n2 - 2)
    return (m1 - m2) / math.sqrt(inside * (n1 + n2) / (n1 * n2)), n1 + n2 - 2


def _size(v: tuple[float, ...], way: str) -> float:
    n1, m1, s1, n2, m2, s2 = v
    if way == "second":
        return (m1 - m2) / s2
    d = (m1 - m2) / math.sqrt((s1**2 * (n1 - 1) + s2**2 * (n2 - 1)) / (n1 + n2 - 2))
    return d * (1 - 3 / (4 * (n1 + n2) - 9)) if way == "hedges" else d


def _signs(ways: list) -> list:
    return ways + [(-c, -b, -a) for a, b, c in ways]


def _tails(ways: list, tails: int = 0) -> list:
    halves = [tuple(x / 2 for x in w) for w in ways]
    return halves if tails == 1 else ways if tails == 2 else ways + halves


def _data(claim: dict[str, str], rows: list[dict[str, str]]) -> tuple[list, int]:
    name = " ".join(claim["statistic"].lower().split())
    column, other, by = (claim.get(c, "").lower() for c in ("column", "with", "by"))
    kind = name.split(" of ")[-1]
    if not rows or any(c and c not in rows[0] for c in (column, other, by)) or name == "p" or kind == "r" and not other or kind in ("f", "chi2") and not by or other and kind not in ("r", "t", "d", "difference"):
        raise _No
    labels = [""]
    if by:
        labels = list(dict.fromkeys(g.strip() for g in claim.get("groups", "").split(";") if g.strip())) or sorted({r[by] for r in rows if r[by]})
        if {r[by] for r in rows} & set(labels) != set(labels):
            raise _No
        rows = [r for r in rows if r[by] in labels]
    full = [r for r in rows if r[column] and (not other or r[other])]
    n = len(full)
    if name in ("count", "percent"):
        hit = sum(not claim.get("equals") or r[column] == claim["equals"] for r in full)
        if not n or name == "percent" and not claim.get("equals"):
            raise _No
        ways = [hit] if name == "count" else [hit * 100 / n, *([hit * 100 / len(rows)] if n < len(rows) else [])]
        return [(float(w),) * 3 for w in ways], n
    if kind == "chi2":
        cells = Counter((r[by], r[column]) for r in full)
        across, down = Counter(r[by] for r in full), Counter(r[column] for r in full)
        if len(labels) < 2 or len(down) < 2 or len(across) < len(labels):
            raise _No
        found = []
        for less in (0.0, 0.5) if len(labels) == len(down) == 2 else (0.0,):
            x = math.fsum(max(0.0, abs(cells[g, v] - across[g] * down[v] / n) - less) ** 2 * n / (across[g] * down[v]) for g in across for v in down)
            found.append(x if name == kind else _p("chi2", x, (len(across) - 1) * (len(down) - 1)))
        return [(x,) * 3 for x in found], n
    y = [_number(r[column]) for r in full]
    if name in ("sum", "mean", "median", "min", "max") and n:
        return [({"sum": math.fsum, "mean": lambda v: math.fsum(v) / n, "median": statistics.median, "min": min, "max": max}[name](y),) * 3], n
    if name in ("sd", "se") and n > 1:
        more = n if name == "se" else 1
        return [(math.sqrt(_squares(y) / k / more),) * 3 for k in (n - 1, n)], n
    if kind == "r" or other:
        z = [_number(r[other]) for r in full]
        gap = [a - b for a, b in zip(y, z)]
        if n < (3 if kind == "r" else 2) or kind == "r" and min(len(set(y)), len(set(z))) < 2 or kind in ("t", "d") and len(set(gap)) < 2:
            raise _No
        if kind == "r":
            found = [_line(y, z), _line(_ranks(y), _ranks(z))]
            if name == kind:
                return [(r,) * 3 for r in found], n
            return _tails([(_p("t", abs(r) * math.sqrt((n - 2) / (1 - r * r)), n - 2) if abs(r) < 1 - 1e-12 else 0.0,) * 3 for r in found]), n
        middle, sd = math.fsum(gap) / n, math.sqrt(_squares(gap) / (n - 1))
        x = middle if kind == "difference" else middle / sd * (math.sqrt(n) if kind == "t" else 1)
        return (_signs([(x,) * 3]) if name == kind else _tails([(_p("t", x, n - 1),) * 3])), n
    parts = [[_number(r[column]) for r in full if not by or r[by] == g] for g in labels]
    if min(map(len, parts)) < 2 or kind != "difference" and all(len(set(p)) < 2 for p in parts):
        raise _No
    if kind == "f":
        inside = math.fsum(map(_squares, parts))
        a, b = len(parts) - 1, n - len(parts)
        if not a:
            raise _No
        x = (_squares(y) - inside) / a / (inside / b)
        return [(x if name == kind else _p("f", x, a, b),) * 3], n
    if len(parts) != 2:
        raise _No
    six = tuple(v for p in parts for v in (len(p), math.fsum(p) / len(p), math.sqrt(_squares(p) / (len(p) - 1))))
    if kind == "difference":
        return _signs([(six[1] - six[4],) * 3]), n
    if kind == "d":
        if not six[5]:
            raise _No
        return _signs([(_size(six, w),) * 3 for w in ("", "hedges", "second")]), n
    tests = [_pair(six, w) for w in (False, True)]
    return (_signs([(t,) * 3 for t, _ in tests]) if name == kind else _tails([(_p("t", t, df),) * 3 for t, df in tests])), n


def _numbers(name: str, raw: str, reported: Decimal) -> list:
    given = {k.strip().lower(): _printed(v)[1] for k, v in (p.split("=", 1) for p in raw.split(";") if p.strip())}
    whole, told, unit = {k: int(v) for k, v in given.items() if k in ("n", "items", "tails")}, Fraction(reported), 2 * Fraction(_half(reported))

    def span(names: str, work: Any) -> tuple[float, float, float]:
        if any(k not in given for k in names.split()):
            raise _No
        sides = []
        for k in names.split():
            v, h = float(given[k]), 0.0 if k[0] == "n" or k.startswith("df") else _half(given[k])
            points = [v + h * s for s in (-1, -0.5, 0, 0.5, 1)] if h else [v]
            sides.append([max(p, 0.0) if k in ("f", "chi2") or k.startswith("sd") else p for p in points] + ([0.0] if v - h < 0 < v + h and h else []))
        found = [work(*c) for c in itertools.product(*sides)]
        return min(found), work(*(float(given[k]) for k in names.split())), max(found)

    if name == "percent" or name == "mean":
        parts = whole.get("n", 0) * (whole.get("items", 0) if name == "mean" else 1)
        scale = 100 if name == "percent" else 1
        if not parts or unit * parts >= scale:
            raise _No
        middle = round(told * parts / scale)
        return [(float(min((Fraction(k * scale, parts) for k in range(middle - 2, middle + 3)), key=lambda v: (abs(v - told), v))),) * 3]
    if name == "sd":
        n = whole.get("n", 0)
        if n < 2 or whole.get("items") != 1 or "mean" not in given:
            raise _No
        told, found = max(told, Fraction(0)), []
        for by in (n - 1, n):
            if told * by * unit >= 1:
                raise _No
            near, h = [], Fraction(_half(given["mean"])) + Fraction(1, 10**9)
            for total in range(math.ceil((Fraction(given["mean"]) - h) * n), math.floor((Fraction(given["mean"]) + h) * n) + 1):
                # From numbers as equal as possible upwards, the sum of squares goes in steps of two.
                squares = sum((total // n + (i < total % n)) ** 2 for i in range(n))
                while True:
                    near.append(math.sqrt(Fraction(squares * n - total * total, n * by)))
                    if near[-1] > told:
                        break
                    squares += 2
            if not near:
                raise _No
            found.append((min(near, key=lambda v: (round(abs(v - float(told)), 12), v)),) * 3)
        return found
    if name.split(" of ")[0] == "p":
        tails = whole.get("tails", 0)
        if "t" in given:
            return _tails([span("t df", lambda x, df: _p("t", x, df))], tails)
        if "z" in given:
            return _tails([span("z", lambda x: _p("z", x))], tails)
        if "r" in given:
            return _tails([span("r n", lambda r, n: 0.0 if abs(r) >= 1 - 1e-12 else _p("t", r * math.sqrt((n - 2) / (1 - r * r)), n - 2))], tails)
        return [span("f df1 df2", lambda x, a, b: _p("f", x, a, b)) if "f" in given else span("chi2 df", lambda x, df: _p("chi2", x, df))]
    six = "n1 mean1 sd1 n2 mean2 sd2"
    if name == "se":
        return [span("sd n", lambda sd, n: sd / math.sqrt(n))]
    if name == "difference":
        return _signs([span("mean1 mean2", lambda a, b: a - b)])
    try:
        if name == "t":
            return _signs([span(six, lambda *v, w=w: _pair(v, w)[0]) for w in (False, True)])
        if name == "d":
            return _signs([span(six, lambda *v, w=w: _size(v, w)) for w in ("", "hedges", "second")])
    except ZeroDivisionError:
        pass
    raise _No


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    claims, alpha = _rows(problem.datasets["claims"]), params["alpha"]
    data = _rows(problem.datasets["data"]) if "data" in problem.datasets else []
    told = solution["claims"]
    if [(r["claim"], r["reported"]) for r in told] != [(c["claim"], c["reported"]) for c in claims]:
        return [Check(name="complete", kind="constraint", passed=False, detail="the claims are not those of the file")]
    checks, wrong, judged, tally = [Check(name="complete", kind="constraint", passed=True, detail=f"all {len(claims)} claims have a verdict")], [], [], Counter()
    for c, r in zip(claims, told):
        name = " ".join(c["statistic"].lower().split())
        sign, reported = _printed(c["reported"])
        try:
            if c.get("column"):
                ways, used = _data(c, data)
            elif c.get("given"):
                ways, used = _numbers(name, c["given"], reported), None
            else:
                raise _No
        except _No:
            tally["not_checked"] += 1
            if r["verdict"] != "cannot check" or any(r[k] is not None for k in ("value", "low", "high", "rows")) and c.get("given") or r["value"] is not None or r["turned"] or not r["note"]:
                judged.append(f"{c['claim']} cannot be checked")
            continue
        value, slack = float(reported), _half(reported) * 1.000001 + 1e-12 * abs(float(reported))
        fits = [(low < value if sign == "<" else high > value if sign == ">" else low <= value + slack and high >= value - slack) for low, _, high in ways]
        at = fits.index(True) if any(fits) else 0
        verdict = "differs" if not any(fits) else "matches" if at == 0 else "matches another way"
        low, middle, high = ways[at]
        if any(r[k] is None or not math.isclose(r[k], v, rel_tol=1e-9, abs_tol=1e-13) for k, v in (("low", low), ("value", middle), ("high", high))) or r["rows"] != used:
            wrong.append(f"{c['claim']} is {middle:.6g}, from {low:.6g} to {high:.6g}")
        turned = False
        if verdict == "differs" and re.match(r"p($| )", name):
            says = "yes" if sign != ">" and value < alpha or sign == "<" and value == alpha else "no" if sign != "<" and value >= alpha else ""
            turned = says == "yes" and low >= alpha or says == "no" and high < alpha
        if r["verdict"] != verdict or r["turned"] != turned:
            judged.append(f"{c['claim']}: {verdict}{', and the conclusion changes' if turned else ''}")
        tally[{"differs": "differ", "matches": "match"}.get(verdict, "other_way")] += 1
        tally["turned"] += turned
    mine = {"claims": len(claims), **{k: tally[k] for k in ("match", "other_way", "differ", "not_checked", "turned")}}
    if solution["totals"] != mine:
        judged.append(f"the totals are {mine}")
    checks.append(Check(name="numbers", kind="independent", passed=not wrong, detail="; ".join(wrong[:3]) or f"{len(claims) - tally['not_checked']} numbers computed again without a statistics library"))
    checks.append(Check(name="verdicts", kind="independent", passed=not judged, detail="; ".join(judged[:3]) or "every verdict follows from the rounding of the reported number"))
    return checks
