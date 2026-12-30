"""Judges a roster from the input files. It imports nothing from `model`, reads
the files itself and works on dates and clock times instead of the optimizer's
tables, so a mistake there does not repeat here."""

from __future__ import annotations

import csv
import datetime as dt
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import groupby
from pathlib import Path
from typing import Any

from mycel.core import Check, Problem


def _csv(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _amount(raw: str | None) -> Fraction | None:
    return Fraction(raw.replace(",", "").strip("$£€ ")) if raw else None


def _runs(worked: set[int], days: int) -> list[tuple[bool, int, bool]]:
    """(working, length, touches either end of the period) for each stretch."""
    out, at = [], 0
    for working, group in groupby(range(days), key=lambda d: d in worked):
        length = len(list(group))
        out.append((working, length, at == 0 or at + length == days))
        at += length
    return out


def _check(name: str, broken: list[str], fine: str) -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind="constraint", passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check_roster(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    files = problem.datasets
    staff = {r["name"]: r for r in _csv(files["staff"])}
    shifts = {r["shift"]: r for r in _csv(files["shifts"])}
    demand = _csv(files["demand"])
    wishes = _csv(files["requests"]) if "requests" in files else []
    limits = {c.name: c.value for c in problem.limits()}
    day0 = min(dt.date.fromisoformat(r["date"][:10]) for r in demand)
    days = (max(dt.date.fromisoformat(r["date"][:10]) for r in demand) - day0).days + 1

    def span(date: dt.date, shift: str) -> tuple[dt.datetime, dt.datetime]:
        begin, end = (dt.datetime.combine(date, dt.time.fromisoformat(shifts[shift][k].zfill(5))) for k in ("start", "end"))
        return begin, end if end > begin else end + dt.timedelta(days=1)

    broken: dict[str, list[str]] = defaultdict(list)
    placed: Counter[tuple[str, str, str]] = Counter()
    by_person: dict[str, list[tuple[dt.date, str]]] = defaultdict(list)
    cost = Fraction(0)
    for a in solution["assignments"]:
        name, date, shift, skill = a["name"], dt.date.fromisoformat(a["date"]), a["shift"], a.get("skill", "")
        if name not in staff or shift not in shifts or not 0 <= (date - day0).days < days:
            broken["people"].append(f"{name} on {shift} on {date} is not in the inputs")
            continue
        held = {s.strip().lower() for s in staff[name].get("skills", "").split("|")}
        if skill and skill.lower() not in held:
            broken["skills"].append(f"{name} fills a {skill} place on {date} without that skill")
        placed[a["date"], shift, skill.lower()] += 1
        by_person[name].append((date, shift))
        begin, end = span(date, shift)
        cost += (_amount(staff[name].get("hourly_cost")) or 0) * Fraction(int((end - begin).total_seconds()), 3600)

    rest, worked = limits.get("min_rest_hours", 11.0), {}
    for name, person in staff.items():
        work = sorted(by_person[name], key=lambda w: span(*w))
        dates = [d for d, _ in work]
        if len(dates) != len(set(dates)):
            broken["one_shift_a_day"].append(f"{name} has two shifts on one day")
        for one, two in zip(work, work[1:]):
            gap = (span(*two)[0] - span(*one)[1]).total_seconds() / 3600
            if gap < rest - 1e-9:
                broken["rest"].append(f"{name} has {gap:g} hours between {one[0]} and {two[0]}")
        hours = {d: Fraction(int((span(d, s)[1] - span(d, s)[0]).total_seconds()), 3600) for d, s in work}
        total = worked[name] = sum(hours.values(), Fraction(0))
        least, most, weekly = (_amount(person.get(k)) for k in ("min_hours", "max_hours", "max_weekly_hours"))
        if (least is not None and total < least) or (most is not None and total > most):
            broken["hours"].append(f"{name} works {float(total):g} hours")
        for week in range(0, days, 7):
            if weekly is not None and sum((h for d, h in hours.items() if week <= (d - day0).days < week + 7), Fraction(0)) > weekly:
                broken["hours"].append(f"{name} passes the weekly limit in the week of {day0 + dt.timedelta(week)}")
        run_limits = [int(v) for v in (person.get("max_consecutive_days"), limits.get("max_consecutive_days")) if v not in (None, "")]
        for working, length, edge in _runs({(d - day0).days for d in dates}, days):
            if working and run_limits and length > min(run_limits):
                broken["consecutive_days"].append(f"{name} works {length} days in a row")
            low = int(person.get("min_consecutive_days" if working else "min_days_off") or 1)
            if not edge and length < low:
                broken["consecutive_days"].append(f"{name} has only {length} days {'on' if working else 'off'} in a row")
        weekends = {d - dt.timedelta(d.weekday()) for d in dates if d.weekday() >= 5}
        if person.get("max_weekends") and len(weekends) > int(person["max_weekends"]):
            broken["weekends"].append(f"{name} works {len(weekends)} weekends")
    for r in wishes:
        if r["want"].lower() == "unavailable" and any(d.isoformat() == r["date"][:10] for d, _ in by_person[r["name"]]):
            broken["unavailable"].append(f"{r['name']} is rostered on {r['date']}")

    needed: Counter[tuple[str, str, str]] = Counter()
    for r in demand:
        needed[r["date"][:10], r["shift"], r.get("skill", "").lower()] += int(r["needed"])
    total = sum(needed.values())
    filled = sum(min(n, placed[k]) for k, n in needed.items())
    share = Fraction(filled, total) if total else Fraction(1)
    if limits.get("labor_cost") is not None and cost > Fraction(str(limits["labor_cost"])) + Fraction(1, 100):
        broken["labor_cost"].append(f"the roster costs {float(cost):.2f}")

    fine = {
        "people": "everyone and every shift is in the inputs", "skills": "every place that needs a skill is filled by someone who has it",
        "one_shift_a_day": "nobody has two shifts on one day", "rest": f"at least {rest:g} hours between shifts",
        "hours": "everyone is within their hours", "consecutive_days": "every run of days on and off is within its limits",
        "weekends": "nobody works too many weekends", "unavailable": "nobody works on a day they are unavailable",
        "labor_cost": f"the roster costs {float(cost):.2f}",
    }
    checks = [_check(name, broken[name], text) for name, text in fine.items()]
    asked = limits.get("coverage", 1.0)
    checks.append(Check(name="coverage", kind="constraint", passed=float(share) >= asked - 1e-9, detail=f"{filled} of {total} places filled, {asked:.0%} asked for"))
    claimed = solution["totals"]
    same = claimed["filled"] == filled and claimed["needed"] == total and abs(claimed["labor_cost"] - float(cost)) < 0.01 * max(1, len(solution["assignments"]))
    checks.append(Check(name="totals", kind="independent", passed=same, detail=f"recomputed {filled}/{total} places and a cost of {float(cost):.2f}; the solution says {claimed['filled']}/{claimed['needed']} and {claimed['labor_cost']:.2f}"))
    if "current" in files:
        def cell(row: dict[str, Any]) -> tuple[str, str]:
            return row["shift"], (row.get("skill") or "").lower()

        dates = {(day0 + dt.timedelta(d)).isoformat() for d in range(days)}
        before = {(r["name"], r["date"][:10]): cell(r) for r in _csv(files["current"]) if r["name"] in staff and r["date"][:10] in dates}
        after = {(a["name"], a["date"]): cell(a) for a in solution["assignments"]}
        moved = sum(before.get(k) != after.get(k) for k in {*before, *after})
        checks.append(Check(name="changes", kind="independent", passed=claimed.get("changes") == moved, detail=f"counted {moved} changes from the roster in force; the solution says {claimed.get('changes')}"))
    said = {p["name"]: p for p in solution["people"]}
    wrong = [n for n, h in worked.items() if n not in said or abs(said[n]["hours"] - float(h)) > 0.006]
    for name, person in staff.items():
        most = _amount(person.get("max_hours"))
        if name in said and most and abs(said[name]["share_of_max"] - float(worked[name] / most)) > 6e-5:
            wrong.append(name)
    checks.append(Check(name="hours_of_everyone", kind="independent", passed=not wrong and len(said) == len(staff), detail=f"wrong hours for {', '.join(wrong[:3])}" if wrong else "the hours of everyone recomputed"))
    return checks


def check_benchmark(path: str, solution: dict[str, Any]) -> list[Check]:
    """The rules and the penalty as schedulingbenchmarks.org words them."""
    parts: dict[str, list[list[str]]] = {}
    for line in Path(path).read_text("utf-8").splitlines():
        if line.startswith("SECTION"):
            parts[line.strip()] = here = []
        elif line.strip() and line[0] != "#":
            here.append(line.strip().split(","))
    days = int(parts["SECTION_HORIZON"][0][0])
    length = {r[0]: int(r[1]) for r in parts["SECTION_SHIFTS"]}
    banned = {(r[0], after) for r in parts["SECTION_SHIFTS"] for after in r[2].split("|") if after}
    roster: dict[str, dict[int, str]] = {r[0]: {} for r in parts["SECTION_STAFF"]}
    broken: dict[str, list[str]] = defaultdict(list)
    for a in solution["assignments"]:
        if a["day"] in roster[a["name"]]:
            broken["one_shift_a_day"].append(f"{a['name']} has two shifts on day {a['day']}")
        roster[a["name"]][a["day"]] = a["shift"]
    for r in parts["SECTION_STAFF"]:
        name, mine = r[0], roster[r[0]]
        used = Counter(mine.values())
        for kind in r[1].split("|"):
            shift, most = kind.split("=")
            if used[shift] > int(most):
                broken["shift_counts"].append(f"{name} has {used[shift]} {shift} shifts")
        minutes = sum(length[s] for s in mine.values())
        if not int(r[3]) <= minutes <= int(r[2]):
            broken["hours"].append(f"{name} works {minutes} minutes")
        for d, s in mine.items():
            if (s, mine.get(d + 1)) in banned:
                broken["rotation"].append(f"{name} has {mine[d + 1]} after {s} on day {d + 1}")
        for working, size, edge in _runs(set(mine), days):
            if (working and size > int(r[4])) or (not edge and size < int(r[5] if working else r[6])):
                broken["consecutive_days"].append(f"{name} has {size} days {'on' if working else 'off'} in a row")
        if len({d // 7 for d in mine if d % 7 >= 5}) > int(r[7]):
            broken["weekends"].append(f"{name} works too many weekends")
    for r in parts["SECTION_DAYS_OFF"]:
        broken["days_off"] += [f"{r[0]} works on day {d}" for d in r[1:] if int(d) in roster[r[0]]]
    penalty = sum(int(w) for n, d, s, w in parts.get("SECTION_SHIFT_ON_REQUESTS", []) if roster[n].get(int(d)) != s)
    penalty += sum(int(w) for n, d, s, w in parts.get("SECTION_SHIFT_OFF_REQUESTS", []) if roster[n].get(int(d)) == s)
    for d, s, need, under, over in parts["SECTION_COVER"]:
        gap = int(need) - sum(r.get(int(d)) == s for r in roster.values())
        penalty += gap * int(under) if gap > 0 else -gap * int(over)
    rules = ("one_shift_a_day", "shift_counts", "hours", "rotation", "consecutive_days", "weekends", "days_off")
    checks = [_check(name, broken[name], "holds for everyone") for name in rules]
    claimed = solution["totals"]["penalty"]
    checks.append(Check(name="penalty", kind="independent", passed=claimed == penalty, detail=f"recomputed {penalty}; the solution says {claimed}"))
    return checks
