from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MAX_ROWS, DAY = 500_000, 1440


class Params(Strict):
    min_rest_hours: float = Field(11, ge=0, le=24, description="Rest between two working days")
    max_day_hours: float = Field(12, gt=0, le=24, description="The most hours on one day, breaks not counted")
    max_week_hours: float = Field(48, gt=0, le=168, description="The most hours in a week from Monday on, breaks not counted")
    weeks: int = Field(4, ge=1, le=26, description="How many of the last full weeks are held against the agreed hours")
    over_percent: float = Field(10, ge=0, le=100, description="How far above the agreed hours those weeks may be")


def pause(raw: str) -> float:
    return tables.positive(raw)


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, files, text, date = params, problem.datasets, tables.text, tables.date
        rows = tables.read(files["hours"], {"name": text, "date": date, "start": tables.clock, "end": tables.clock}, {"break_minutes": pause})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} shifts, and this solver takes {MAX_ROWS:,}.")
        self.staff = {r["name"]: r for r in tables.read(files["staff"], {"name": text, "weekly_hours": tables.positive}, {"hourly_cost": tables.positive})} if "staff" in files else {}
        self.away = tables.read(files["absences"], {"name": text, "first": date, "last": date}) if "absences" in files else []
        ask = []
        # Each shift as minutes since the first day of the calendar.
        self.shifts: dict[str, list[tuple[int, int, dt.date, float]]] = defaultdict(list)
        for r in rows:
            length = (r["end"] - r["start"]) % DAY
            worked = length - (r["break_minutes"] or 0)
            if length == 0 or worked <= 0:
                ask.append(f"hours line {r.line}: this shift has no working time. Check its start, end and break.")
            start = r["date"].toordinal() * DAY + r["start"]
            self.shifts[r["name"]].append((start, start + length, r["date"], worked))
        for line in self.shifts.values():
            line.sort()
        ask += [f"absences line {r.line}: it ends before it begins." for r in self.away if r["last"] < r["first"]]
        if self.staff and (missing := sorted(set(self.shifts) - set(self.staff))):
            ask.append(f"staff has no row for {', '.join(missing[:5])}. Are the names written the same way in both files?")
        if ask:
            raise NeedsInput(ask[:5])
        last = max(r["date"] for r in rows)
        # The Monday after the last week that the file covers whole.
        self.until = last - dt.timedelta(last.weekday()) + dt.timedelta(7 if last.weekday() >= 4 else 0)


def at(minute: int) -> str:
    return f"{dt.date.fromordinal(minute // DAY)} {minute % DAY // 60:02d}:{minute % 60:02d}"


class HoursReview(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, whole: bool) -> Candidate:
        p, out = data.params, {k: [] for k in ("rest", "long_weeks", "long_days", "clashes", "load")}
        total = 0.0
        since = data.until - dt.timedelta(7 * p.weeks)
        away = defaultdict(list)
        for a in data.away:
            away[a["name"]].append((a["first"], a["last"]))
        for person, shifts in sorted(data.shifts.items()):
            days: dict[dt.date, float] = defaultdict(float)
            for *_, day, worked in shifts:
                days[day] += worked
            total += sum(days.values())
            weeks: dict[dt.date, float] = defaultdict(float)
            for day, worked in days.items():
                weeks[day - dt.timedelta(day.weekday())] += worked
            out["long_weeks"] += [{"name": person, "week": str(w), "hours": round(m / 60, 2)} for w, m in sorted(weeks.items()) if m > p.max_week_hours * 60]
            if not whole:
                continue
            out["long_days"] += [{"name": person, "date": str(d), "hours": round(m / 60, 2)} for d, m in sorted(days.items()) if m > p.max_day_hours * 60]
            began, ended = {}, {}
            for start, end, day, _ in shifts:
                began.setdefault(day, start)
                ended[day] = max(end, ended.get(day, 0))
            order = sorted(began)
            for a, b in zip(order, order[1:], strict=False):
                rest = began[b] - ended[a]
                if 0 <= rest < p.min_rest_hours * 60:
                    out["rest"].append({"name": person, "ended": at(ended[a]), "began": at(began[b]), "hours": round(rest / 60, 2)})
            clashes, latest = {}, 0
            for start, end, day, _ in shifts:
                if start < latest:
                    clashes[day] = "two shifts overlap"
                latest = max(latest, end)
                if any(first <= day <= last for first, last in away[person]):
                    clashes.setdefault(day, "a shift during an absence")
            out["clashes"] += [{"name": person, "date": str(d), "what": w} for d, w in sorted(clashes.items())]
            if person in data.staff:
                recent = {w: m for w, m in weeks.items() if since <= w < data.until}
                if recent:
                    mean, agreed, hourly = sum(recent.values()) / 60 / len(recent), data.staff[person]["weekly_hours"], data.staff[person]["hourly_cost"]
                    above = mean - agreed
                    out["load"].append({"name": person, "hours_a_week": round(mean, 2), "agreed": agreed, "above": round(above, 2), "share": round(above / agreed, 4) if agreed else None, "cost": round(above * hourly, 2) if hourly is not None and above > 0 else None, "weeks": len(recent), "over": len(recent) * 2 > p.weeks and mean > agreed * (1 + p.over_percent / 100)})
        out["load"].sort(key=lambda r: (-r["above"], r["name"]))
        metrics = {
            "people": len(data.shifts), "hours": round(total / 60, 2), "short_rests": len(out["rest"]), "long_weeks": len(out["long_weeks"]), "long_days": len(out["long_days"]), "clashes": len(out["clashes"]),
            "over_agreed": sum(r["over"] for r in out["load"]), "cost_a_week": round(sum(r["cost"] or 0 for r in out["load"] if r["over"]), 2),
        }
        return Candidate(name=name, solution={"since": str(since), "until": str(data.until), **out}, metrics=metrics)

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "the sum of each week", False)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "every shift against the ones around it", True)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, out = best.solution, best.metrics, []
        over = [r for r in s["load"] if r["over"]]
        for r in over[:4]:
            cost = f" The hours above that cost {r['cost']:,.2f} a week." if r["cost"] else ""
            out.append(Finding(status="verified", text=f"{r['name']} worked {r['hours_a_week']:g} hours a week since {s['since']}, and {r['agreed']:g} are agreed.{cost}"))
        under = [r for r in s["load"] if r["share"] is not None and r["share"] < -0.1]
        if over and under:
            out.append(Finding(status="verified", text=f"In the same weeks {', '.join(r['name'] for r in under[-3:])} worked less than agreed."))
        for r in sorted(s["rest"], key=lambda r: r["hours"])[:3]:
            out.append(Finding(status="verified", text=f"{r['name']} had {r['hours']:g} hours of rest before {r['began']}."))
        for r in s["clashes"][:3]:
            out.append(Finding(status="verified", text=f"{r['name']} on {r['date']}: {r['what']}. One of the entries is wrong, or a day off was worked."))
        out.append(Finding(status="uncertain", text="These are the limits you gave. Which law and which agreement applies is for somebody who knows them."))
        rests, weeks = m["short_rests"], m["long_weeks"]
        return f"{m['over_agreed']} of {m['people']} people {'works' if m['over_agreed'] == 1 else 'work'} more than agreed week after week. Rest was too short {'once' if rests == 1 else f'{rests} times'}, and {'1 week was' if weeks == 1 else f'{weeks} weeks were'} too long.", out
