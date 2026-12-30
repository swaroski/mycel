"""Judges a simulation from the files. It imports nothing from the solver, reads the formulas
itself, and follows the system by a third method."""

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


def _number(raw: str) -> float:
    raw = raw.replace(",", "").strip("$£€ ")
    return -float(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else float(raw)


def _tree(text: str) -> ast.AST:
    return ast.parse(text.strip().replace("^", "**"), mode="eval").body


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


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    from scipy.integrate import solve_ivp

    files, accuracy = problem.datasets, params["accuracy"]
    states, lines = _rows(files["states"]), _rows(files["quantities"]) if "quantities" in files else []
    constants = {r["constant"]: _number(r["value"]) for r in _rows(files["constants"])} if "constants" in files else {}
    names, rates = [r["state"] for r in states], [_tree(r["rate"]) for r in states]
    quantities = [(r["quantity"], _tree(r["formula"])) for r in lines]
    every, start = [*names, *(q for q, _ in quantities)], [_number(r["start"]) for r in states]

    def values(t: float, y: Any) -> dict[str, float]:
        at = {**constants, "t": float(t), **dict(zip(names, map(float, y)))}
        for q, tree in quantities:
            at[q] = _work(tree, at)
        return at

    def slope(t: float, y: Any) -> list[float]:
        at = {**constants, "t": float(t), **dict(zip(names, map(float, y)))}
        for q, tree in quantities:
            try:
                at[q] = _work(tree, at)
            except (ValueError, ZeroDivisionError, OverflowError):
                at[q] = math.nan
        try:
            return [_work(r, at) for r in rates]
        except (ValueError, ZeroDivisionError, OverflowError):
            return [math.nan] * len(rates)

    curve, totals = solution["curve"], solution["totals"]
    last, broken = totals["until"], []
    if not 0 < last <= params["until"] * (1 + 1e-12) or totals["asked"] != params["until"] or last < params["until"] and last < 0.009 * params["until"]:
        broken.append(f"it ends at {last:g}, and {params['until']:g} was asked for")
    if len(curve) != 101 or any(list(r) != ["t", *every] for r in curve):
        broken.append("the curve does not have 101 rows with every state and quantity")
    elif any(abs(r["t"] - last * i / 100) > 1e-9 * last for i, r in enumerate(curve)):
        broken.append("the moments of the curve are not evenly spaced")
    checks = [_check("complete", broken, f"{len(every)} states and quantities at 101 moments until {last:g}", "constraint")]
    if broken:
        return checks
    size = {n: max(abs(r[n]) for r in curve) or 1.0 for n in every}
    tight = max(accuracy * 1e-6, 1e-12)
    run = solve_ivp(slope, (0, last), start, method="LSODA", rtol=tight, atol=[tight * 1e-3 * size[n] for n in names], dense_output=True)
    if run.status != 0:
        return [*checks, _check("another method", [f"it cannot follow the equations beyond t = {run.t[-1]:g}"], "", "simulation")]
    grid = np.linspace(0, last, 2001)

    def around(moments: Any) -> list[list[dict[str, float]]]:
        """Everything at the moments, and a millionth of the time before and after, for sudden jumps."""
        out = []
        for d in (0, -1e-6 * last, 1e-6 * last):
            shifted = np.clip(np.asarray(moments) + d, 0, last)
            out.append([values(t, start if t == 0 else v) for t, v in zip(shifted, run.sol(shifted).T)])
        return out

    try:
        rows, *sides = around(grid)
    except (ValueError, ZeroDivisionError, OverflowError):
        return [*checks, _check("another method", ["a quantity has no value at some moment"], "", "simulation")]
    mine = {n: np.array([r[n] for r in rows]) for n in every}
    size = {n: float(np.abs(v).max()) or 1.0 for n, v in mine.items()}
    low, high = ({n: f([[r[n] for r in part] for part in (rows, *sides)], axis=0) for n in every} for f in (np.min, np.max))
    # A quantity made of large terms that cancel is as uncertain as those terms.
    slack = {n: accuracy * size[n] for n in names}
    for n in every[len(names) :]:
        moved = 0.0
        for i in range(0, 2001, 100):
            for s in names:
                y2 = [rows[i][m] + (slack[s] if m == s else 0.0) for m in names]
                try:
                    moved = max(moved, abs(values(grid[i], y2)[n] - rows[i][n]))
                except (ValueError, ZeroDivisionError, OverflowError):
                    continue
        slack[n] = max(accuracy * size[n], moved)
    broken = [f"{n} is {mine[n][20 * i]:.6g} at t = {r['t']:.4g}, not {r[n]:.6g}" for i, r in enumerate(curve) for n in every if not low[n][20 * i] - slack[n] <= r[n] <= high[n][20 * i] + slack[n]]
    told = {e["state"]: e["error"] for e in solution["errors"]}
    if list(told) != names or any(not 0 <= e <= accuracy * size[n] * 1.001 for n, e in told.items()):
        broken.append("the errors told are not within the accuracy asked for")
    checks.append(_check("another method", broken, f"{len(every)} curves followed again by a third method, within {accuracy:g} of the largest value", "simulation"))

    step, broken = last / 2000, []
    if [r["name"] for r in solution["ranges"]] != every:
        broken.append("a range is missing")
    for r in solution["ranges"] if not broken else ():
        a, b, s = low[r["name"]], high[r["name"]], slack[r["name"]]
        for key, least, most in (("start", a[0], b[0]), ("end", a[-1], b[-1]), ("lowest", a.min(), b.min()), ("highest", a.max(), b.max())):
            if not least - s <= r[key] <= most + s:
                broken.append(f"{key} of {r['name']} is {most:.6g}, not {r[key]:.6g}")
        for key in ("lowest_at", "highest_at"):
            i = round(r[key] / step)
            if not 0 <= i <= 2000 or abs(i * step - r[key]) > 1e-6 * last or (a[i] > b.min() + 2 * s if key == "lowest_at" else b[i] < a.max() - 2 * s):
                broken.append(f"{r['name']} is not at its {key[:-3]} at t = {r[key]:.4g}")
    checks.append(_check("ranges", broken, "every lowest and highest value looked up again"))

    broken, wanted = [], [(r["quantity"], r["rule"].lower()) for r in lines if r.get("rule")]
    if [(r["quantity"], r["rule"]) for r in solution["rules"]] != wanted:
        broken.append("a rule is missing")
    for r in solution["rules"] if not broken else ():
        v, s = mine[r["quantity"]], slack[r["quantity"]]
        change = np.abs(v - v[0]).max() if r["rule"] == "same" else (v - np.minimum.accumulate(v)).max() if r["rule"] == "falls" else (np.maximum.accumulate(v) - v).max()
        if change > 2 * s or not r["kept"]:
            broken.append(f"{r['quantity']} should be {r['rule']} and moves by {change:.4g}")
        if not abs(r["largest_change"] - change) <= s or not abs(r["start"] - v[0]) <= s or not r["largest_change"] <= r["allowed"] <= 11 * s:
            broken.append(f"the change of {r['quantity']} is {change:.4g}")
    checks.append(_check("rules", broken, f"{len(wanted)} rules hold on the other run too" if wanted else "no rule was given", "constraint"))

    broken, wanted = [], [(r["quantity"], side, _number(r[side])) for r in lines for side in ("least", "most") if r.get(side)]
    if [(p["quantity"], p["side"], p["value"]) for p in solution["passed"]] != wanted:
        broken.append("a value to watch is missing")
    for p in solution["passed"] if not broken else ():
        q, s, when = p["quantity"], slack[p["quantity"]], p["passed_at"]
        sign = -1 if p["side"] == "least" else 1
        past = sign * mine[q] - sign * p["value"]
        if when is None:
            ok = past.max() <= s
        elif ok := 0 <= when <= last and past[: max(0, math.ceil(when / step - 1e-6) - 1)].max(initial=-math.inf) <= s:
            near = [part[0][q] for part in around([when])]
            ok = past[0] > -s if when == 0 else min(near) - 2 * s <= p["value"] <= max(near) + 2 * s
        if not ok:
            broken.append(f"{q} does not pass {p['value']:g} at {when}")
    checks.append(_check("moments", broken, f"{len(wanted)} values to watch looked up again" if wanted else "no value was given to watch"))
    return checks
