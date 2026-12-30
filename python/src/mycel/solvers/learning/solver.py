from __future__ import annotations

import math
import random
import time
from datetime import date, timedelta
from typing import Any

from pydantic import Field, field_validator

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MOST_TOPICS, MOST_DAYS = 60, 180
BLOCK = 0.25  # hours, the smallest piece of time that is planned


class Params(Strict):
    exam: str = Field("", description="The date to be ready by, as 2026-06-15. The day after the last one in `days` if left out")
    gaps: list[int] = Field([2, 7], max_length=6, description="Days after a topic is finished when it is reviewed. Each review is on that day or the next one with time")
    review_share: float = Field(0.15, gt=0, le=1, description="Length of one review as a share of the hours the topic takes in full")

    @field_validator("gaps")
    @classmethod
    def _rising(cls, value: list[int]) -> list[int]:
        if sorted(set(value)) != value or value and value[0] < 1:
            raise ValueError("gaps are days after a topic is finished, rising, such as [2, 7]")
        return value


def _names(raw: str) -> list[str]:
    return [w.strip() for w in raw.split(";") if w.strip()]


def _share(raw: str) -> float:
    value = float(raw.rstrip("% ")) / (100 if raw.strip().endswith("%") else 1) if raw.strip() else 0.0
    if not 0 <= value <= 1:
        raise ValueError("a share from 0% to 100%")
    return value


def _yes(raw: str) -> bool:
    if raw.strip().lower() not in ("", "yes", "no"):
        raise ValueError("yes or no")
    return raw.strip().lower() == "yes"


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.rows = tables.read(problem.datasets["topics"], {"topic": tables.text, "hours": tables.positive, "value": tables.positive}, {"after": _names, "known": _share, "must": _yes})
        days = tables.read(problem.datasets["days"], {"date": lambda raw: date.fromisoformat(raw.strip()), "hours": tables.positive})
        ask, seen = [], set()
        for r in self.rows:
            if r["topic"] in seen:
                ask.append(f"topics line {r.line}: {r['topic']} is there twice.")
            seen.add(r["topic"])
            if r["hours"] == 0:
                ask.append(f"topics line {r.line}: give the hours {r['topic']} takes from nothing.")
        for r in self.rows:
            if lost := [a for a in r["after"] or [] if a not in seen]:
                ask.append(f"topics line {r.line}: {r['topic']} comes after {lost[0]}, which is not a topic in the file.")
        if len({r["date"] for r in days}) < len(days):
            ask.append("A date is there twice in days. Give each day one row.")
        limits = {c.name: c for c in problem.limits()}
        if any(c.op != "<=" or c.value <= 0 for c in limits.values()):
            ask.append("Give the limit as `hours_per_day <= 3`.")
        try:
            self.exam = date.fromisoformat(params.exam) if params.exam else max(r["date"] for r in days) + timedelta(1)
        except ValueError:
            ask.append("Write `exam` as a date such as 2026-06-15.")
        if ask:
            raise NeedsInput(ask[:6])
        most = limits["hours_per_day"].value if "hours_per_day" in limits else 24.0
        time_for = sorted((r["date"], math.floor(min(r["hours"], most) / BLOCK + 1e-9)) for r in days if r["date"] < self.exam)
        time_for = [(d, n) for d, n in time_for if n]
        if not time_for:
            raise NeedsInput([f"No day before {self.exam} has a quarter of an hour or more. Add days, or check the exam date."])
        self.day, self.room = [d for d, _ in time_for], [n for _, n in time_for]
        if len(self.rows) > MOST_TOPICS or len(self.day) > MOST_DAYS:
            raise TooLarge(f"There are {len(self.rows)} topics and {len(self.day)} days, and this solver takes {MOST_TOPICS} and {MOST_DAYS}. Join small topics, or plan a part of the time.")
        self.params, self.seed = params, problem.seed
        at = {r["topic"]: i for i, r in enumerate(self.rows)}
        self.new = [i for i, r in enumerate(self.rows) if (r["known"] or 0) < 1]
        self.need = {i: math.ceil(self.rows[i]["hours"] * (1 - (self.rows[i]["known"] or 0)) / BLOCK - 1e-9) for i in self.new}
        self.again = {i: max(1, math.ceil(self.rows[i]["hours"] * params.review_share / BLOCK - 1e-9)) for i in self.new}
        self.value = {i: self.rows[i]["value"] for i in self.new}
        self.must = [i for i in self.new if self.rows[i]["must"]]
        self.before = {i: [at[a] for a in self.rows[i]["after"] or [] if at[a] in self.need] for i in self.new}
        # Every topic after those it builds on.
        self.order: list[int] = []
        while len(self.order) < len(self.new):
            ready = [i for i in self.new if i not in self.order and all(b in self.order for b in self.before[i])]
            if not ready:
                loop = [self.rows[i]["topic"] for i in self.new if i not in self.order]
                raise NeedsInput([f"These topics wait for each other: {', '.join(loop[:5])}. Take one out of `after`."])
            self.order += ready
        # The days on which a topic is reviewed, by the day it is finished. None if one would be too late.
        self.due: list[list[int] | None] = []
        for d in self.day:
            on = [next((k for k, e in enumerate(self.day) if e >= d + timedelta(g)), None) for g in params.gaps]
            self.due.append(None if None in on else on)  # type: ignore[arg-type]


Plan = dict[int, dict[int, int]]  # the quarters of an hour each topic is learned on each day


def place(data: Data, order: list[int]) -> Plan:
    """Topics one after another as early as they and their reviews fit. A topic brings those it builds on."""
    room, plan, tried = list(data.room), {}, set()

    def add(i: int) -> bool:
        if i in tried:
            return i in plan
        tried.add(i)
        if not all([add(b) for b in data.before[i]]):
            return False
        start = max((max(plan[b]) for b in data.before[i]), default=0)
        for end in range(start, len(room)):
            due = data.due[end]
            if due is None:
                return False
            if not room[end] or sum(room[start : end + 1]) < data.need[i]:
                continue
            if any(room[d] < data.again[i] * due.count(d) for d in due):
                continue
            left, plan[i] = data.need[i] - 1, {end: 1}
            for d in range(start, end + 1):
                n = min(left, room[d] - (d == end))
                if n:
                    plan[i][d], left = plan[i].get(d, 0) + n, left - n
            for d, n in plan[i].items():
                room[d] -= n
            for d in due:
                room[d] -= data.again[i]
            return True
        return False

    for i in order:
        add(i)
    return plan


def ceiling(data: Data) -> float:
    """The most value that the hours allow if days are left aside: a floor under what must be left out, found at once."""
    m = compute.LinearModel()
    x = {i: m.var(cost=-data.value[i]) for i in data.new}
    last = max((d for d, due in enumerate(data.due) if due is not None), default=-1)
    m.add({x[i]: float(data.need[i]) for i in data.new}, high=sum(data.room[: last + 1]))
    m.add({x[i]: float(data.need[i] + data.again[i] * len(data.params.gaps)) for i in data.new}, high=sum(data.room))
    for i in data.new:
        for b in data.before[i]:
            m.add({x[i]: 1.0, x[b]: -1.0}, high=0)
    found = m.solve(seconds=5, gap=1e-9)
    return -found.bound if found.bound is not None else sum(data.value.values())


def exact(data: Data, seconds: float) -> tuple[Plan | None, float, str]:
    """An integer program over the day on which each topic is finished. Gives the plan, the most value any plan can have, and the state."""
    m = compute.LinearModel()
    days = range(len(data.day))
    last = max((d for d in days if data.due[d] is not None), default=-1)
    done = {i: [m.var(cost=-data.value[i] if d == last else 0.0) for d in range(last + 1)] for i in data.new}
    use: list[dict[int, float]] = [{} for _ in days]
    if last < 0:
        return ({}, 0.0, "optimal") if not data.must else (None, 0.0, "infeasible")
    for i in data.new:
        need, z = data.need[i], done[i]
        h = [m.var(high=min(need, data.room[d]), integer=False) for d in range(last + 1)]
        for d in range(last + 1):
            use[d][h[d]] = 1.0
            so_far = {h[e]: 1.0 for e in range(d + 1)}
            m.add({**so_far, z[d]: -float(need)}, low=0)
            for b in data.before[i]:
                m.add({**so_far, done[b][d]: -float(need)}, high=0)
            finish = {z[d]: 1.0, **({z[d - 1]: -1.0} if d else {})}
            m.add(finish, low=0)
            m.add({h[d]: 1.0, **{k: -v for k, v in finish.items()}}, low=0)
            if d:
                m.add({h[d]: 1.0, z[d - 1]: float(need)}, high=need)
            for e in data.due[d] or []:
                for k, v in finish.items():
                    use[e][k] = use[e].get(k, 0.0) + v * data.again[i]
        m.add({**{x: 1.0 for x in h}, z[last]: -float(need)}, 0, 0)
        if i in data.must:
            m.add({z[last]: 1.0}, low=1)
    for d in days:
        if use[d]:
            m.add(use[d], high=data.room[d])
    found = m.solve(seconds=seconds, gap=1e-6)
    top = -found.bound if found.bound is not None and math.isfinite(found.bound) else sum(data.value.values())
    if not found.values:
        return None, top, found.status
    # The program shares out time in fractions. With the days of finishing fixed, whole quarters always work too:
    # one on the last day of each topic, and the rest to the topic that has to be finished first.
    end = {i: next(d for d in range(last + 1) if found.values[done[i][d]] > 0.5) for i in data.new if found.values[done[i][last]] > 0.5}
    room, plan = list(data.room), {i: {d: 1} for i, d in end.items()}
    for i, d in end.items():
        room[d] -= 1
        for e in data.due[d] or []:
            room[e] -= data.again[i]
    left = {i: data.need[i] - 1 for i in end}
    for d in days:
        for i in sorted(end, key=lambda i: (end[i], data.order.index(i))):
            if left[i] and d <= end[i] and all(end[b] <= d for b in data.before[i]) and (n := min(left[i], room[d])) > 0:
                plan[i][d], left[i], room[d] = plan[i].get(d, 0) + n, left[i] - n, room[d] - n
    return (None if any(left.values()) or min(room) < 0 else plan), top, found.status


class EducationPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        data = Data(problem, params)
        if not data.new:
            raise NeedsInput(["Every topic is known already. Lower `known` where that is not so."])
        return data

    def _candidate(self, data: Data, name: str, plan: Plan) -> Candidate:
        sessions, topics = [], []
        rank = {i: n for n, i in enumerate(data.order)}
        for i, on in plan.items():
            sessions += [(d, 1, rank[i], i, "learn", n) for d, n in on.items()]
            sessions += [(d, 0, k, i, f"review {k + 1}", data.again[i]) for k, d in enumerate(data.due[max(on)] or [])]
        rows = [{"date": data.day[d].isoformat(), "topic": data.rows[i]["topic"], "kind": kind, "hours": n * BLOCK} for d, _, _, i, kind, n in sorted(sessions)]
        for i, r in enumerate(data.rows):
            known, learned = i not in data.need, i in plan
            gone = [data.rows[b]["topic"] for b in data.before.get(i, []) if b not in plan]
            topics.append(
                {
                    "topic": r["topic"],
                    "value": r["value"],
                    "state": "known" if known else "learned" if learned else "left out",
                    "finished": data.day[max(plan[i])].isoformat() if learned else None,
                    "hours": (sum(plan[i].values()) + data.again[i] * len(data.params.gaps)) * BLOCK if learned else 0.0,
                    "why": "" if known or learned else f"needs {gone[0]} first, which is left out" if gone else "no time for it",
                }
            )
        whole, got = sum(r["value"] for r in data.rows), sum(t["value"] for t in topics if t["state"] != "left out")
        spent = sum(r["hours"] for r in rows)
        totals = {
            "value": round(got, 4),
            "value_share": round(got / whole, 4) if whole else 1.0,
            "learned": len(plan),
            "left_out": len(data.new) - len(plan),
            "learning_hours": sum(r["hours"] for r in rows if r["kind"] == "learn"),
            "review_hours": sum(r["hours"] for r in rows if r["kind"] != "learn"),
            "free_hours": sum(data.room) * BLOCK - spent,
        }
        return Candidate(name=name, solution={"sessions": rows, "topics": topics, "totals": totals}, metrics=dict(totals), score=round(whole - got, 6))

    @staticmethod
    def _by_rate(data: Data) -> list[int]:
        """Those that must be learned, then the most value per hour."""
        return sorted(data.new, key=lambda i: (i not in data.must, -data.value[i] / (data.need[i] + data.again[i] * len(data.params.gaps)), i))

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "most value per hour first", place(data, self._by_rate(data)))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        began, luck = time.monotonic(), random.Random(data.seed)
        worth = lambda plan: (sum(i in plan for i in data.must), sum(data.value[i] for i in plan))  # noqa: E731
        order = self._by_rate(data)
        best = place(data, order)
        for _ in range(1500):
            if worth(best) == worth(dict.fromkeys(data.new)) or time.monotonic() > began + seconds * 0.25:  # type: ignore[arg-type]
                break
            other = list(order)
            other.insert(luck.randrange(len(other)), other.pop(luck.randrange(len(other))))
            plan = place(data, other)
            if worth(plan) >= worth(best):
                order, best = other, plan
        top, late = ceiling(data), False
        if worth(best)[0] < len(data.must) or worth(best)[1] < top - 1e-6:
            plan, bound, state = exact(data, max(1.0, seconds * 0.6))
            if state == "infeasible":
                raise Infeasible(self._short(data), [Check(name="infeasible", kind="constraint", passed=True, detail="an integer program over every day of finishing has no answer")])
            top, late = min(top, bound), state != "optimal"
            if plan is not None and worth(plan) > worth(best):
                best = plan
        c = self._candidate(data, "most value before the date", best)
        got = worth(best)[1]
        c.metrics |= {"most_possible": round(top + c.metrics["value"] - got, 4), "proven_optimal": top - got <= 1e-5 * max(1.0, top)}
        c.time_limited = late
        return [c]

    @staticmethod
    def _short(data: Data) -> list[str]:
        names = ", ".join(data.rows[i]["topic"] for i in data.must)
        old = data.room
        for more in (1.1, 1.25, 1.5, 2, 3):
            data.room = [math.floor(n * more) for n in old]
            if all(i in place(data, sorted(data.must, key=data.order.index)) for i in data.must):
                data.room = old
                return [f"The topics that must be learned do not fit with their reviews: {names}.", f"With {more:g} times the hours on every day they would."]
        data.room = old
        return [f"The topics that must be learned do not fit with their reviews: {names}.", "Start earlier, take fewer or shorter gaps between reviews, or drop a must."]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, b = best.solution, best.metrics, baseline.metrics
        findings = [Finding(status="verified", text=f"Taking the topics with the most value per hour first covers {b['value_share']:.0%} of the value, against {m['value_share']:.0%} here.")]
        findings.append(Finding(status="estimate", text="The optimizer reports that no other plan covers more value." if m["proven_optimal"] else f"The optimizer reports that no plan can cover more than {m['most_possible']:g} of value, and this one covers {m['value']:g}."))
        out = [t for t in s["topics"] if t["state"] == "left out"]
        if out:
            findings.append(Finding(status="verified", text="Left out: " + "; ".join(f"{t['topic']}, {t['why']}" for t in sorted(out, key=lambda t: -t["value"])[:4]) + (f"; and {len(out) - 4} more." if len(out) > 4 else ".")))
        if known := [t["topic"] for t in s["topics"] if t["state"] == "known"]:
            findings.append(Finding(status="assumption", text=f"Counted as known, with no time planned: {', '.join(known[:5])}. Test yourself on these early."))
        if m["free_hours"]:
            findings.append(Finding(status="verified", text=f"{m['free_hours']:g} hours stay free. Use them for old exam papers, or as a reserve for topics that take longer."))
        findings.append(Finding(status="uncertain", text="The hours per topic are guesses until the first few are done. Put the real ones in the file and plan again."))
        if data.params.gaps:
            findings.append(Finding(status="assumption", text=f"Reviews come {' and '.join(map(str, data.params.gaps))} days after a topic is finished. In a study with over 1,350 people (Cepeda and others, 2008) the best gap was 20 to 40% of the time to the test when that was a week, and 5 to 10% when it was a year."))
        return f"Covers {m['value_share']:.0%} of the value by {data.exam.isoformat()}, with {m['learned']} topics learned in {m['learning_hours']:g} hours and reviewed in {m['review_hours']:g}, and {m['left_out']} left out.", findings
