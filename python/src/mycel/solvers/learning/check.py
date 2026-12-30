"""Judges a study plan from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from datetime import date, timedelta
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _check(name: str, broken: list[str], fine: str, kind: str = "independent", required: bool = True) -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine, required=required)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    quarters = lambda hours: math.ceil(hours * 4 - 1e-9) / 4  # noqa: E731
    topics: dict[str, dict[str, Any]] = {}
    for r in _rows(problem.datasets["topics"]):
        raw = r.get("known") or "0"
        known = float(raw.rstrip("% ")) / (100 if raw.endswith("%") else 1)
        hours = float(r["hours"].replace(",", ""))
        topics[r["topic"]] = {
            "value": float(r["value"].replace(",", "")),
            "learn": quarters(hours * (1 - known)) if known < 1 else 0.0,
            "review": max(0.25, quarters(hours * params["review_share"])),
            "after": [a.strip() for a in r.get("after", "").split(";") if a.strip()],
            "must": r.get("must", "").lower() == "yes",
        }
    most = min([c.value for c in problem.limits()], default=24.0)
    room = {date.fromisoformat(r["date"]): math.floor(min(float(r["hours"]), most) * 4 + 1e-9) / 4 for r in _rows(problem.datasets["days"])}
    exam = date.fromisoformat(params["exam"]) if params["exam"] else max(room) + timedelta(1)
    room = {d: h for d, h in sorted(room.items()) if h and d < exam}

    sessions, told = solution["sessions"], {t["topic"]: t for t in solution["topics"]}
    if list(told) != list(topics) or any(s["topic"] not in topics or s["hours"] <= 0 for s in sessions):
        return [_check("topics", ["the topics are not those in the file, or a session has no time"], "")]
    spent: dict[date, float] = {}
    learned: dict[str, list[tuple[int, date, float]]] = {}
    reviews: dict[str, list[tuple[date, str, float]]] = {}
    for n, s in enumerate(sessions):
        day = date.fromisoformat(s["date"])
        spent[day] = spent.get(day, 0.0) + s["hours"]
        if s["kind"] == "learn":
            learned.setdefault(s["topic"], []).append((n, day, s["hours"]))
        else:
            reviews.setdefault(s["topic"], []).append((day, s["kind"], s["hours"]))

    broken = [f"{h:g} hours are planned on {d} and there are {room.get(d, 0):g}" for d, h in spent.items() if h > room.get(d, 0.0) + 1e-9]
    if [s["date"] for s in sessions] != sorted(s["date"] for s in sessions):
        broken.append("the sessions are not in the order of their dates")
    checks = [_check("time", broken, f"no day has more than its hours, and all are before {exam}", "constraint")]

    broken = [f"{t} must be learned and is not" for t, x in topics.items() if x["must"] and x["learn"] and t not in learned]
    for t, on in learned.items():
        if abs(sum(h for _, _, h in on) - topics[t]["learn"]) > 1e-9:
            broken.append(f"{t} takes {topics[t]['learn']:g} hours to learn")
        for a in topics[t]["after"]:
            if topics[a]["learn"] and (a not in learned or learned[a][-1][0] > on[0][0]):
                broken.append(f"{t} is begun before {a} is finished")
    checks.append(_check("order and hours", broken, f"each of {len(learned)} topics gets its hours, after those it builds on", "constraint"))

    def due(end: date) -> list[date | None]:
        return [next((d for d in room if d >= end + timedelta(g)), None) for g in params["gaps"]]

    broken = [f"{t} is reviewed and never learned" for t in reviews if t not in learned]
    for t, on in learned.items():
        wanted = [(d, f"review {k + 1}", topics[t]["review"]) for k, d in enumerate(due(on[-1][1]))]
        if sorted(reviews.get(t, []), key=lambda r: r[1]) != wanted:
            broken.append(f"the reviews of {t} should be on {', '.join(str(d) for d, _, _ in wanted)} for {topics[t]['review']:g} hours each")
    checks.append(_check("reviews", broken, f"every review is {' and '.join(map(str, params['gaps'])) or 'no'} days after its topic is finished, or on the next day with time"))

    broken, mine = [], {"value": 0.0, "learned": len(learned), "left_out": 0, "learning_hours": sum(h for on in learned.values() for _, _, h in on), "review_hours": sum(h for on in reviews.values() for _, _, h in on)}
    for t, x in topics.items():
        state = "known" if not x["learn"] else "learned" if t in learned else "left out"
        gone = [a for a in x["after"] if topics[a]["learn"] and a not in learned]
        why = "" if state != "left out" else f"needs {gone[0]} first, which is left out" if gone else "no time for it"
        hours = sum(h for _, _, h in learned.get(t, [])) + sum(h for _, _, h in reviews.get(t, []))
        row = {"topic": t, "value": x["value"], "state": state, "finished": str(learned[t][-1][1]) if t in learned else None, "hours": hours, "why": why}
        if row != told[t]:
            broken.append(f"{t} is {state}, with {hours:g} hours" + (f": {why}" if why else ""))
        mine["value"] += x["value"] * (state != "left out")
        mine["left_out"] += state == "left out"
    whole = sum(x["value"] for x in topics.values())
    mine |= {"value_share": mine["value"] / whole if whole else 1.0, "free_hours": sum(room.values()) - sum(spent.values())}
    broken += [f"{k} is {v:.6g}, not {solution['totals'][k]:.6g}" for k, v in mine.items() if abs(v - solution["totals"][k]) > 6e-5]
    checks.append(_check("figures", broken, "value and hours added up again"))

    # Try to add one topic more in the time that is free. It informs only, as better plans may need larger changes.
    free = {d: h - spent.get(d, 0.0) for d, h in room.items()}
    fits = []
    for t, x in topics.items():
        if not x["learn"] or t in learned or any(topics[a]["learn"] and a not in learned for a in x["after"]):
            continue
        start = max((learned[a][-1][1] for a in x["after"] if a in learned), default=min(room))
        sofar = 0.0
        for d in (d for d in room if d >= start):
            sofar += free[d]
            on = due(d)
            if free[d] and sofar >= x["learn"] and None not in on and all(free[e] >= x["review"] * on.count(e) for e in on):  # type: ignore[index]
                fits.append(f"{t} would still fit, finished on {d}")
                break
    checks.append(_check("no room for more", fits, "none of the topics left out fits in the free time", "optimality", required=False))
    return checks
