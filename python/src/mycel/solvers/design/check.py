"""Judges a design from the files. It imports nothing from the solver and works out the formulas
itself, one number at a time."""

from __future__ import annotations

import ast
import csv
import math
from typing import Any

import numpy as np

from mycel.core import Check, Problem

ONE = {n: getattr(math, n) for n in ("sqrt", "exp", "log", "log10", "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "atan2")}
ONE |= {"abs": abs, "min": min, "max": max, "floor": math.floor, "ceil": math.ceil, "sign": lambda v: (v > 0) - (v < 0)}


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None) -> float | None:
    raw = (raw or "").replace(",", "").strip("$£€ ")
    return None if not raw else -float(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else float(raw)


def _work(node: ast.AST, at: dict[str, float]) -> float:
    match node:
        case ast.Constant(value=v):
            return float(v)
        case ast.Name(id=n):
            return at[n] if n in at else {"pi": math.pi, "e": math.e}[n]
        case ast.UnaryOp(op=op, operand=a):
            return -_work(a, at) if isinstance(op, ast.USub) else _work(a, at)
        case ast.BinOp(left=a, op=op, right=b):
            x, y = _work(a, at), _work(b, at)
            return x + y if isinstance(op, ast.Add) else x - y if isinstance(op, ast.Sub) else x * y if isinstance(op, ast.Mult) else x / y if isinstance(op, ast.Div) else math.pow(x, y)
        case ast.Compare(left=a, ops=[op], comparators=[b]):
            x, y = _work(a, at), _work(b, at)
            return float(x < y if isinstance(op, ast.Lt) else x <= y if isinstance(op, ast.LtE) else x > y if isinstance(op, ast.Gt) else x >= y)
        case ast.Call(func=ast.Name(id="when"), args=[c, a, b]):
            return _work(a, at) if _work(c, at) else _work(b, at)
        case ast.Call(func=ast.Name(id=n), args=args):
            return float(ONE[n](*(_work(a, at) for a in args)))
    raise ValueError("a formula has a part that is not allowed")


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-9)  # noqa: E731
    given, lines = _rows(problem.datasets["parameters"]), _rows(problem.datasets["formulas"])
    trees = [(r["name"], ast.parse(r["formula"].replace("^", "**"), mode="eval").body) for r in lines]
    names, goals = [r["parameter"] for r in given], [(r["name"], -1 if r["aim"].lower() == "high" else 1) for r in lines if r.get("aim")]
    limits = [(r["name"], side, _number(r.get(side))) for r in lines for side in ("least", "most") if r.get(side)]
    # The same least and most is an equation, which has to hold to a millionth. Other limits hold but for rounding.
    band = {r["name"]: 1e-6 * (abs(_number(r["least"])) or 1.0) if r.get("least") and _number(r["least"]) == _number(r.get("most")) else 0.0 for r in lines}

    def work(x: dict[str, float]) -> dict[str, float] | None:
        at = dict(x)
        try:
            for name, tree in trees:
                at[name] = _work(tree, at)
        except (ValueError, ZeroDivisionError, OverflowError):
            return None
        return at if all(map(math.isfinite, at.values())) else None

    def faults(x: dict[str, float], at: dict[str, float] | None) -> list[str]:
        if at is None:
            return ["a formula has no value there"]
        out = []
        for r in given:
            v, low, high, step = x[r["parameter"]], _number(r["low"]), _number(r["high"]), _number(r.get("step"))
            if not low - 1e-9 * max(1, abs(low)) <= v <= high + 1e-9 * max(1, abs(high)) or step and abs((v - low) / step - round((v - low) / step)) > 1e-6:
                out.append(f"{r['parameter']} is {v:g}, which its range and steps do not allow")
        return out + [f"{n} is {at[n]:.8g}, and the {side} is {edge:g}" for n, side, edge in limits if (edge - at[n] if side == "least" else at[n] - edge) > band[n] + 1e-10 * max(abs(edge), 1e-3)]

    x = {d["parameter"]: d["value"] for d in solution["design"]}
    if list(x) != names or len(solution["design"]) != len(names):
        return [_check("limits", ["the design does not name every parameter once"], "", "constraint")]
    at = work(x)
    checks = [_check("limits", faults(x, at), f"{len(names)} parameters in their ranges and {len(limits)} limits kept", "constraint")]
    if at is None:
        return checks
    told = solution["values"]
    broken = [] if [v["name"] for v in told] == [r["name"] for r in lines] else ["a quantity is missing"]
    broken += [f"{v['name']} is {at[v['name']]:.9g}, not {v['value']:.9g}" for v in told if not near(at[v["name"]], v["value"])]
    broken += [f"the {side} for {r['name']} is not as in the file" for r, v in zip(lines, told) for side in ("least", "most") if v[side] != _number(r.get(side))]
    checks.append(_check("formulas", broken, f"{len(told)} formulas worked out again by a separate evaluator"))

    if len(goals) > 1:
        rows, seen, broken = solution["front"], [], []
        for i, r in enumerate(rows):
            y = {n: r[n] for n in names}
            there = work(y)
            broken += [f"row {i + 1}: {f}" for f in faults(y, there)] + ([f"row {i + 1}: {g} is {there[g]:.8g}" for g, _ in goals if not near(there[g], r[g])] if there else [])
            seen.append([r[g] * s for g, s in goals])
        for a, b in ((a, b) for a in seen for b in seen if a is not b):
            if all(p <= q for p, q in zip(a, b)):
                broken.append(f"the design with {goals[0][0]} {abs(b[0]):.6g} is beaten by another")
        ends = [(e["goal"], e["best"], e["worst"]) for e in solution["ends"]]
        spans = [(g, min(v[k] for v in seen) * s, s) for k, (g, s) in enumerate(goals)] if seen else []
        if len(rows) < 1 or len(ends) != len(goals) or any(not math.isclose(best, b, rel_tol=1e-5, abs_tol=1e-9) or g != h for (g, best, _), (h, b, _) in zip(spans, ends)):
            broken.append("the best value of each goal is not that of the front")
        elif not any(all(near(r[n], x[n]) for n in names) for r in rows):
            broken.append("the chosen design is not on the front")
        else:
            regret = lambda v: max((p * s - b) * s / max(abs(w - b), 1e-300) for p, (_, s), (_, b, w) in zip(v, goals, ends))  # noqa: E731
            alone = [min(seen, key=lambda v, k=k: v[k]) for k in range(len(goals))]
            for k, ((g, s), (_, b, w)) in enumerate(zip(goals, ends)):
                if not math.isclose(max(v[k] for v in alone) * s, w, rel_tol=1e-4, abs_tol=1e-4 * abs(w - b) + 1e-12):
                    broken.append(f"{g} is not {w:.6g} at its worst")
            if regret([at[g] * s for g, s in goals]) > min(map(regret, seen)) + 1e-6:
                broken.append("another design on the front is a more even compromise")
        checks.append(_check("front", broken, f"{len(rows)} designs worked out again, and none beats another at every goal"))
        return checks

    # Another kind of search: random points, then steps that shrink around the best, with its own formulas.
    (goal, s), luck = goals[0], np.random.default_rng(problem.seed + 7919)
    low, high, step = (np.array([_number(r.get(k)) or 0.0 for r in given]) for k in ("low", "high", "step"))
    wide = high - low

    def cost(v: np.ndarray) -> tuple[float, float]:
        there = work(dict(zip(names, map(float, v))))
        if there is None:
            return math.inf, math.inf
        over = sum(max(0.0, ((e - there[n] if side == "least" else there[n] - e) - band[n]) / max(abs(e), 1e-3)) for n, side, e in limits)
        return (0.0, there[goal] * s) if over <= 0 else (over, there[goal] * s)

    def fit(v: np.ndarray) -> np.ndarray:
        v = np.clip(v, low, high)
        return np.where(step > 0, low + np.floor((v - low) / np.where(step > 0, step, 1) + 0.5) * step, v).clip(low, high)

    mine, best = at[goal] * s, (math.inf, math.inf)
    for start in range(4):
        v = np.array([x[n] for n in names]) if start == 0 else fit(low + luck.random(len(names)) * wide)
        now, reach = cost(v), 0.02 if start == 0 else 0.3
        for _ in range(1000):
            w = fit(v + reach * wide * luck.standard_normal(len(v)) * (luck.random(len(v)) < max(0.3, 1.5 / len(v))))
            if (new := cost(w)) < now:
                v, now, reach = w, new, min(0.5, reach * 1.5)
            else:
                reach = max(1e-7, reach * 0.95)
        best = min(best, now)
    found = best[0] == 0 and best[1] < mine - 1e-5 * max(abs(mine), 1e-9)
    checks.append(_check("another search", [f"it found {goal} {best[1] * s:.8g}, which is better than {at[goal]:.8g}"] if found else [], "a random search with its own formulas found nothing better in 4,000 tries", "simulation"))
    return checks
