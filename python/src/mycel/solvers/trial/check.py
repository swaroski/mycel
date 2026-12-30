"""Judges a plan of runs from the factors file. It imports nothing from the solver, codes the
levels by their own amounts, and integrates the power itself."""

from __future__ import annotations

import csv
import itertools
import math
from typing import Any

import numpy as np

from mycel.core import Check, Problem

near = lambda a, b: a is not None and b is not None and math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-6)  # noqa: E731


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _amount(raw: str) -> float | None:
    try:
        return float(raw.replace(",", "").strip("$£€ "))
    except ValueError:
        return None


def _factors(path: str) -> dict[str, tuple[list[str], list[float] | None]]:
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for raw in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if isinstance(v, str)}
            if any(r.values()):
                levels = [v.strip() for v in r["levels"].replace("|", ";").split(";") if v.strip()]
                amounts = [_amount(v) for v in levels]
                out[r["factor"]] = levels, None if r.get("kind", "").lower() == "category" or None in amounts else amounts
    return out


def _power(size: float, freedom: int, confidence: float) -> float:
    """P(|z + size| > c s), with s the root of a chi square over its freedom, by Simpson's rule."""
    from scipy.special import ndtr, stdtrit

    c, wide = -stdtrit(freedom, (1 - confidence) / 2), 12 / math.sqrt(2 * freedom)
    s = np.linspace(max(0.0, 1 - wide), 1 + wide, 20001)
    density = np.exp(math.log(2) + freedom / 2 * math.log(freedom / 2) - math.lgamma(freedom / 2) - freedom * s**2 / 2) * s ** (freedom - 1)
    weight = np.ones(len(s))
    weight[1:-1:2], weight[2:-1:2] = 4, 2
    return float(((ndtr(size - c * s) + ndtr(-size - c * s)) * density * weight).sum() * (s[1] - s[0]) / 3)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    factors, limits = _factors(problem.datasets["factors"]), {c.name: c.value for c in problem.limits()}
    names, runs, totals = list(factors), solution["runs"], solution["totals"]
    broken = [f"run {r['order']} has no such level of {n}" for r in runs for n in names if r.get(n) not in factors[n][0]]
    if [r["order"] for r in runs] != list(range(1, len(runs) + 1)):
        broken.append("the order does not count from 1")
    blocks = [r["block"] for r in runs]
    if len(list(itertools.groupby(blocks))) != params["blocks"] or list(dict.fromkeys(blocks)) != list(range(1, params["blocks"] + 1)):
        broken.append(f"the runs do not come in {params['blocks']} blocks, one after the other")
    if len(runs) > limits["runs"]:
        broken.append(f"{len(runs)} runs, and the limit is {limits['runs']:g}")
    checks = [_check("runs", broken, f"{len(runs)} runs in {params['blocks']} blocks, all with levels from the file", "constraint")]
    if broken:
        return checks
    if not totals:
        return [*checks, _check("effects", ["these runs cannot measure every effect"], "")]

    # A factor's columns: its amount, or one yes or no for each level after the first.
    def columns(n: str, level: str) -> np.ndarray:
        levels, amounts = factors[n]
        return np.array([amounts[levels.index(level)] / max(map(abs, amounts))]) if amounts else np.array([float(level == v) for v in levels[1:]])

    pairs = [(a, b) for a, b in itertools.combinations(names, 2)]
    asked = [{p.strip().lower() for p in t.split("*")} for t in params["interactions"]]
    wanted = [p for p in pairs if {"all"} in asked or {p[0].lower(), p[1].lower()} in asked]
    curved = [n for n in names if factors[n][1] and len(factors[n][0]) > 2]

    def row(block: np.ndarray, at: dict[str, np.ndarray], square: dict[str, float]) -> np.ndarray:
        return np.concatenate([block, *(at[n] for n in names), [square[n] for n in curved], *(np.outer(at[a], at[b]).ravel() for a, b in wanted)])

    unit, middle, none = np.eye(params["blocks"]), {}, np.zeros(params["blocks"])
    for n in names:
        levels, amounts = factors[n]
        ends = [levels[int(np.argmin(amounts))], levels[int(np.argmax(amounts))]] if amounts else levels
        middle[n] = np.mean([columns(n, v) for v in ends], axis=0)
    x = np.array([row(unit[r["block"] - 1], {n: columns(n, r[n]) for n in names}, {n: columns(n, r[n])[0] ** 2 for n in curved}) for r in runs])

    def error(way: np.ndarray) -> float:
        """The standard error of a difference: the length of the shortest weights on the runs that give it."""
        weights = np.linalg.lstsq(x.T, way, rcond=1e-11)[0]
        return float(np.linalg.norm(weights)) if np.allclose(x.T @ weights, way, atol=1e-7) else math.inf

    def steps(n: str) -> list[tuple[str, str]]:
        levels, amounts = factors[n]
        return [(levels[int(np.argmin(amounts))], levels[int(np.argmax(amounts))])] if amounts else list(itertools.combinations(levels, 2))

    def point(change: dict[str, str]) -> np.ndarray:
        at = {n: columns(n, change[n]) if n in change else middle[n] for n in names}
        return row(none, at, {n: at[n][0] ** 2 if n in change else 0.0 for n in curved})

    mine, least = {}, 0.0
    size = lambda n: 2 if factors[n][1] else len(factors[n][0])  # noqa: E731
    for n in names:
        mine[n, "effect"], least = max(error(point({n: b}) - point({n: a})) for a, b in steps(n)), max(least, 2.0 * size(n))
    for n in curved:
        (low, high), half = steps(n)[0], (columns(n, steps(n)[0][0])[0] + columns(n, steps(n)[0][1])[0]) / 2
        way = (point({n: low}) + point({n: high})) / 2 - row(none, {**middle, n: np.array([half])}, {m: half**2 if m == n else 0.0 for m in curved})
        mine[n, "curve"] = error(way)
    for a, b in wanted:
        mine[f"{a} * {b}", "interaction"] = max(error((point({a: p, b: r}) - point({a: q, b: r}) - point({a: p, b: s}) + point({a: q, b: s})) / 2) for p, q in steps(a) for r, s in steps(b))
        least = max(least, float(size(a) * size(b)))
    spread, freedom, matters = params["spread"] or 1.0, len(runs) - x.shape[1], params["matters"] if params["spread"] else None
    said, wrong, off = {(e["effect"], e["kind"]): e for e in solution["effects"]}, [], []
    broken = [] if said.keys() == mine.keys() and len(solution["effects"]) == len(mine) else ["the list of effects is not complete"]
    chances = {k: _power(matters / (e * spread), freedom, params["confidence"]) if matters and freedom > 0 and math.isfinite(e) else None for k, e in mine.items()}
    for k, e in mine.items():
        told = said.get(k)
        if told is None:
            continue
        if not near(told["error"], e * spread):
            wrong.append(f"the error of {k[0]} is {e * spread:.6g}, not {told['error']:.6g}")
        if (told["power"] is None) != (chances[k] is None) or chances[k] is not None and abs(told["power"] - chances[k]) > 1e-5:
            off.append(f"the power for {k[0]} is {chances[k]}, not {told['power']}")
        if (told["found_from"] is None) != (freedom < 1) or freedom > 0 and abs(_power(told["found_from"] / (e * spread), freedom, params["confidence"]) - 0.8) > 1e-5:
            off.append(f"{k[0]} is not found four times out of five from {told['found_from']}")
    checks.append(_check("effects", broken + wrong, f"the errors of {len(mine)} effects worked out again from the runs"))
    largest, weakest = max(mine.values()), min((c for c in chances.values() if c is not None), default=None)
    if not (near(totals["largest_error"], largest * spread) and near(totals["efficiency"], least / len(runs) / largest**2) and (totals["runs"], totals["unknowns"], totals["spare_runs"]) == (len(runs), x.shape[1], freedom)):
        off.append(f"the totals should be {len(runs)} runs, {freedom} to spare and an error of {largest * spread:.6g}")
    if (weakest is None) != (totals["weakest_power"] is None) or weakest is not None and abs(weakest - totals["weakest_power"]) > 1e-5:
        off.append(f"the weakest power is {weakest}")
    checks.append(_check("power", off, "every power figure integrated again"))
    if "power" in limits:
        checks.append(_check("power limit", [] if (weakest or 0) >= limits["power"] - 1e-7 else [f"an effect that matters is found in {weakest or 0:.4f} of cases, and {limits['power']:g} was asked for"], f"every effect that matters is found in {weakest or 0:.1%} of cases or more", "constraint"))
        ideal = lambda n: _power(matters / spread / math.sqrt(least / n), n - x.shape[1], params["confidence"])  # noqa: E731
        first = totals["fewest_possible"]
        ok = x.shape[1] < first <= len(runs) and ideal(first) >= limits["power"] - 1e-7 and (first == x.shape[1] + 1 or ideal(first - 1) < limits["power"] + 1e-7)
        checks.append(_check("fewest runs", [] if ok else [f"{first} is not the fewest runs that a balanced design would need"], f"with fewer than {first} runs even a perfectly balanced design falls short"))

    # Which effects move together. Each is cleared of what it is measured beside.
    dummies = np.array([unit[r["block"] - 1] for r in runs])
    main = {n: np.array([columns(n, r[n]) for r in runs]) for n in names}

    def clear(v: np.ndarray, *beside: np.ndarray) -> np.ndarray:
        q, r = np.linalg.qr(np.hstack([dummies, *beside]))
        q = q[:, np.abs(np.diag(r)) > 1e-9]
        return v - q @ (q.T @ v) if len(q[0]) else v

    both = lambda a, b: clear(np.array([np.outer(p, q).ravel() for p, q in zip(main[a], main[b])]), main[a], main[b])  # noqa: E731
    inside = {n: clear(main[n]) for n in names} | {f"curve of {n}": clear(main[n] ** 2, main[n]) for n in curved} | {f"{a} * {b}": both(a, b) for a, b in wanted}
    outside = {f"{a} * {b}": both(a, b) for a, b in pairs if (a, b) not in wanted}

    def overlap(a: np.ndarray, b: np.ndarray) -> float:
        fit = np.linalg.lstsq(a, b, rcond=1e-7)[0]
        back = np.linalg.lstsq(b, a, rcond=1e-7)[0]
        return math.sqrt(max(0.0, float(np.abs(np.linalg.eigvals(fit @ back)).max()))) if np.abs(a).max() > 1e-8 and np.abs(b).max() > 1e-8 else 0.0

    right = {(a, b): o for a, u in inside.items() for b, v in outside.items() if (o := overlap(u, v)) >= 0.1 - 1e-6}
    right |= {(a, b): o for (a, u), (b, v) in itertools.combinations(outside.items(), 2) if (o := overlap(u, v)) >= 0.999 - 1e-6}
    right |= {(a, "blocks and its own factors"): 1.0 for a, u in outside.items() if np.abs(u).max() <= 1e-8}
    told = {(m["effect"], m["with"]): m["overlap"] for m in solution["mixed"]}
    broken = [f"{a} with {b} overlaps by {right.get((a, b), 0):.4f}, not {told.get((a, b), 0):.4f}" for a, b in right.keys() | told.keys() if abs(right.get((a, b), 0) - told.get((a, b), 0)) > 1e-4 and 1e-4 < abs(right.get((a, b), told.get((a, b), 0)) - 0.1)]
    checks.append(_check("mixed", sorted(broken), f"{len(right)} pairs of effects overlap, and all of them are listed"))
    return checks
