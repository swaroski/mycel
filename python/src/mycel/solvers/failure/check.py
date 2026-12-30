"""Judges a replacement plan from the files. It imports nothing from the solver, fits by another search and adds up the
time in service day by day."""

from __future__ import annotations

import csv
import datetime as dt
import math
from typing import Any

import numpy as np
from scipy.special import ndtri

from mycel.core import Check, Problem

Lives = list[tuple[dt.date, dt.date, bool, bool]]  # start, end, failed, still running


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str) -> float:
    return float(raw.replace(",", "").strip("$£€ "))


def _fit(lives: Lives, day: dt.date, sure: float) -> tuple[str, list[tuple[float, float]], np.ndarray, np.ndarray]:
    """The verdict, and shape and scale as fitted and at both ends of the interval."""
    seen = [(max(0.5, (min(end, day) - start).days), failed and end <= day) for start, end, failed, _ in lives if start < day or failed and end <= day]
    age, dead = np.array([a for a, _ in seen], float), np.array([d for _, d in seen], bool)
    n = int(dead.sum())
    if n < 3 or np.unique(age[dead]).size < 2:
        return "too few failures", [], age, dead
    log, top = np.log(age), math.log(age.max())
    whole = lambda k: math.log(math.fsum(np.exp(k * (log - top))) / n)  # noqa: E731
    scale = lambda k: math.exp(min(700.0, top + whole(k) / k))  # noqa: E731
    # The likelihood with the best scale for each shape, which has one top.
    like = lambda k: n * math.log(k) + (k - 1) * math.fsum(log[dead]) - n * (whole(k) + k * top)  # noqa: E731
    a, b, part = math.log(1e-3), math.log(50), (math.sqrt(5) - 1) / 2
    for _ in range(90):
        c, d = b - part * (b - a), a + part * (b - a)
        a, b = (a, d) if like(math.exp(c)) >= like(math.exp(d)) else (c, b)
    best = math.exp((a + b) / 2)
    least, ends = like(best) - ndtri((1 + sure) / 2) ** 2 / 2, []
    for inside, outside in ((best, 1e-4), (best, 50.0)):
        if like(outside) < least:
            for _ in range(80):
                middle = (inside + outside) / 2
                inside, outside = (middle, outside) if like(middle) >= least else (inside, middle)
        else:
            inside = outside
        ends.append(inside)
    verdict = "wears out" if ends[0] > 1 else "fails early" if ends[1] < 1 else "no wear shown"
    return verdict, [(k, scale(k)) for k in (best, *ends)], age, dead


def _lasts(k: float, scale: float, age: Any) -> Any:
    return np.exp(-np.exp(np.minimum(700.0, k * np.log(np.maximum(age, 1e-12) / scale))))


def _costs(k: float, scale: float, planned: float, failure: float, days: int) -> np.ndarray:
    """The cost a year of replacing after 1, 2, 3 ... days."""
    ends = _lasts(k, scale, np.arange(days + 1.0))
    service = np.cumsum((ends[:-1] + 4 * _lasts(k, scale, np.arange(days) + 0.5) + ends[1:]) / 6)
    return 365.25 * (failure - (failure - planned) * ends[1:]) / service


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b, by: (a is None) == (b is None) and (a is None or abs(a - b) <= by + 2e-5 * abs(b))  # noqa: E731
    about = {r["machine"]: r for r in _rows(problem.datasets["machines"])}
    events = sorted(((dt.date.fromisoformat(r["date"][:10]), n, r["machine"], r["event"].lower()) for n, r in enumerate(_rows(problem.datasets["history"]))))
    today, ahead, sure = dt.date.fromisoformat(str(params["today"] or events[-1][0])), params["ahead"], params["sure"]
    begun: dict[str, dt.date] = {}
    lives: dict[str, list] = {}
    for day, _, m, what in events:
        if m in begun and what != "installed":
            start = begun.pop(m)
            if what == "failed" or day > start:
                lives.setdefault(m, []).append((start, day, what == "failed", False))
        if what != "removed":
            begun[m] = day
    for m, day in begun.items():
        lives.setdefault(m, []).append((day, today, False, True))
    kinds: dict[str, Lives] = {r["type"]: [] for r in about.values()}
    for m, own in lives.items():
        kinds[about[m]["type"]] += own

    broken, fits = [], {}
    if [t["type"] for t in solution["types"]] != sorted(kinds) or solution["today"] != today.isoformat():
        return [_check("types", ["the answer does not cover every type once, or takes another day for today"], "", "constraint")]
    for t in solution["types"]:
        verdict, fit, age, dead = fits[t["type"]] = _fit(kinds[t["type"]], today, sure)
        counts = (sum(r["type"] == t["type"] for r in about.values()), len(age), int(dead.sum()), float(age.sum()), verdict)
        mine: tuple = (None,) * 6
        if fit:
            (k, scale), left, far = fit[0], 1.0, 0.0
            for a in sorted(set(age[dead])):
                after = left * (1 - float(np.sum(dead[age == a])) / float(np.sum(age >= a)))
                far, left = max(far, abs((left + after) / 2 - float(_lasts(k, scale, a)))), after
            mine = (k, fit[1][0], fit[2][0], scale, scale * math.gamma(1 + 1 / k), far)
        said = [t[x] for x in ("shape", "shape_low", "shape_high", "scale_days", "average_life_days", "off_curve")]
        if tuple(t[x] for x in ("machines", "lives", "failures", "days_in_service", "wear")) != counts or not all(near(x, y, by) for x, y, by in zip(said, mine, (2e-4, 2e-4, 2e-4, 0.02, 0.02, 2e-4))):
            broken.append(f"{t['type']}: {counts[2]} failures in {counts[1]} lives, {verdict}" + (f", shape {mine[0]:.4f} ({mine[1]:.4f} to {mine[2]:.4f}), scale {mine[3]:,.2f}" if fit else ""))
    checks = [_check("lifetimes", broken, f"the lifetimes of {len(kinds)} types read from {len(events)} events and fitted again")]

    broken, better, running = [], [], {m: own[-1][0] for m, own in lives.items() if own[-1][3]}
    order = [(r["risk"] is None, -(r["risk"] or 0), r["machine"]) for r in solution["machines"]]
    if sorted(r["machine"] for r in solution["machines"]) != sorted(running) or order != sorted(order):
        broken.append("the machines are not each named once, the most at risk first")
    kept: dict[tuple, np.ndarray] = {}
    totals = {"yearly_cost": 0.0, "yearly_cost_without": 0.0, "expected_failures": 0.0, "replace_now": 0, "machines": len(running)}
    for r in solution["machines"] if not broken else ():
        m, kind = r["machine"], about[r["machine"]]["type"]
        since, (verdict, fit, *_) = running[m], fits[kind]
        age, planned, failure = (today - since).days, *(_number(about[m][k]) for k in ("planned_cost", "failure_cost"))
        mine = {"risk": None, "yearly_cost": None, "yearly_cost_without": None, "saving_low": None}
        at, on = r["replace_at_days"], None
        if fit:
            wait = lambda k, scale: 365.25 * failure / (scale * math.gamma(1 + 1 / k))  # noqa: B023, E731
            k, scale = fit[0]
            days = min(400_000, max(at or 1, int(4 * scale) + 1))
            if (kind, planned, failure, days) not in kept:
                kept[kind, planned, failure, days] = _costs(k, scale, planned, failure, days)
            costs = kept[kind, planned, failure, days]
            mine |= {"risk": 1 - float(_lasts(k, scale, age + ahead) / max(_lasts(k, scale, age), 1e-300)), "yearly_cost_without": wait(k, scale), "yearly_cost": float(costs[at - 1]) if at else wait(k, scale)}
            if at:
                on = max(today, since + dt.timedelta(at)).isoformat()
                mine["saving_low"] = min(wait(*end) - float(_costs(*end, planned, failure, at)[-1]) for end in fit[1:])
                totals["replace_now"] += on == today.isoformat()
            least = min(wait(k, scale), float(costs.min())) if verdict == "wears out" else wait(k, scale)
            if at and verdict != "wears out" or mine["yearly_cost"] > least * (1 + 3e-6) + 0.01:
                better.append(f"{m} can be had for {least:,.2f} a year")
            for key, x in zip(("yearly_cost", "yearly_cost_without", "expected_failures"), (mine["yearly_cost"], mine["yearly_cost_without"], mine["risk"])):
                totals[key] += x
        same = all(near(r[k], v, 2e-4 if k == "risk" else 0.02) for k, v in mine.items())
        if not same or (r["type"], r["since"], r["age_days"], r["replace_on"]) != (kind, since.isoformat(), age, on):
            broken.append(f"{m} is {age} days old, " + (f"fails with {mine['risk']:.2%} and costs {mine['yearly_cost']:,.2f} a year" if fit else "and nothing is known about its type"))
    broken += [f"{k} is {v:,.2f} in all" for k, v in totals.items() if not near(solution["totals"][k], v, 0.01 * (1 + len(running)))]
    checks.append(_check("machines", broken, f"age, risk, plan and cost of {len(running)} running machines worked out again"))
    if "planned" in solution:
        checks.append(_check("no better age", better, "every other age was tried for every machine that wears out, and none costs less", "optimality"))

    tests = []
    for j in (1, 2, 3, 4):
        day, chances = today - dt.timedelta(j * ahead), []
        then = {t: _fit(own, day, sure)[1] for t, own in kinds.items()}
        for m, own in lives.items():
            for start, end, failed, _ in own:
                if start < day < end and (fit := then[about[m]["type"]]):
                    last = day + dt.timedelta(ahead)
                    until = last if failed else min(end, last)
                    a, b = (float(_lasts(*fit[0], (x - start).days)) for x in (day, until))
                    chances.append((1 - b / max(a, 1e-300), m, failed and end <= last))
        if chances:
            chances.sort(key=lambda c: (-round(c[0], 8), c[1]))
            tests.append((day.isoformat(), len(chances), sum(c[0] for c in chances), math.sqrt(sum(c[0] * (1 - c[0]) for c in chances)), sum(c[2] for c in chances), sum(c[2] for c in chances[: -(-len(chances) // 4)])))
    told = [tuple(t[k] for k in ("day", "machines", "expected", "spread", "failed", "failed_in_top_quarter")) for t in solution["tests"]]
    broken = [f"on {t[0]}, {t[2]:.3f} failures were to be expected and {t[4]} happened" for t, s in zip(tests, told) if t[:2] != s[:2] or t[4:] != s[4:] or not near(s[2], t[2], 1e-3) or not near(s[3], t[3], 1e-3)]
    broken += [f"there are {len(tests)} earlier dates to test"] if len(tests) != len(told) else []
    checks.append(_check("earlier dates", broken, f"failures foretold again at {len(tests)} earlier dates and compared with what happened", "backtest"))
    return checks
