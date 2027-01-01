"""Judges the changes from the readings themselves. It imports nothing from the solver."""

from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from statistics import median
from typing import Any

from mycel.core import Check, Problem

_DAY = dt.timedelta(1)


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str) -> float:
    return float(raw.replace(",", "").strip("$£€ %"))


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    real: dict[tuple[str, str], dict[dt.date, float]] = defaultdict(dict)
    for r in _rows(problem.datasets["readings"]):
        real[r["metric"], r.get("group", "")][dt.date.fromisoformat(r["date"][:10])] = _number(r["value"])
    goals = {r["metric"]: r for r in _rows(problem.datasets["goals"])} if "goals" in problem.datasets else {}
    near = lambda a, b: abs(a - b) <= 0.0002 + 1e-6 * abs(b)  # noqa: E731

    # The missing days, and the line with a value of a week before in their place.
    full, missing = {}, set()
    for key, days in real.items():
        first, last = min(days), max(days)
        line, d = dict(days), first
        while d <= last:
            if d not in line:
                missing.add((*key, d))
                line[d] = line.get(d - 7 * _DAY, line[max(x for x in line if x < d)])
            d += _DAY
        full[key] = line
    told = {(g["metric"], g["group"], dt.date.fromisoformat(g["first"]) + i * _DAY) for g in solution["gaps"] for i in range(g["days"])}
    short = {k for k in full if len(full[k]) <= 14}
    wrong = [f"{m} {g} on {d} is {'not missing' if (m, g, d) in told else 'missing and not listed'}" for m, g, d in sorted(told ^ {x for x in missing if x[:2] not in short})]
    checks = [_check("gaps", wrong, f"{len(told)} missing days, looked for again in {len(full)} figures", "evidence")]

    wrong, spans = [], defaultdict(set)
    for c in solution["changes"]:
        key, name = (c["metric"], c["group"]), f"{c['metric']} {c['group']} from {c['from']}"
        line = full.get(key, {})
        start, end, before = dt.date.fromisoformat(c["from"]), dt.date.fromisoformat(c["to"]), [dt.date.fromisoformat(d) for d in c["compared_with"]]
        its = [start + i * _DAY for i in range((end - start).days + 1)]
        if not line or not its or any(d not in line for d in its + before) or len(set(before)) < 7 or max(before) >= start:
            wrong.append(f"{name} is not compared with days before it")
            continue
        spans[key] |= set(its)
        usual = sum(median([line[b] for b in before if b.weekday() == d.weekday()] or [line[b] for b in before]) for d in its) / len(its)
        now = sum(line[d] for d in its) / len(its)
        goal = goals.get(c["metric"], {})
        effect = "unknown" if not goal.get("good") else "better" if (now > usual) == (goal["good"].lower() == "up") else "worse"
        money = round(abs(now - usual) * len(its) * _number(goal["worth"]), 2) if goal.get("worth") and effect == "worse" else None
        if not (near(c["before"], usual) and near(c["after"], now) and near(c["extra"], (now - usual) * len(its))) or c["direction"] != ("rose" if now > usual else "fell") or c["effect"] != effect:
            wrong.append(f"{name} went from {usual:.4g} to {now:.4g}")
        elif usual and not (near(c["change"], now / usual - 1) and near(c["change_size"], abs(now / usual - 1))):
            wrong.append(f"{name} changed by {now / usual - 1:.1%}")
        elif set(before) != {d for d in line if min(before) <= d <= max(before)} - spans[key] - {x for o in solution["changes"] if (o["metric"], o["group"]) == key for x in line if o["from"] <= str(x) <= o["to"]} or len(before) < 14 and max(before) - min(before) != (len(before) - 1) * _DAY:
            wrong.append(f"{name} leaves out days that it should be compared with")
        elif (c["money"] is None) != (money is None) or money is not None and abs(c["money"] - money) > 0.02:
            wrong.append(f"{name} is worth {money}, not {c['money']}")
        elif abs(now - usual) < 0.5 * params["change_percent"] / 100 * abs(median(line.values())):
            wrong.append(f"{name} is too small to count")
        if c["over"] == (end >= max(line) - _DAY):
            wrong.append(f"{name} is {'not over' if c['over'] else 'over'}")
    checks.append(_check("changes", wrong, f"{len(solution['changes'])} changes worked out again"))

    # A week whose mean lies far outside the means of the four weeks before it.
    missed = []
    for key, line in full.items():
        days, size = sorted(line), params["change_percent"] / 100 * abs(median(line.values()))
        scatter = 1.5 * median([abs(line[b] - line[a]) for a, b in zip(days, days[7:])] or [0]) / 7**0.5
        week = [sum(line[d] for d in days[i : i + 7]) / 7 for i in range(len(days) - 6)]
        for i in range(28, len(week)):
            before = [week[i - 7 * k] for k in (1, 2, 3, 4)]
            room = max(2 * size, 4 * (max(before) - min(before)), 5 * scatter)
            if (week[i] > max(before) + room or week[i] < min(before) - room) and not set(days[i : i + 7]) & spans[key]:
                missed.append(f"{key[0]} {key[1]} was far from usual in the week from {days[i]}")
                break
    checks.append(_check("complete", missed, "no week lies far outside the four before it without being listed"))

    wrong, listed = [], {(x["metric"], x["group"], x["side"]): x for x in solution["limits"]}
    for (metric, group), line in full.items():
        if (metric, group) in short:
            continue
        last = max(line)
        for side, sign in (("low", -1), ("high", 1)):
            raw, x, name = goals.get(metric, {}).get(side, ""), listed.pop((metric, group, side), None), f"the {side} limit of {metric} {group}"
            broken = bool(raw) and sign * (line[last] - _number(raw)) > 0
            if broken != bool(x and x["state"] == "broken") or x and (not raw or x["value"] != line[last] or x["limit"] != _number(raw)):
                wrong.append(f"{name} is not as told")
            elif x and x["state"] == "near":
                # A straight line by least squares has to lead to the limit as well.
                values = [line[d] for d in sorted(line)[-28:]]
                n, mean = len(values), sum(values) / len(values)
                slope = sum((i - (n - 1) / 2) * (v - mean) for i, v in enumerate(values)) / sum((i - (n - 1) / 2) ** 2 for i in range(n))
                there = mean + slope * ((n - 1) / 2 + 2 * params["days_ahead"])
                if not 0.4 < x["slope"] / (slope or 1e-12) < 2.5 or sign * slope <= 0 or sign * (there - _number(raw)) < 0 or not last < dt.date.fromisoformat(x["day"]) <= last + (params["days_ahead"] + 1) * _DAY:
                    wrong.append(f"{name} would not be reached by a straight line")
    wrong += [f"{x['metric']} has no such limit" for x in listed.values()]
    for c in solution["chart"]:
        line = full.get((c["metric"], c["group"]), {})
        if c["start"] != str(min(line, default="")) or c["values"] != [line[d] for d in sorted(line)]:
            wrong.append(f"the chart of {c['metric']} {c['group']} is wrong")
    checks.append(_check("limits", wrong, f"{len(solution['limits'])} broken or near limits compared again", "constraint"))
    return checks
