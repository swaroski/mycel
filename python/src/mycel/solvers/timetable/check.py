"""Judges a timetable from the input files. It imports nothing from `model` and
fills in the week cell by cell."""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from typing import Any

from mycel.core import Check, Problem


def _csv(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _names(raw: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(p.strip() for p in raw.split(";") if p.strip()))


def _whole(raw: str | None, default: int) -> int:
    return int(float(raw.replace(",", ""))) if raw else default


def _check(name: str, broken: list[str], fine: str, kind: str = "constraint") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _clashes(cells: list[tuple[str, tuple[str, int]]]) -> list[str]:
    return [f"{who} has {n} lessons on {when[0]}, period {when[1]}" for (who, when), n in Counter(cells).items() if n > 1]


def _holes(cells: list[tuple[str, tuple[str, int]]]) -> int:
    days = defaultdict(set)
    for who, (day, period) in cells:
        days[who, day].add(period)
    return sum(1 for its in days.values() for p in range(min(its), max(its)) if p not in its)


def check_school(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    files, lessons, said = problem.datasets, solution["lessons"], solution["totals"]
    wanted = {(_names(r["class"]), r["subject"]): r for r in _csv(files["lessons"])}
    rooms = {r["room"]: r for r in _csv(files["rooms"])}
    placed = defaultdict(list)
    strange = []
    for x in lessons:
        key = (_names(x["class"]), x["subject"])
        placed[key].append(x)
        if key not in wanted or x["teacher"] != wanted[key]["teacher"] or x["room"] not in rooms or x["day"] not in params["days"] or not 1 <= x["period"] <= params["periods"]:
            strange.append(f"{x['subject']} of {x['class']} on {x['day']}, period {x['period']}, is not in the files")
    for key, r in wanted.items():
        if len(placed[key]) != _whole(r["per_week"], 0):
            strange.append(f"{key[1]} of {r['class']} has {len(placed[key])} lessons, and needs {r['per_week']}")
    checks = [_check("every_lesson", strange, f"all {len(lessons)} lessons are placed, each with its own teacher")]
    if strange:
        return checks

    at = lambda x: (x["day"], x["period"])  # noqa: E731
    classes = [(c, at(x)) for x in lessons for c in _names(x["class"])]
    teachers = [(x["teacher"], at(x)) for x in lessons]
    checks.append(_check("classes", _clashes(classes), "no class has two lessons at once"))
    checks.append(_check("teachers", _clashes(teachers), "no teacher has two lessons at once"))
    broken = _clashes([(x["room"], at(x)) for x in lessons])
    for x in lessons:
        r, room = wanted[_names(x["class"]), x["subject"]], rooms[x["room"]]
        if r.get("room_kind", "") != room.get("kind", ""):
            broken.append(f"{x['subject']} of {x['class']} is in {x['room']}, which is of another kind")
        if room.get("seats") and _whole(r.get("students"), 0) > _whole(room["seats"], 0):
            broken.append(f"{x['room']} has {room['seats']} seats, and {x['class']} has {r['students']} students")
    checks.append(_check("rooms", broken, "no room is used twice at once, and each has the right kind and enough seats"))
    away = {(r["who"], r["day"].lower(), _whole(r.get("period"), 0)) for r in _csv(files["unavailable"])} if "unavailable" in files else set()
    broken = [f"{who} cannot be used on {x['day']}, period {x['period']}" for x in lessons for who in (x["teacher"], x["room"], *_names(x["class"])) if {(who, x["day"].lower(), 0), (who, x["day"].lower(), x["period"])} & away]
    checks.append(_check("absences", broken, f"all {len(away)} absences are respected"))
    broken = [f"{key[1]} of {'; '.join(key[0])} is on {day} {n} times" for key, its in placed.items() for day, n in Counter(x["day"] for x in its).items() if n > params["same_subject_per_day"]]
    checks.append(_check("per_day", broken, f"no subject is on a day more than {params['same_subject_per_day']} times"))

    short = sum(max(0, _whole(r.get("min_days"), min(_whole(r["per_week"], 0), len(params["days"]))) - len({x["day"] for x in placed[key]})) for key, r in wanted.items())
    changes = sum(len({x["room"] for x in its}) - 1 for its in placed.values() if its)
    true = {"class_gaps": _holes(classes), "teacher_gaps": _holes(teachers), "days_short": short, "room_changes": changes}
    true["penalty"] = true["class_gaps"] * params["class_gap"] + true["teacher_gaps"] * params["teacher_gap"] + short * params["day_short"] + changes * params["room_change"]
    broken = [f"{k.replace('_', ' ')} is {v}, and the plan says {said[k]}" for k, v in true.items() if said[k] != v]
    checks.append(_check("penalty", broken, f"counted again: {true['penalty']}", "independent"))
    return checks


def check_instance(path: str, solution: dict[str, Any]) -> list[Check]:
    """The hard rules and the four costs of the 2007 timetabling competition."""
    text = open(path, encoding="utf-8").read().split("COURSES:")
    head = dict(line.split(":", 1) for line in text[0].splitlines() if ":" in line)
    days, periods = int(head["Days"]), int(head["Periods_per_day"])
    courses_text, rest = text[1].split("ROOMS:")
    rooms_text, rest = rest.split("CURRICULA:")
    groups_text, rest = rest.split("UNAVAILABILITY_CONSTRAINTS:")
    table = lambda block: [line.split() for line in block.strip().splitlines() if line.strip()]  # noqa: E731
    courses = {c[0]: c for c in table(courses_text)}
    seats = {r[0]: int(r[1]) for r in table(rooms_text)}
    groups = {g[0]: set(g[2:]) for g in table(groups_text)}
    closed = {tuple(u) for u in table(rest.split("ROOM_CONSTRAINTS:")[0])}
    lessons = solution["lessons"]
    count = Counter(x["subject"] for x in lessons)
    broken = [f"{c} has {count[c]} lessons, and needs {v[2]}" for c, v in courses.items() if count[c] != int(v[2])]
    broken += [f"{x['subject']} is in an unknown place" for x in lessons if x["room"] not in seats or not 0 <= int(x["day"]) < days or not 0 <= x["period"] < periods]
    checks = [_check("every_lesson", broken, f"all {len(lessons)} lessons are placed")]
    if broken:
        return checks
    at = lambda x: (x["day"], x["period"])  # noqa: E731
    grouped = [(g, at(x)) for g, members in groups.items() for x in lessons if x["subject"] in members]
    broken = _clashes(grouped) + _clashes([(courses[x["subject"]][1], at(x)) for x in lessons]) + _clashes([(x["room"], at(x)) for x in lessons]) + _clashes([(x["subject"], at(x)) for x in lessons])
    checks.append(_check("conflicts", broken, "no curriculum, teacher, room or course is in two places at once"))
    broken = [f"{x['subject']} cannot be on day {x['day']}, period {x['period']}" for x in lessons if (x["subject"], x["day"], str(x["period"])) in closed]
    checks.append(_check("absences", broken, "no course is in a period it is closed for"))
    busy = set(grouped)
    cost = sum(max(0, int(courses[x["subject"]][4]) - seats[x["room"]]) for x in lessons)
    cost += 5 * sum(max(0, int(v[3]) - len({x["day"] for x in lessons if x["subject"] == c})) for c, v in courses.items())
    cost += 2 * sum((g, (d, p - 1)) not in busy and (g, (d, p + 1)) not in busy for g, (d, p) in busy)
    cost += sum(len({x["room"] for x in lessons if x["subject"] == c}) - 1 for c in courses)
    checks.append(_check("penalty", [] if cost == solution["totals"]["penalty"] else [f"the cost is {cost}, and the plan says {solution['totals']['penalty']}"], f"counted again: {cost}", "independent"))
    return checks
