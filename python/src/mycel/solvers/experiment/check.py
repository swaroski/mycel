"""Judges an analysis from the files. It imports nothing from the solver, adds
up in exact fractions, and has its own t distribution."""

from __future__ import annotations

import csv
import math
import random
from fractions import Fraction
from statistics import NormalDist
from typing import Any

from mycel.core import Check, Problem

SHUFFLES = 2000


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _exact(raw: str) -> Fraction:
    raw = raw.replace(",", "").strip("$£€ ")
    return -Fraction(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else Fraction(raw)


def _beta(a: float, b: float, x: float) -> float:
    """The regularized incomplete beta function, by its continued fraction."""
    if x <= 0 or x >= 1:
        return float(x >= 1)
    if x > (a + 1) / (a + b + 2):
        return 1 - _beta(b, a, 1 - x)
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)) / a
    c, d = 1.0, 1 / (1 - (a + b) * x / (a + 1))
    f = d
    for m in range(1, 500):
        for top in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)), -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d, c = 1 / (1 + top * d), 1 + top / c
            f *= c * d
        if abs(c * d - 1) < 1e-14:
            break
    return front * f


def _reach(level: float, freedom: float) -> float:
    """How many standard errors a two-sided interval stretches."""
    low, high = 0.0, 1e4
    for _ in range(200):
        t = (low + high) / 2
        inside = 1 - _beta(freedom / 2, 0.5, freedom / (freedom + t * t))
        low, high = (t, high) if inside < level else (low, t)
    return low


def _spread(values: list[Fraction]) -> tuple[Fraction, Fraction]:
    mean = sum(values) / len(values)
    return mean, sum((v - mean) ** 2 for v in values) / (len(values) - 1)


def _clear(a: list[float], b: list[float]) -> float:
    ma, mb = math.fsum(a) / len(a), math.fsum(b) / len(b)
    error = math.sqrt(math.fsum((v - ma) ** 2 for v in a) / (len(a) - 1) / len(a) + math.fsum((v - mb) ** 2 for v in b) / (len(b) - 1) / len(b))
    return abs(ma - mb) / error if error else 0.0


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    rows, level = _rows(problem.datasets["measurements"]), params["confidence"]
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-12)  # noqa: E731
    paired = any(r.get("unit") for r in rows)
    names = list(dict.fromkeys(r["group"] for r in rows))
    outcomes = params["outcomes"] or [c for c in rows[0] if c not in ("group", "unit")]
    values: dict[tuple[str, str], list[Fraction]] = {}
    for o in outcomes:
        cells = {g: {r["unit"] if paired else i: _exact(r[o]) for i, r in enumerate(rows) if r["group"] == g and r.get(o)} for g in names}
        for g in names:
            keep = [u for u in cells[names[0]] if all(u in c for c in cells.values())] if paired else cells[g]
            values[o, g] = [cells[g][u] for u in keep]
    said = {(c["outcome"], c["group"], c["control"]): c for c in solution["comparisons"]}
    control = params["control"]
    wanted = {(o, g, control) for o in outcomes for g in names if g != control} if control else {(o, b, a) for o in outcomes for i, a in enumerate(names) for b in names[i + 1 :]}
    checks = [_check("complete", [f"{len(wanted ^ said.keys())} comparisons are missing or not asked for"] if wanted != said.keys() else [], f"all {len(wanted)} comparisons are reported, whatever they show", "constraint")]
    if wanted != said.keys():
        return checks

    broken = []
    for g in solution["groups"]:
        v = values[g["outcome"], g["group"]]
        mean, var = _spread(v)
        if g["n"] != len(v) or not near(float(mean), g["average"]) or not near(math.sqrt(var), g["deviation"]):
            broken.append(f"{g['outcome']} of {g['group']} is not as told")
    checks.append(_check("averages", broken, f"{len(solution['groups'])} averages and spreads added up again in exact fractions"))

    broken, errors, chances = [], {}, random.Random(problem.seed + 7919)
    off = []
    for key, c in said.items():
        a, b = values[key[0], key[1]], values[key[0], key[2]]
        if paired:
            mean, var = _spread([x - y for x, y in zip(a, b)])
            share, freedom = var / len(a), Fraction(len(a) - 1)
        else:
            (ma, va), (mb, vb) = _spread(a), _spread(b)
            va, vb = va / len(a), vb / len(b)
            mean, share = ma - mb, va + vb
            freedom = share**2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1)) if share else Fraction(len(a) + len(b) - 2)
        error = errors[key] = math.sqrt(share)
        reach = _reach(level, float(freedom)) * error
        if not all(near(x, y) for x, y in ((float(mean), c["difference"]), (float(mean) - reach, c["low"]), (float(mean) + reach, c["high"]))):
            broken.append(f"{key[1]} against {key[2]} on {key[0]} is {float(mean):.6g} ± {reach:.4g}")
        # Shuffled again, with the randomness of both runs allowed for.
        fa, fb = [float(x - b[0]) for x in a], [float(x - b[0]) for x in b]
        shuffles = max(200, min(SHUFFLES, 40_000_000 // (len(said) * (len(a) + len(b)))))
        if error:
            seen, hits = abs(float(mean)) / error * (1 - 1e-9), 0
            if paired:
                gaps = [x - y for x, y in zip(fa, fb)]
                for _ in range(shuffles):
                    d = [g if chances.random() < 0.5 else -g for g in gaps]
                    m = math.fsum(d) / len(d)
                    e = math.sqrt(math.fsum((x - m) ** 2 for x in d) / (len(d) - 1) / len(d))
                    hits += not e or abs(m) / e >= seen
            else:
                both = fa + fb
                for _ in range(shuffles):
                    chances.shuffle(both)
                    hits += _clear(both[: len(fa)], both[len(fa) :]) >= seen
            again = (hits + 1) / (shuffles + 1)
            middle = max(again, c["p"])
            if abs(again - c["p"]) > 4.5 * math.sqrt(middle * (1 - middle) * (1 / shuffles + 1 / params["shuffles"])) + 2 / shuffles:
                off.append(f"{key[1]} against {key[2]} on {key[0]}: {again:.4f}, not {c['p']}")
    checks.append(_check("differences", broken, f"{len(said)} differences and intervals computed again"))
    checks.append(_check("chance", off, f"{len(said)} chance figures drawn again with other shuffles", "simulation"))

    broken, largest, alpha, m = [], 0.0, 1 - level, params["matters_from"]
    for i, c in enumerate(sorted(said.values(), key=lambda c: c["p"])):
        largest = max(largest, min(1.0, c["p"] * (len(said) - i)))
        if abs(largest - c["p_corrected"]) > 1e-5 * len(said):
            broken.append(f"{c['group']} on {c['outcome']} is {largest:.5f} after correction")
        if m is not None and -m < c["low"] and c["high"] < m:
            right = "no difference that matters"
        else:
            right = ("higher" if c["difference"] > 0 else "lower") if c["p_corrected"] <= alpha else "no difference shown"
        if c["answer"] != right:
            broken.append(f"{c['group']} on {c['outcome']} should read {right}")
    checks.append(_check("correction", broken, f"every answer follows from its figures, corrected for {len(said)} comparisons"))

    if "variance" in solution:
        broken = []
        for v in solution["variance"]:
            groups = [values[v["outcome"], g] for g in names]
            n, mean = sum(map(len, groups)), sum(sum(g) for g in groups) / sum(map(len, groups))
            between = sum(len(g) * (_spread(g)[0] - mean) ** 2 for g in groups) / (len(groups) - 1)
            within = sum(_spread(g)[1] * (len(g) - 1) for g in groups) / (n - len(groups))
            if within and not near(float(between / within), v["f"]):
                broken.append(f"F of {v['outcome']} is {float(between / within):.8g}, not {v['f']:.8g}")
        checks.append(_check("variance", broken, "the comparison of all groups at once was computed again in exact fractions"))
    if "earlier" in problem.datasets:
        c = next(iter(said.values()))
        studies = [(_exact(r["difference"]), _exact(r["standard_error"]) ** 2) for r in _rows(problem.datasets["earlier"])] + [(Fraction(c["difference"]), Fraction(errors[next(iter(said))]) ** 2)]
        w = [1 / v for _, v in studies]
        fixed = sum(x * d for x, (d, _) in zip(w, studies)) / sum(w)
        q = sum(x * (d - fixed) ** 2 for x, (d, _) in zip(w, studies))
        apart = max(Fraction(0), (q - len(studies) + 1) / (sum(w) - sum(x * x for x in w) / sum(w)))
        w = [1 / (v + apart) for _, v in studies]
        middle, reach, told = float(sum(x * d for x, (d, _) in zip(w, studies)) / sum(w)), NormalDist().inv_cdf((1 + level) / 2) / math.sqrt(sum(w)), solution["pooled"]
        ok = len(studies) == len(solution["studies"]) and all(near(x, y) for x, y in ((middle, told["difference"]), (middle - reach, told["low"]), (middle + reach, told["high"]), (float(q), told["q"])))
        checks.append(_check("studies", [] if ok else [f"the studies together give {middle:.6g} ± {reach:.4g}"], f"{len(studies)} studies pooled again"))
    return checks
