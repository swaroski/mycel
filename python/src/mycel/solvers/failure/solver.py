from __future__ import annotations

import datetime as dt
import math
from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from . import model
from .check import check

MAX_ROWS = 200_000
EVENTS = ("installed", "failed", "replaced", "removed")
TESTS = 4


class Params(Strict):
    today: dt.date | None = Field(None, description="The day up to which the history is complete. Left out, the date of its last row")
    ahead: int = Field(90, ge=1, le=3650, description="For how many days ahead to give the chance of a failure")
    sure: float = Field(0.9, ge=0.8, le=0.99, description="How sure to be that parts wear out before planning a replacement")


def event(raw: str) -> str:
    if raw.lower() not in EVENTS:
        raise ValueError(f"{raw!r} is not one of {', '.join(EVENTS)}. Leave out services that do not put in a new part")
    return raw.lower()


class Life:
    """One part from the day it was put in to the day it failed, was taken out, or today."""

    def __init__(self, machine: str, start: dt.date, end: dt.date, failed: bool, running: bool):
        self.machine, self.start, self.end, self.failed, self.running = machine, start, end, failed, running

    def until(self, day: dt.date) -> tuple[float, bool] | None:
        """The age it had reached by a day, and whether it had failed. A part that failed on its first day counts as half a day old."""
        if self.start >= day and not (self.failed and self.end <= day):
            return None
        end = min(self.end, day)
        return max(0.5, (end - self.start).days), self.failed and self.end <= day


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params = params
        rows = tables.read(problem.datasets["history"], {"machine": tables.text, "date": tables.date, "event": event})
        machines = tables.read(problem.datasets["machines"], {"machine": tables.text, "type": tables.text, "planned_cost": tables.positive, "failure_cost": tables.positive})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} rows of history, and this solver takes {MAX_ROWS:,}. Split the machines over several runs.")
        self.machines = {r["machine"]: r for r in machines}
        self.today = params.today or max(r["date"] for r in rows)
        ask = ["Every machine may be in machines only once."] if len(self.machines) < len(machines) else []
        if strange := sorted({r["machine"] for r in rows} - self.machines.keys()):
            ask.append(f"{', '.join(strange[:5])} has a history and is not in machines. Add its type and costs.")
        if late := [r.line for r in rows if r["date"] > self.today]:
            ask.append(f"Line {late[0]} of the history is dated after {self.today}. Set `today` to the day the history was taken.")
        self.lives: list[Life] = []
        self.unknown: list[str] = []
        by: dict[str, list[tables.Row]] = {m: [] for m in self.machines}
        for r in rows:
            by.get(r["machine"], []).append(r)
        for m, own in by.items():
            start: dt.date | None = None
            for r in sorted(own, key=lambda r: r["date"]):
                if start is None and r["event"] != "installed":
                    self.unknown.append(m)
                if start is not None and r["event"] == "installed":
                    ask.append(f"Line {r.line}: {m} is installed again without having failed, or having been replaced or removed.")
                # A part that went out on the day it came in, without failing, shows nothing.
                if start is not None and r["event"] != "installed" and (r["event"] == "failed" or r["date"] > start):
                    self.lives.append(Life(m, start, r["date"], r["event"] == "failed", False))
                # A failed or replaced part gives way to a new one on the same day.
                start = None if r["event"] == "removed" else r["date"]
            if start is not None:
                self.lives.append(Life(m, start, self.today, False, True))
        if not self.lives and not ask:
            ask.append("No machine has a known start. Add rows with the event installed.")
        if ask:
            raise NeedsInput(ask[:5])
        self.types = sorted({r["type"] for r in machines})
        self.wear = {t: self.fit(t, self.today) for t in self.types}

    def seen(self, kind: str, day: dt.date) -> tuple[np.ndarray, np.ndarray]:
        known = [x for life in self.lives if self.machines[life.machine]["type"] == kind and (x := life.until(day))]
        return np.array([a for a, _ in known], float), np.array([f for _, f in known], bool)

    def fit(self, kind: str, day: dt.date) -> model.Wear:
        return model.fit(*self.seen(kind, day), self.params.sure)


class FailurePredictor(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, plan: bool) -> Candidate:
        types, machines = [], []
        for t in data.types:
            w, (ages, failed) = data.wear[t], data.seen(t, data.today)
            known = w.state != "too few failures"
            types.append({
                "type": t, "machines": sum(r["type"] == t for r in data.machines.values()), "lives": len(ages), "failures": int(failed.sum()), "days_in_service": float(ages.sum()), "wear": w.state,
                "shape": round(w.shape, 4) if known else None, "shape_low": round(w.low[0], 4) if known else None, "shape_high": round(w.high[0], 4) if known else None,
                "scale_days": round(w.scale, 2) if known else None, "average_life_days": round(model.average(w.shape, w.scale), 2) if known else None, "off_curve": round(model.off_curve(ages, failed, w), 4) if known else None,
            })
        for life in (life for life in data.lives if life.running):
            r = data.machines[life.machine]
            w, costs, age = data.wear[r["type"]], (r["planned_cost"], r["failure_cost"]), (data.today - life.start).days
            row: dict[str, Any] = {"machine": life.machine, "type": r["type"], "since": life.start.isoformat(), "age_days": age, "risk": None, "replace_at_days": None, "replace_on": None, "yearly_cost": None, "yearly_cost_without": None, "saving_low": None}
            if w.state != "too few failures":
                best = model.best_age(w, *costs) if plan else None
                without = model.yearly(w.shape, w.scale, *costs, None)
                cost = model.yearly(w.shape, w.scale, *costs, best)
                row |= {"risk": round(1 - w.lasts(age + data.params.ahead) / max(w.lasts(age), 1e-300), 4), "yearly_cost": round(cost, 2), "yearly_cost_without": round(without, 2)}
                if best is not None:
                    row |= {"replace_at_days": best, "replace_on": max(data.today, life.start + dt.timedelta(best)).isoformat(), "saving_low": round(min(model.yearly(*end, *costs, None) - model.yearly(*end, *costs, best) for end in (w.low, w.high)), 2)}
            machines.append(row)
        machines.sort(key=lambda r: (r["risk"] is None, -(r["risk"] or 0), r["machine"]))
        costs = [r for r in machines if r["yearly_cost"] is not None]
        metrics = {
            "yearly_cost": round(sum(r["yearly_cost"] for r in costs), 2), "yearly_cost_without": round(sum(r["yearly_cost_without"] for r in costs), 2), "expected_failures": round(sum(r["risk"] for r in costs), 2),
            "replace_now": sum(r["replace_on"] == data.today.isoformat() for r in machines), "machines": len(machines),
        }
        return Candidate(name=name, solution={"machines": machines, "types": types, "tests": self._tests(data), "today": data.today.isoformat(), "totals": metrics}, metrics=metrics, score=metrics["yearly_cost"])

    def _tests(self, data: Data) -> list[dict[str, Any]]:
        """What the same method would have foretold at earlier dates, from nothing but the history up to then."""
        rows = []
        for j in range(1, TESTS + 1):
            day = data.today - dt.timedelta(j * data.params.ahead)
            wear, chances = {t: data.fit(t, day) for t in data.types}, []
            for life in data.lives:
                w = wear[data.machines[life.machine]["type"]]
                if life.start < day < life.end and w.state != "too few failures":
                    # A part taken out before its time was only at risk until then.
                    whole = day + dt.timedelta(data.params.ahead)
                    end = whole if life.failed else min(life.end, whole)
                    age = (day - life.start).days
                    p = 1 - w.lasts(age + (end - day).days) / max(w.lasts(age), 1e-300)
                    chances.append((-round(p, 9), life.machine, life.failed and life.end <= whole))
            if chances:
                chances.sort()
                rows.append({
                    "day": day.isoformat(), "machines": len(chances), "expected": round(-sum(p for p, *_ in chances), 4), "spread": round(math.sqrt(sum(-p * (1 + p) for p, *_ in chances)), 4),
                    "failed": sum(f for *_, f in chances), "failed_in_top_quarter": sum(f for *_, f in chances[: math.ceil(len(chances) / 4)]),
                })
        return rows

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "wait for each failure", plan=False)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        best = self._candidate(data, "replace at the cheapest age", plan=True)
        best.solution["planned"] = True
        return [best]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s, findings, ahead = best.metrics, best.solution, [], data.params.ahead
        plans = {r["type"]: r for r in s["machines"] if r["replace_at_days"]}
        for t in s["types"]:
            name, n = t["type"], t["failures"]
            if t["wear"] == "too few failures":
                findings.append(Finding(status="uncertain", text=f"{name}: {n} failures in {t['days_in_service']:,.0f} days of service are too few to say how long one lasts. It takes at least {model.LEAST}, at different ages. These machines are left out of the costs."))
                continue
            about = f"{name}: lasts {t['average_life_days']:,.0f} days on average, from {n} failures and {t['lives'] - n} parts that had not failed."
            if t["wear"] == "wears out" and name in plans:
                r = plans[name]
                findings.append(Finding(status="estimate", text=f"{about} It wears out, so replace it after {r['replace_at_days']:,} days. For {r['machine']} that costs {r['yearly_cost']:,.0f} a year, against {r['yearly_cost_without']:,.0f} when you wait for the failure."
                                        + ("" if r["saving_low"] > 0 else " With as little wear as the history still allows, it would save nothing.")))
            elif t["wear"] == "wears out":
                findings.append(Finding(status="estimate", text=f"{about} It wears out, but a failure costs too little more than a planned replacement for a plan to pay."))
            else:
                why = "New ones fail more often than old ones, so replacing early makes it worse. Look at how they are fitted." if t["wear"] == "fails early" else "The history does not show that old ones fail more often than new ones, so no planned replacement is claimed to pay."
                findings.append(Finding(status="uncertain" if t["wear"] == "no wear shown" else "estimate", text=f"{about} {why}"))
            if t["off_curve"] > 0.15:
                findings.append(Finding(status="uncertain", text=f"{name}: the lifetimes do not follow the fitted curve well, by up to {t['off_curve']:.0%} of the parts. There may be two kinds of failure in one, or two kinds of part."))
        if top := [r for r in s["machines"] if r["risk"]][:5]:
            findings.append(Finding(status="estimate", text=f"Most at risk in the next {ahead} days: " + ", ".join(f"{r['machine']} ({r['risk']:.0%})" for r in top) + "."))
        if s["tests"]:
            told, was, wide = sum(t["expected"] for t in s["tests"]), sum(t["failed"] for t in s["tests"]), math.sqrt(sum(t["spread"] ** 2 for t in s["tests"]))
            fine = abs(told - was) <= 2 * wide
            findings.append(Finding(status="verified" if fine else "uncertain", text=f"Asked at {len(s['tests'])} earlier dates, the same method foretold {told:.1f} failures within {ahead} days, and {was} happened." + (f" Of those, {sum(t['failed_in_top_quarter'] for t in s['tests'])} were in the quarter it put most at risk." if was else "") + ("" if fine else " That is further off than chance explains, so take the figures with care.")))
        if data.unknown:
            findings.append(Finding(status="uncertain", text=f"The history of {', '.join(sorted(set(data.unknown))[:5])} starts without an installation. The first part there has no known age and was left out."))
        if data.params.today is None:
            findings.append(Finding(status="assumption", text=f"The history is complete up to {data.today}, the date of its last row. Set `today` if it was taken later."))
        findings.append(Finding(status="assumption", text="A failed or replaced part gives way to a new one that lasts as long as any other of its type, wherever it runs."))
        if not plans:
            return f"No planned replacement is recommended. About {m['expected_failures']:.1f} of {m['machines']} machines will fail in the next {ahead} days.", findings
        return f"Replace {m['replace_now']} of {m['machines']} machines now, and the others at the age given. This costs about {m['yearly_cost']:,.0f} a year, against {m['yearly_cost_without']:,.0f} when you wait for each failure.", findings
