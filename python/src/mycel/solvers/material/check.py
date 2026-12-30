"""Judges a choice of material from the files. It imports nothing from the solver and reads the
formulas with Python's own parser."""

from __future__ import annotations

import ast
import csv
import math
import re
from typing import Any

import numpy as np

from mycel.core import Check, Problem

near = lambda a, b: math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-9)  # noqa: E731


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str) -> float:
    raw = raw.replace(",", "").strip("$£€ ")
    return -float(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else float(raw)


def _value(text: str, row: dict[str, str]) -> float | None:
    """A formula worked out for one material, or None when a property is missing."""
    text, names = text.lower().replace("^", "**"), []
    for name in sorted(row, key=len, reverse=True):
        if name:
            text, found = re.subn(rf"(?<![\w]){re.escape(name)}(?![\w])", f"v_{len(names)}_", text)
            names.append(name) if found else None
    if any(not row[n] for n in names):
        return None

    def work(node: ast.AST) -> float:
        if isinstance(node, ast.BinOp):
            a, b = work(node.left), work(node.right)
            return {ast.Mult: lambda: a * b, ast.Div: lambda: a / b, ast.Pow: lambda: a**b}[type(node.op)]()
        if isinstance(node, ast.UnaryOp):
            return -work(node.operand)
        return _number(row[names[int(node.id.strip("v_"))]]) if isinstance(node, ast.Name) else float(node.value)

    return work(ast.parse(text.strip(), mode="eval").body)


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    files, ranked = problem.datasets, solution["ranked"]
    materials, goals = _rows(files["materials"]), _rows(files["goals"])
    limits = _rows(files["limits"]) if "limits" in files else []
    out, unknown, fit = set(), set(), {}
    for r in materials:
        judged = [(f"{q['index']} {op} {_number(q[side]):g}", _value(q["index"], r), op, _number(q[side])) for q in limits for op, side in ((">=", "least"), ("<=", "most")) if q.get(side)]
        broken = {(r["material"], text, v) for text, v, op, edge in judged if v is not None and (v < edge if op == ">=" else v > edge)}
        values = [_value(g["index"], r) for g in goals]
        if broken:
            out |= broken
        elif None in values or any(v is None for _, v, _, _ in judged):
            unknown.add(r["material"])
        else:
            fit[r["material"]] = values
    told = [r["material"] for r in ranked]
    broken = [f"{m} breaks a limit, lacks a value or is not in the file" for m in told if m not in fit] + [f"{m} is missing" for m in fit if m not in told]
    if len(told) != len(set(told)):
        broken.append("a material is listed twice")
    said = {(o["material"], o["limit"]): o["value"] for o in solution["out"]}
    if len(said) != len(solution["out"]) or said.keys() != {(m, t) for m, t, _ in out} or any(not near(said[m, t], v) for m, t, v in out):
        broken.append("the list of broken limits is not right")
    if [u["material"] for u in solution["unknown"]] != [r["material"] for r in materials if r["material"] in unknown]:
        broken.append("the list of materials with missing values is not right")
    checks = [_check("limits", broken, f"{len(fit)} of {len(materials)} materials keep all limits, each tested again", "constraint")]
    if broken:
        return checks

    w = np.array([_number(g["weight"]) for g in goals])
    w = w / w.sum()
    x = np.array([fit[m] for m in told])
    low = np.array([g.get("aim", "").lower() == "low" for g in goals])
    share = np.where(low, x.min(axis=0) / x, x / x.max(axis=0))
    score = [math.fsum(a * b for a, b in zip(row, w)) for row in share]
    broken = [f"{r['material']} scores {s:.6f}, not {r['score']:.6f}" for r, s in zip(ranked, score) if not near(s, r["score"])]
    broken += [f"{g['goal']} of {r['material']} is {v:.6g}" for r, row in zip(ranked, x) for g, v in zip(goals, row) if not near(v, r[g["goal"]])]
    if any(b > a + 1e-9 for a, b in zip(score, score[1:])):
        broken.append("the order does not follow the scores")
    checks.append(_check("scores", broken, f"{len(told)} materials scored again on {len(goals)} goals"))

    broken = []
    for i, r in enumerate(ranked):
        better = {told[k] for k in np.flatnonzero((share >= share[i] - 1e-9).all(axis=1) & (share > share[i] + 1e-9).any(axis=1))}
        if r["front"] != (not better) or (r["beaten_by"] not in better if better else r["beaten_by"]):
            broken.append(f"{r['material']} is {'beaten at every goal by ' + min(better) if better else 'on the front'}")
    checks.append(_check("front", broken, f"{sum(r['front'] for r in ranked)} materials are beaten by no other, found by comparing all pairs"))

    n = 40_000
    draws = -np.log(np.random.default_rng(problem.seed + 7919).random((n, len(goals))))
    won = np.bincount((draws @ share.T).argmax(axis=1), minlength=len(told)) / n
    far = lambda a, b: abs(a - b) > 5 * math.sqrt(max(a, b, 1e-4) * (1 - min(a, b, 0.9999)) * (1 / n + 1 / 20_000)) + 1e-4  # noqa: E731
    same = {tuple(np.round(row, 9)) for row in share}
    broken = [] if len(same) < len(share) else [f"{r['material']} wins under {v:.2%} of weights, not {r['wins']:.2%}" for r, v in zip(ranked, won) if far(v, r["wins"])]
    if abs(sum(r["wins"] for r in ranked) - 1) > 1e-6:
        broken.append("the shares of weightings won do not add up to 1")
    ratio = [sum(b * math.log(a) for a, b in zip(row, w)) for row in share]
    if ratio[told.index(solution["by_ratio"])] < max(ratio) - 1e-9:
        broken.append(f"{told[int(np.argmax(ratio))]} is first when the goals are multiplied")
    checks.append(_check("other weights", broken, f"{n:,} other random weightings give the same shares", "simulation"))
    if len(told) < 2 or len(goals) < 2:
        return [*checks, _check("room", ["there is nothing to weigh"] if solution["weights"] or solution["nearest"] else [], "one goal or one material leaves nothing to weigh")]

    broken = [] if [r["goal"] for r in solution["weights"]] == [g["goal"] for g in goals] else ["a goal is missing"]
    for j, r in enumerate(solution["weights"] if not broken else []):
        def lead(t: float) -> np.ndarray:
            mix = w * (1 - t) / (1 - w[j])
            mix[j] = t
            return (share[0] - share[1:]) @ mix

        if not near(r["weight"], w[j]) or not -1e-12 <= r["from"] <= w[j] + 1e-9 <= r["to"] + 2e-9 or r["to"] > 1:
            broken.append(f"{r['goal']} counts {w[j]:.6f}")
        elif lead(r["from"]).min() < -1e-7 or lead(r["to"]).min() < -1e-7:
            broken.append(f"another material wins before {r['goal']} reaches {r['from']:.4f} or {r['to']:.4f}")
        for end, other, past in ((r["from"], r["below"], max(0.0, r["from"] - 1e-3)), (r["to"], r["above"], min(1.0, r["to"] + 1e-3))):
            if other and (other not in told[1:] or abs(lead(end)[told.index(other) - 1]) > 1e-7 or lead(past)[told.index(other) - 1] > 1e-9) or not other and past != end:
                broken.append(f"{other or 'nothing'} does not win past {end:.4f} for {r['goal']}")
    checks.append(_check("room for weights", broken, f"the ends for {len(goals)} weights tested on both sides"))

    # The least weight that has to move, asked as a linear program: gains and losses of each goal.
    from scipy.optimize import linprog

    k, best = len(goals), (math.inf, "")
    for i in range(1, len(told)):
        ahead = share[0] - share[i]
        if ahead.min() > 0 or best[0] < math.inf and not (ranked[i]["front"] or np.allclose(share[i], share[0])):
            continue
        found = linprog(np.r_[np.ones(k), np.zeros(k)], A_ub=[np.r_[ahead, -ahead]], b_ub=[-float(ahead @ w)], A_eq=[np.r_[np.ones(k), -np.ones(k)]], b_eq=[0], bounds=[(0, 1)] * k + [(0, v) for v in w])
        if found.status == 0 and found.fun < best[0] - 1e-9:
            best = (found.fun, told[i])
    told_change = solution["nearest"]
    ok = (told_change is None) == (best[0] == math.inf) and (told_change is None or abs(told_change["change"] - best[0]) < 1e-6)
    checks.append(_check("smallest change", [] if ok else [f"moving {best[0]:.4f} of the weight is enough for {best[1]} to win"], f"a linear program finds the same: {best[1]} after moving {best[0]:.2%} of the weight" if best[1] else "a linear program finds no weights under which another wins"))
    return checks
