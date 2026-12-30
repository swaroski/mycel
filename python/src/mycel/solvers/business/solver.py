from __future__ import annotations

import re
from itertools import combinations
from math import comb
from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from .check import check
from .model import RUNS, TRY, Edit, Flow, World

MAX_LINES, MAX_PLANS = 60, 1024
SAFE = 0.05  # the chance that `extra_cash` brings it down to, unless a limit says otherwise
MONTH = re.compile(r"(\d{4})-(\d\d)(-\d\d)?")


class Params(Strict):
    cash: float = Field(description="The money in the bank at the start")
    first: str = Field(description="The first month, such as 2026-01")
    months: int = Field(12, ge=1, le=36, description="How many months to look ahead")
    credit: float = Field(0, ge=0, description="How far the account may go below zero, such as an overdraft")
    together: float = Field(0, ge=0, le=1, description="How far all income goes up and down together, from 0 for not at all to 1 for entirely")


def month(raw: str) -> int:
    found = MONTH.fullmatch(raw)
    if not found or not 1 <= int(found[2]) <= 12:
        raise ValueError(f"{raw!r} is not a month like 2026-04")
    return int(found[1]) * 12 + int(found[2]) - 1


def label(at: int) -> str:
    return f"{at // 12}-{at % 12 + 1:02d}"


def share(raw: str) -> float:
    """20% or 0.2."""
    value = tables.number(raw.rstrip("% ")) / (100 if raw.endswith("%") else 1)
    if abs(value) > 1 and not raw.endswith("%"):
        raise ValueError(f"{raw!r} is not a share. Write 20% or 0.2")
    return value


def amount(raw: str) -> tuple[float, bool]:
    return tables.positive(raw.rstrip("% ")) / (100 if raw.endswith("%") else 1), raw.endswith("%")


def kind(raw: str) -> int:
    if raw.lower() not in ("income", "cost"):
        raise ValueError(f"{raw!r} is not income or cost")
    return 1 if raw.lower() == "income" else -1


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, ask = params, []
        self.limits = {c.name: c.value for c in problem.limits()}
        constraints.at_most(problem)
        try:
            self.first = month(params.first)
        except ValueError as e:
            raise NeedsInput(f"`first`: {e}.") from None
        rows = tables.read(problem.datasets["flows"], {"name": tables.text, "kind": kind, "amount": amount}, {
            "low": amount, "high": amount, "swing": share, "delay_days": tables.positive, "delay_high": tables.positive, "start": month, "end": month, "every": tables.whole, "of": tables.text, "change": tables.text,
        })
        self.flows: list[Flow] = []
        kinds = {r["name"]: r["kind"] for r in rows}
        shares = {r["name"] for r in rows if r["of"]}
        for r in rows:
            at, delay = f"Line {r.line}, {r['name']}", r["delay_days"] or 0.0
            (mid, percent), low, high = r["amount"], r["low"] or r["amount"], r["high"] or r["amount"]
            start, end = (None if r[k] is None else r[k] - self.first for k in ("start", "end"))
            late = delay if r["delay_high"] is None else r["delay_high"]
            if kinds[r["name"]] != r["kind"]:
                ask.append(f"{at}: the same name is used for an income and a cost. Use two names.")
            if not low[0] <= mid <= high[0]:
                ask.append(f"{at}: the amount has to lie between low and high.")
            if len({percent, low[1], high[1], r["of"] is not None}) > 1:
                ask.append(f"{at}: write amount, low and high as percentages, such as 40%, when `of` names an income, and as money when it does not.")
            if r["of"] and (kinds.get(r["of"]) != 1 or r["of"] in shares):
                ask.append(f"{at}: `of` has to name an income that is given in money, and {r['of']} is none.")
            if late < delay:
                ask.append(f"{at}: delay_high is below delay_days.")
            if (r["swing"] or 0) < 0:
                ask.append(f"{at}: swing is below 0.")
            if r["every"] is not None and (r["every"] < 1 or start is None):
                ask.append(f"{at}: `every` counts months from `start`, so give a start, and at least 1.")
            if start is not None and end is not None and end < start:
                ask.append(f"{at}: it ends before it starts.")
            self.flows.append(Flow(r["name"], r["kind"], mid, low[0], high[0], r["swing"] or 0.0, delay, late, start, end, r["every"] or 1, r["of"], r["change"]))
        self.edits: list[Edit] = []
        if problem.datasets.get("changes"):
            for r in tables.read(problem.datasets["changes"], {"change": tables.text, "name": tables.text}, {"by": share, "delay_days": tables.positive, "from": month}):
                if r["name"] not in kinds:
                    ask.append(f"Line {r.line} of the changes: {r['name']} is not in flows.")
                if r["by"] is None and r["delay_days"] is None or (r["by"] or 0) < -1:
                    ask.append(f"Line {r.line} of the changes: say what changes, with `by`, such as -10%, or a new `delay_days`.")
                if any((e.change, e.name) == (r["change"], r["name"]) for e in self.edits):
                    ask.append(f"Line {r.line} of the changes: {r['change']} already changes {r['name']}.")
                self.edits.append(Edit(r["change"], r["name"], r["by"] or 0.0, r["delay_days"], min(params.months, max(0, (r["from"] or 0) - self.first))))
        if ask:
            raise NeedsInput(ask[:5])
        self.changes = sorted({e.change for e in self.edits} | {f.change for f in self.flows if f.change})
        self.most = min(len(self.changes), int(self.limits.get("changes", len(self.changes))))
        if len(kinds) > MAX_LINES:
            raise TooLarge(f"There are {len(kinds)} lines, and this solver takes {MAX_LINES}. Add small ones together.")
        if (plans := sum(comb(len(self.changes), k) for k in range(self.most + 1))) > MAX_PLANS:
            raise TooLarge(f"{len(self.changes)} changes make {plans:,} plans, and this solver tries {MAX_PLANS:,}. Add a limit such as changes <= 2, or leave some out.")
        tries = [Edit(f"{TRY}{name}{TRY}{what}", name, by, None, 0, sooner) for name in sorted({f.name for f in self.flows if not f.change}) for what, by, sooner in (
            [("10% more", 0.1, 0.0)] + [("paid 10 days sooner", 0.0, 10.0)] * any(f.delay for f in self.flows if f.name == name) if kinds[name] > 0 else [("10% less", -0.1, 0.0), ("paid 10 days later", 0.0, -10.0)])]
        self.world = World(self.flows, self.edits + tries, params.months, params.together, problem.seed)
        self.now = self.cash(frozenset())
        self.levers = []
        for e in tries:
            cash = self.cash(frozenset({e.change}))
            self.levers.append({"name": e.name, "what": e.change.split(TRY)[2], "risk": self.risk(cash), "end_cash_gain": round(float((cash - self.now)[:, -1].mean()), 2)})
        self.levers.sort(key=lambda r: (r["risk"], -r["end_cash_gain"], r["name"]))
        self.known: dict[frozenset, tuple[float, float]] = {}
        names = {f.name for f in self.flows if f.sign > 0 and not f.change}
        self.as_one = None
        if not params.together and len(names) > 1:
            one = params.cash + World(self.flows, [], params.months, 1.0, problem.seed).cash(frozenset())
            self.as_one = self.risk(one)

    def cash(self, plan: frozenset[str]) -> np.ndarray:
        return self.params.cash + self.world.cash(plan)

    def risk(self, cash: np.ndarray) -> float:
        """The share of the runs in which some month ends below what the bank allows."""
        return round(float((cash.min(axis=1) < -self.params.credit).mean()), 5)

    def judge(self, plan: frozenset[str]) -> tuple[float, float]:
        """The chance of running out, and what is left at the end on average."""
        if plan not in self.known:
            cash = self.cash(plan)
            self.known[plan] = self.risk(cash), float(cash[:, -1].mean())
        return self.known[plan]


class BusinessSimulator(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, plan: frozenset[str]) -> Candidate:
        cash, p = data.cash(plan), data.params
        low, middle, high = np.quantile(cash, [0.05, 0.5, 0.95], axis=0)
        out = np.minimum.accumulate(cash, axis=1) < -p.credit
        target = data.limits.get("risk", SAFE)
        # With this much more at the start, no more than the target share of the runs is still below the floor.
        lowest = np.sort(cash.min(axis=1))
        extra = max(0.0, -p.credit - lowest[int(target * RUNS + 1e-9)]) if target < 1 else 0.0
        metrics = {
            "risk": data.judge(plan)[0], "risk_unchanged": data.judge(frozenset())[0], "extra_cash": float(np.ceil(extra * 100) / 100), "end_cash": round(float(middle[-1]), 2),
            "end_cash_low": round(float(low[-1]), 2), "end_cash_high": round(float(high[-1]), 2), "changes_made": len(plan),
        }
        solution = {
            "months": [{"month": label(data.first + t), "low": round(float(low[t]), 2), "middle": round(float(middle[t]), 2), "high": round(float(high[t]), 2), "out_by_then": round(float(out[:, t].mean()), 5)} for t in range(p.months)],
            "changes": [{"change": c, "made": c in plan, "risk_with_only_this": data.judge(frozenset({c}))[0], "risk_if_left_out": data.judge(plan - {c})[0] if c in plan else None, "end_cash_gain": round(data.judge(frozenset({c}))[1] - data.judge(frozenset())[1], 2)} for c in data.changes],
            "levers": data.levers, "risk_if_income_moves_as_one": data.as_one, "totals": metrics,
        }
        return Candidate(name=name, solution=solution, metrics=metrics, score=metrics["risk"])

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "no change", frozenset())

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        plans = [frozenset(c) for k in range(data.most + 1) for c in combinations(data.changes, k)]
        plan = min(plans, key=lambda s: (data.judge(s)[0], len(s), -data.judge(s)[1], sorted(s)))
        best = self._candidate(data, "best set of changes", plan)
        if (risk := best.metrics["risk"]) > data.limits.get("risk", 1.0):
            made = f"The best plan, with {', '.join(sorted(plan))}, brings it to {risk:.1%}." if plan else f"It is {risk:.1%}" + (", and none of the changes lowers it." if data.changes else ", and there are no changes to choose from.")
            raise Infeasible([f"No plan brings the chance of running out of cash to {data.limits['risk']:.1%} or less. {made}", f"With {best.metrics['extra_cash']:,.0f} more at the start, that plan would do."],
                             [Check(name="infeasible", kind="simulation", passed=True, detail=f"all {len(plans):,} plans tried over {RUNS:,} runs")])
        return [best]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s, p, findings = best.metrics, best.solution, data.params, []
        note = lambda status, text: findings.append(Finding(status=status, text=text))  # noqa: E731
        made = [c for c in s["changes"] if c["made"]]
        before, target = baseline.metrics, data.limits.get("risk", SAFE)
        if out := next((r for r in baseline.solution["months"] if r["out_by_then"] >= max(0.01, before["risk"] / 2)), None):
            note("estimate", f"If nothing changes, half of the runs that fall short have done so by the end of {out['month']}.")
        for c in sorted(made, key=lambda c: -c["risk_if_left_out"]):
            note("estimate", f"{c['change']}: without it, the chance would be {c['risk_if_left_out']:.1%}, and with nothing else {c['risk_with_only_this']:.1%}.")
        if left := [c["change"] for c in s["changes"] if not c["made"]]:
            note("estimate", f"Not chosen: {', '.join(left[:5])}. " + (f"No plan of up to {data.most} changes does better." if "changes" in data.limits else "They do not lower the chance further."))
        if m["extra_cash"]:
            note("estimate", f"{m['extra_cash']:,.0f} more at the start, as savings or credit, would bring the chance to {target:.1%}.")
        better = [r for r in s["levers"] if r["risk"] < before["risk"]][:3]
        if better:
            note("estimate", f"Of small steps on their own, these lower the chance of {before['risk']:.1%} the most: " + ", ".join(f"{r['name']} {r['what']} ({r['risk']:.1%})" for r in better) + ".")
        note("estimate", f"At the end of {s['months'][-1]['month']} there is between {m['end_cash_low']:,.0f} and {m['end_cash_high']:,.0f} in 9 of 10 runs.")
        if (one := s["risk_if_income_moves_as_one"]) is not None:
            note("assumption", f"Each income goes up and down on its own. If all of them had their good and bad times together, the chance without changes would be {one:.1%} in place of {before['risk']:.1%}. Set `together` if they depend on the same customers or season.")
        if sure := sorted({f.name for f in data.flows if f.low == f.high and not f.swing and f.delay == f.delay_high and not f.of and not f.change and f.sign > 0}):
            note("uncertain", f"{', '.join(sure[:5])} {'has' if len(sure) == 1 else 'have'} no range, so {'it is' if len(sure) == 1 else 'they are'} taken as certain. Give low and high to see the real risk.")
        note("assumption", "Lines without a start have run before the first month as well, so what was sold then and is not paid yet still comes in. The ranges are yours, and the chance is only as good as they are.")
        end = "" if not made else f" With {' and '.join(c['change'] for c in made)}, it falls to {m['risk']:.1%}."
        return f"The chance of running out of cash within {p.months} months is {before['risk']:.1%} if nothing changes.{end}", findings
