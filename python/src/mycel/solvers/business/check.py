"""Judges a cash forecast from the files. It imports nothing from the solver. It pays every month's sales on its own, first
with the same draws and then with new ones."""

from __future__ import annotations

import csv
import math
from itertools import combinations
from typing import Any

import numpy as np

from mycel.core import Check, Problem

RUNS, DAYS, TENTH = 10_000, 365.25 / 12, 1.2815515655446004
ALL, STEP = 64, 10  # plans to try again, and days that a small step moves a payment


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, empty: float = 0.0) -> float:
    if not raw:
        return empty
    return float(raw.replace(",", "").strip("$£€% ")) / (100 if raw.endswith("%") else 1)


class Again:
    def __init__(self, problem: Problem, params: dict[str, Any], seed: int, together: float):
        year, first = (int(x) for x in params["first"].split("-")[:2])
        at = lambda raw: (int(raw[:4]) - year) * 12 + int(raw[5:7]) - first if raw else None  # noqa: E731
        self.flows, self.seed, self.together, self.cash, self.T = [], seed, together, params["cash"], params["months"]
        for r in _rows(problem.datasets["flows"]):
            mid, delay = _number(r["amount"]), _number(r.get("delay_days"))
            self.flows.append({
                "name": r["name"], "in": r["kind"].lower() == "income", "mid": mid, "down": mid - _number(r.get("low"), mid), "up": _number(r.get("high"), mid) - mid, "swing": _number(r.get("swing")),
                "delay": delay, "later": _number(r.get("delay_high"), delay) - delay, "start": at(r.get("start")), "end": at(r.get("end")), "every": int(_number(r.get("every"), 1)), "of": r.get("of") or None, "change": r.get("change") or None,
            })
        changes = _rows(problem.datasets["changes"]) if problem.datasets.get("changes") else []
        self.edits = [{"change": r["change"], "name": r["name"], "by": _number(r.get("by")), "delay": _number(r["delay_days"]) if r.get("delay_days") else None, "from": min(self.T, max(0, at(r.get("from")) or 0)), "sooner": 0} for r in changes]
        self.names = sorted({f["name"] for f in self.flows})
        self.past = math.ceil(max(f["delay"] + f["later"] * 3 / TENTH for f in self.flows) / DAYS) + 1
        self.lines: dict[tuple, np.ndarray] = {}

    def luck(self, stream: int) -> list[np.ndarray]:
        source = np.random.default_rng([self.seed, stream])
        return [source.standard_normal(size) for size in (RUNS, RUNS, (RUNS, self.past + self.T))]

    def due(self, name: str, plan: tuple) -> list[tuple[dict, np.ndarray, np.ndarray]]:
        """The rows of a line, with what falls due in each run and month, and the draws for its delay."""
        level, late, swing = self.luck(1 + self.names.index(name))
        out = []
        for f in self.flows:
            if f["name"] == name and (f["change"] is None or f["change"] in [e if isinstance(e, str) else None for e in plan]):
                z, w = level, swing
                if self.together and any(g["in"] for g in self.flows if g["name"] == name):
                    level_all, _, swing_all = self.luck(0)
                    z, w = (self.together**0.5 * x + (1 - self.together) ** 0.5 * y for x, y in ((level_all, level), (swing_all, swing)))
                size = np.clip(f["mid"] + np.minimum(z, 0) / TENTH * f["down"] + np.maximum(z, 0) / TENTH * f["up"], 0, None)
                money = np.zeros((RUNS, self.past + self.T))
                for i, m in enumerate(range(-self.past, self.T)):
                    begun = f["start"] is None or m >= f["start"] and (m - f["start"]) % f["every"] == 0
                    if begun and (f["end"] is None or m <= f["end"]):
                        money[:, i] = size * np.clip(1 + f["swing"] * w[:, i], 0, None)
                if f["of"]:
                    parent = [x[1] for x in self.due(f["of"], plan)]
                    money *= sum(parent) if parent else 0.0
                for e in self.mine(name, plan):
                    money[:, self.past + e["from"] :] *= 1 + e["by"]
                out.append((f, money, late))
        return out

    def mine(self, name: str, plan: tuple) -> list[dict]:
        """The edits of a line: those of the changes named, and the small steps, which are edits themselves."""
        return [e for e in self.edits if e["name"] == name and e["change"] in [c for c in plan if isinstance(c, str)]] + [dict(c) for c in plan if not isinstance(c, str) and dict(c)["name"] == name]

    def line(self, name: str, plan: tuple) -> np.ndarray:
        total, ends = np.zeros((RUNS, self.T)), np.arange(1, self.T + 1)
        moved = sorted((e for e in self.mine(name, plan) if e["delay"] is not None or e["sooner"]), key=lambda e: (e["from"], e["delay"] or 0))
        for f, money, late in self.due(name, plan):
            usual = f["delay"] + f["later"] * np.clip(late, 0, 3) / TENTH
            sign, fixed = 1 if f["in"] else -1, np.zeros((self.past + self.T, self.T))
            for i, m in enumerate(range(-self.past, self.T)):
                wait = usual
                if moved and m >= moved[-1]["from"]:
                    wait = np.clip(usual - moved[-1]["sooner"], 0, None) if moved[-1]["delay"] is None else np.full(1, moved[-1]["delay"])
                # Sales spread evenly over month m are paid evenly over a month that begins `wait` later.
                begins = m + wait[:, None] / DAYS
                if not f["later"] or len(wait) == 1:
                    fixed[i] = np.clip(ends - begins[0], 0, 1) - np.clip(-begins[0], 0, 1)
                elif money[:, i].any():
                    total += sign * money[:, i : i + 1] * (np.clip(ends - begins, 0, 1) - np.clip(-begins, 0, 1))
            total += sign * money @ fixed
        return total

    def path(self, plan: tuple = ()) -> np.ndarray:
        total = np.full((RUNS, self.T), float(self.cash))
        for name in self.names:
            near = {name} | {f["of"] for f in self.flows if f["name"] == name}
            touch = tuple(c for c in plan if (any(e["change"] == c and e["name"] in near for e in self.edits) or any(f["change"] == c and f["name"] in near for f in self.flows) if isinstance(c, str) else dict(c)["name"] in near))
            if (name, touch) in self.lines:
                total += self.lines[name, touch]
                continue
            part = self.line(name, touch)
            total += part
            if all(isinstance(c, str) for c in touch):
                self.lines[name, touch] = part
        return total


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    limits, floor, m = {c.name: c.value for c in problem.limits()}, -params["credit"], solution["totals"]
    near = lambda x, y, by=1.1 / RUNS: (x is None) == (y is None) and (x is None or abs(x - y) <= by)  # noqa: E731
    money = lambda x, y: near(x, y, 0.02 + 1e-9 * abs(y))  # noqa: E731
    out = lambda cash: float(np.mean(np.min(cash, axis=1) < floor))  # noqa: E731
    a = Again(problem, params, problem.seed, params["together"])
    names = sorted({e["change"] for e in a.edits} | {f["change"] for f in a.flows if f["change"]})
    made = tuple(c["change"] for c in solution["changes"] if c["made"])
    if [c["change"] for c in solution["changes"]] != names:
        return [_check("changes", ["the changes are not those of the files, each once"], "", "constraint")]
    cash, today = a.path(made), a.path()
    risk, now = out(cash), out(today)
    checks = []
    if limits:
        kept = [f"{k} is {v:.4g}, and the limit is {limits[k]:.4g}" for k, v in (("changes", len(made)), ("risk", risk)) if v > limits.get(k, math.inf) + 1e-9]
        checks.append(_check("limits", kept, f"{len(made)} changes and a chance of {risk:.2%} are within the limits", "constraint"))

    wrong, year, first = [], *(int(x) for x in params["first"].split("-")[:2])
    if [r["month"] for r in solution["months"]] != [f"{year + (first - 1 + t) // 12}-{(first - 1 + t) % 12 + 1:02d}" for t in range(a.T)]:
        wrong.append("the months are not the ones asked for")
    for t, r in enumerate(solution["months"]):
        mine = (*np.percentile(cash[:, t], (5, 50, 95)), float(np.mean((cash[:, : t + 1] < floor).any(axis=1))))
        if not all(map(money, (r["low"], r["middle"], r["high"]), mine)) or not near(r["out_by_then"], mine[3]):
            wrong.append(f"{r['month']} ends with {mine[1]:,.2f}, between {mine[0]:,.2f} and {mine[2]:,.2f}, and {mine[3]:.2%} are out by then")
    target, last = limits.get("risk", 0.05), cash[:, -1]
    for k, v in {"risk": risk, "risk_unchanged": now, "changes_made": len(made)}.items():
        if not near(m[k], v):
            wrong.append(f"{k} is {v:.4f}")
    for k, q in {"end_cash_low": 5, "end_cash": 50, "end_cash_high": 95}.items():
        if not money(m[k], np.percentile(last, q)):
            wrong.append(f"{k} is {np.percentile(last, q):,.2f}")
    enough, less = out(cash + m["extra_cash"]), out(cash + m["extra_cash"] - 0.03)
    if m["extra_cash"] < 0 or enough > target + 1e-9 or m["extra_cash"] > 0 and less <= target:
        wrong.append(f"with {m['extra_cash']:,.2f} more, the chance is {enough:.2%}")
    checks.append(_check("cash", wrong, f"{a.T} months of {len(a.names)} lines paid again in {RUNS:,} runs"))

    wrong = []
    for c in solution["changes"]:
        only = a.path((c["change"],))
        rest = out(a.path(tuple(x for x in made if x != c["change"]))) if c["made"] else None
        if not near(c["risk_with_only_this"], out(only)) or not near(c["risk_if_left_out"], rest) or not money(c["end_cash_gain"], float(np.mean(only[:, -1] - today[:, -1]))):
            wrong.append(f"{c['change']} alone makes the chance {out(only):.2%}")
    steps = {}
    for name in sorted({f["name"] for f in a.flows if not f["change"]}):
        own = [f for f in a.flows if f["name"] == name]
        up = own[0]["in"]
        steps[name, "10% more" if up else "10% less"] = {"by": 0.1 if up else -0.1, "sooner": 0}
        if not up or any(f["delay"] for f in own):
            steps[name, "paid 10 days sooner" if up else "paid 10 days later"] = {"by": 0.0, "sooner": STEP if up else -STEP}
    if sorted(steps) != sorted((r["name"], r["what"]) for r in solution["levers"]) or [r["risk"] for r in solution["levers"]] != sorted(r["risk"] for r in solution["levers"]):
        wrong.append("the small steps are not one or two for each line, the most helpful first")
    else:
        for r in solution["levers"]:
            path = a.path((tuple(({"name": r["name"], "delay": None, "from": 0} | steps[r["name"], r["what"]]).items()),))
            if not near(r["risk"], out(path)) or not money(r["end_cash_gain"], float(np.mean(path[:, -1] - today[:, -1]))):
                wrong.append(f"{r['name']} {r['what']} makes the chance {out(path):.2%}")
    shared = len({f["name"] for f in a.flows if f["in"] and not f["change"]}) > 1 and not params["together"]
    one = None
    if shared:
        other = Again(problem, params, problem.seed, 1.0)
        # Only the income and what is a share of it moves.
        moves = {f["name"] for f in a.flows if f["in"] or f["of"]}
        other.lines = {k: v for k, v in a.lines.items() if k[0] not in moves}
        one = out(other.path())
    if not near(solution["risk_if_income_moves_as_one"], one):
        wrong.append(f"the chance is {one} if all income moves as one")
    checks.append(_check("what helps", wrong, f"{len(names)} changes and {len(steps)} small steps tried again, each on its own"))

    if m["changes_made"] or names:
        most = min(len(names), int(limits.get("changes", len(names))))
        plans = [p for k in range(most + 1) for p in combinations(names, k)]
        if len(plans) > ALL:
            plans = [p for p in plans if len(set(p) ^ set(made)) <= 2][:ALL]
        better = [f"{', '.join(p) or 'no change'} makes the chance {out(a.path(p)):.2%}" for p in plans if out(a.path(p)) < risk - 1e-9] if m["risk"] < now or made else []
        checks.append(_check("no better plan", better, f"none of {len(plans)} plans has a lower chance of running out", "optimality"))
    fresh = [out(Again(problem, params, problem.seed + 1, params["together"]).path(p)) for p in ((), made)]
    wide = [5 * math.sqrt(2 * max(x * (1 - x), 1 / RUNS) / RUNS) for x in (now, risk)]
    wrong = [f"new draws give {x:.2%}, not {y:.2%}" for x, y, w in zip(fresh, (now, risk), wide) if abs(x - y) > w]
    checks.append(_check("new draws", wrong, f"{RUNS:,} new runs give {fresh[0]:.1%} without changes and {fresh[1]:.1%} with this plan", "simulation"))
    return checks
