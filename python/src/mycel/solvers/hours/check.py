"""Judges the review from the files. It imports nothing from the solver, and uses real dates and times where that one counts minutes."""

from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str | None) -> list[dict[str, str]]:
    if not path:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str) -> float:
    return float(raw.replace(",", "").strip("$£€ "))


def _check(name: str, told: dict[Any, tuple], true: dict[Any, tuple], count: int, fine: str, kind: str = "independent") -> Check:
    def same(a: tuple, b: tuple) -> bool:
        return all(abs(x - y) < 0.0051 if isinstance(x, float) and isinstance(y, (int, float)) and not isinstance(y, bool) else x == y for x, y in zip(a, b, strict=True))

    said = lambda k: " ".join(map(str, k)) if isinstance(k, tuple) else str(k)  # noqa: E731
    wrong = [f"{said(k)} is {'left out' if k in true else 'wrongly listed'}" for k in sorted(set(told) ^ set(true), key=str)]
    wrong += [f"{said(k)} should have {true[k]}" for k in set(told) & set(true) if not same(true[k], told[k])]
    if count != len(told):
        wrong.append("something is listed twice")
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    shifts = defaultdict(list)
    for r in _rows(problem.datasets["hours"]):
        day = dt.date.fromisoformat(r["date"][:10])
        begin = dt.datetime.combine(day, dt.time.fromisoformat(r["start"][:5].zfill(5)))
        end = dt.datetime.combine(day, dt.time.fromisoformat(r["end"][:5].zfill(5)))
        end += dt.timedelta(end <= begin)
        worked = (end - begin).total_seconds() / 3600 - (_number(r["break_minutes"]) / 60 if r.get("break_minutes") else 0)
        shifts[r["name"]].append((begin, end, worked))
    staff = {r["name"]: r for r in _rows(problem.datasets.get("staff"))}
    away = [(r["name"], dt.date.fromisoformat(r["first"][:10]), dt.date.fromisoformat(r["last"][:10])) for r in _rows(problem.datasets.get("absences"))]
    newest = max(b.date() for all_ in shifts.values() for b, *_ in all_)
    # The last week counts as whole once its Friday is in the file.
    until = next(d for d in (newest + dt.timedelta(n - 6) for n in range(14)) if d.weekday() == 0 and (d > newest or (newest - d).days < 4))
    since = until - dt.timedelta(weeks=params["weeks"])

    days, weeks = defaultdict(float), defaultdict(float)
    rest, clash, load = {}, {}, {}
    for who, mine in shifts.items():
        for begin, _, worked in mine:
            year, week, _ = begin.isocalendar()
            days[who, str(begin.date())] += worked
            weeks[who, str(dt.date.fromisocalendar(year, week, 1))] += worked
        for begin, _, _ in mine:
            # The last end among the shifts of the working day before this one.
            day = begin.date()
            if begin != min(b for b, *_ in mine if b.date() == day):
                continue
            earlier = [b.date() for b, *_ in mine if b.date() < day]
            if earlier:
                ended = max(e for b, e, _ in mine if b.date() == max(earlier))
                hours = (begin - ended).total_seconds() / 3600
                if 0 <= hours < params["min_rest_hours"]:
                    rest[who, f"{begin:%Y-%m-%d %H:%M}"] = (f"{ended:%Y-%m-%d %H:%M}", hours)
        ordered = sorted(mine)
        latest = None
        for begin, end, _ in ordered:
            day = begin.date()
            if latest is not None and begin < latest:
                clash[who, str(day)] = ("two shifts overlap",)
            elif (who, str(day)) not in clash and any(n == who and first <= day <= last for n, first, last in away):
                clash[who, str(day)] = ("a shift during an absence",)
            latest = end if latest is None else max(latest, end)
    for who in shifts:
        recent = [h for (n, w), h in weeks.items() if n == who and str(since) <= w < str(until)]
        if who in staff and recent:
            mean, agreed = sum(recent) / len(recent), _number(staff[who]["weekly_hours"])
            hourly = _number(staff[who]["hourly_cost"]) if staff[who].get("hourly_cost") else None
            load[who] = (mean, agreed, mean - agreed, mean / agreed - 1 if agreed else None, (mean - agreed) * hourly if hourly is not None and mean > agreed else None, len(recent), 2 * len(recent) > params["weeks"] and mean > agreed * (1 + params["over_percent"] / 100))
    listed = lambda key, row: {key(r): row(r) for r in solution[row_of]}  # noqa: E731
    checks = []
    row_of = "rest"
    checks.append(_check("rest", listed(lambda r: (r["name"], r["began"]), lambda r: (r["ended"], r["hours"])), rest, len(solution["rest"]), f"rest before {len(days)} working days measured again"))
    row_of = "long_weeks"
    checks.append(_check("weeks", listed(lambda r: (r["name"], r["week"]), lambda r: (r["hours"],)), {k: (h,) for k, h in weeks.items() if h > params["max_week_hours"] + 1e-9}, len(solution["long_weeks"]), f"{len(weeks)} weeks added up again"))
    row_of = "long_days"
    checks.append(_check("days", listed(lambda r: (r["name"], r["date"]), lambda r: (r["hours"],)), {k: (h,) for k, h in days.items() if h > params["max_day_hours"] + 1e-9}, len(solution["long_days"]), f"{len(days)} days added up again"))
    row_of = "clashes"
    checks.append(_check("clashes", listed(lambda r: (r["name"], r["date"]), lambda r: (r["what"],)), clash, len(solution["clashes"]), f"{sum(map(len, shifts.values()))} shifts held against each other and against {len(away)} absences", "evidence"))
    row_of = "load"
    checks.append(_check("load", listed(lambda r: r["name"], lambda r: (r["hours_a_week"], r["agreed"], r["above"], r["share"], r["cost"], r["weeks"], r["over"])), load, len(solution["load"]), f"the weeks from {since} to {until} of {len(load)} people held against what was agreed"))
    checks.append(Check(name="weeks_used", kind="constraint", passed=(solution["since"], solution["until"]) == (str(since), str(until)), detail=f"{params['weeks']} weeks up to {until}"))
    return checks
