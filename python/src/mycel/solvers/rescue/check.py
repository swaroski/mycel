"""Judges a food rescue plan from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None) -> float:
    return float((raw or "0").replace(",", "") or 0)


def _minutes(raw: str) -> int:
    return int(raw.split(":")[0]) * 60 + int(raw.split(":")[1])


def _km(a: dict[str, str], b: dict[str, str]) -> float:
    if a.get("lat"):
        # The angle between two points on the globe, from their directions in space.
        def point(r: dict[str, str]) -> tuple[float, float, float]:
            p, q = math.radians(_number(r["lat"])), math.radians(_number(r["lon"]))
            return math.cos(p) * math.cos(q), math.cos(p) * math.sin(q), math.sin(p)

        return 2 * 6371.0088 * math.asin(min(1.0, math.dist(point(a), point(b)) / 2))
    return math.dist((_number(a["x"]), _number(a["y"])), (_number(b["x"]), _number(b["y"])))


def _check(name: str, broken: list[str], fine: str, kind: str = "constraint", required: bool = True) -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine, required=required)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    food = {r["donation"]: r for r in _rows(problem.datasets["donations"])}
    homes = {r["charity"]: r for r in _rows(problem.datasets["charities"])}
    vans = {r["van"]: r for r in _rows(problem.datasets["vans"])}
    spots = {**food, **homes, **vans}
    told = {(r["from"], r["to"]): math.ceil(_number(r["minutes"])) for r in _rows(problem.datasets["travel"])} if "travel" in problem.datasets else None

    def way(a: str, b: str) -> int:
        if told is not None:
            return 0 if a == b else told.get((a, b), told.get((b, a), 1440))
        return math.ceil(_km(spots[a], spots[b]) / params["speed"] * 60 - 1e-6)

    def drive(van: str, steps: list[tuple[str, str]]) -> tuple[list[str], list[tuple[int, int, float]], int]:
        """What goes wrong on this round, when each stop is and what is on board, and the minutes driven.
        A step is a donation with the charity it goes to, or with nothing when it is picked up."""
        at, free, load, aboard, wrong, times, driven = van, _minutes(vans[van]["starts"]), 0.0, set(), [], [], 0
        come = free
        for d, c in steps:
            row, to = food[d], c or d
            if to != at or not c:
                come = max(free + way(at, to), _minutes(homes[c]["opens"] if c else row["ready"]))
                driven += way(at, to)
                at, free = to, come + params["stop"]
            if c:
                if d not in aboard:
                    wrong.append(f"{van} drops {d} before it has it")
                if come > min(_minutes(row["spoils"]), _minutes(homes[c]["closes"])):
                    wrong.append(f"{d} reaches {c} too late")
                aboard.discard(d)
            else:
                if come > min(_minutes(row["spoils"]), _minutes(row["closes"]) if row.get("closes") else 1440):
                    wrong.append(f"{van} is too late for {d}")
                aboard.add(d)
            load += -_number(row["kg"]) if c else _number(row["kg"])
            if load > _number(vans[van]["room"]) + 1e-6:
                wrong.append(f"{van} has {load:g} kg on board, more than its room")
            times.append((come, free, load))
        driven += way(at, van)
        if free + way(at, van) > _minutes(vans[van]["ends"]):
            wrong.append(f"{van} is back too late")
        if aboard:
            wrong.append(f"{van} still has {', '.join(sorted(aboard))}")
        return wrong, times, driven

    stops, broken = solution["stops"], []
    unknown = [s for s in stops if s["van"] not in vans or s["donation"] not in food or (s["action"] == "drop off" and s["place"] not in homes)]
    if unknown:
        return [_check("names", [f"{unknown[0]['van']}, {unknown[0]['donation']} or {unknown[0]['place']} is not in the files"], "")]
    rounds: dict[str, list[dict[str, Any]]] = {}
    for s in stops:
        rounds.setdefault(s["van"], []).append(s)
    picked = [s["donation"] for s in stops if s["action"] == "pick up"]
    broken = [f"{d} is picked up twice" for d in set(picked) if picked.count(d) > 1]
    plans, off, driven = {}, [], 0
    for van, rows in rounds.items():
        plans[van] = [(s["donation"], s["place"] if s["action"] == "drop off" else "") for s in rows]
        wrong, times, minutes = drive(van, plans[van])
        broken += wrong
        driven += minutes
        for number, (s, (come, free, load)) in enumerate(zip(rows, times), 1):
            if (s["stop"], _minutes(s["arrive"]), _minutes(s["leave"])) != (number, come, free) or abs(s["on_board"] - load) > 1e-3 or abs(s["kg"] - _number(food[s["donation"]]["kg"])) > 1e-3:
                off.append(f"stop {number} of {van} is at {come // 60:02d}:{come % 60:02d} with {load:g} kg on board")
    checks = [_check("rounds", broken, f"{len(stops)} stops driven again, all in time and with room in the van"), _check("stops", off, "every time and load is as told", "independent")]

    got = dict.fromkeys(homes, 0.0)
    for s in stops:
        if s["action"] == "drop off":
            got[s["place"]] += _number(food[s["donation"]]["kg"])
    saved, donated, people = sum(got.values()), sum(_number(r["kg"]) for r in food.values()), sum(_number(r["people"]) for r in homes.values())
    fair = {c: _number(r["people"]) / people * saved for c, r in homes.items()}
    share = {c: got[c] / fair[c] for c in homes if fair[c]}
    lowest = min(share.values(), default=0.0)
    broken = [f"{c} gets {got[c]:g} kg and has room for {r['room']}" for c, r in homes.items() if r.get("room") and got[c] > _number(r["room"]) + 1e-6]
    values = {"wasted": donated - saved, "lowest_share": lowest}
    broken += [f"{limit.name} is {values[limit.name]:.4g}, and the limit is {limit}" for limit in problem.limits() if not limit.holds(values[limit.name], 1e-6)]
    checks.append(_check("limits", broken, f"{donated - saved:g} kg wasted, and the lowest share is {lowest:.0%}"))

    near = lambda a, b: a is not None and b is not None and math.isclose(a, b, abs_tol=6e-4, rel_tol=1e-9)  # noqa: E731
    wrong_place = sum(max(0.0, fair[c] - got[c]) for c in homes)
    mine = {"donated_kg": donated, "saved_kg": saved, "wasted_kg": donated - saved, "misplaced_kg": wrong_place, "lowest_share": lowest, "driving_minutes": driven}
    broken = [f"{k} is {v:g}, not {solution['totals'][k]}" for k, v in mine.items() if not near(v, solution["totals"][k])]
    if [r["charity"] for r in solution["charities"]] != list(homes):
        broken.append("the charities are not those in the file")
    for r in solution["charities"]:
        c = r["charity"]
        if c in homes and not (near(r["kg"], got[c]) and near(r["fair_kg"], fair[c]) and near(r["people"], _number(homes[c]["people"])) and (near(r["share"], share[c]) if c in share else r["share"] is None)):
            broken.append(f"{c} gets {got[c]:g} kg, and {fair[c]:g} would be fair")
    left = [d for d in food if d not in picked]
    if [w["donation"] for w in solution["wasted"]] != left:
        broken.append("the list of donations left behind is not right")
    for w in solution["wasted"]:
        alone = any(_number(food[w["donation"]]["kg"]) <= (_number(r["room"]) if r.get("room") else math.inf) and not drive(v, [(w["donation"], ""), (w["donation"], c)])[0] for v in vans for c, r in homes.items())
        if w["in_reach"] != alone or not near(w["kg"], _number(food[w["donation"]]["kg"])):
            broken.append(f"{w['donation']} is not as told")
    checks.append(_check("totals", broken, f"{saved:g} of {donated:g} kg saved, and every share added up again", "independent"))

    def cost(got: dict[str, float], minutes: int) -> float:
        saved = sum(got.values())
        apart = sum(max(0.0, _number(homes[c]["people"]) / people * saved - g) for c, g in got.items())
        return donated - saved + params["fairness"] * apart + 0.01 * minutes

    now, better, tried = cost(got, driven), [], 0
    for d in left:
        for van in vans:
            steps = plans.get(van, [])
            before = drive(van, steps)[2]
            for i in range(len(steps) + 1):
                for j in range(i, len(steps) + 1):
                    for c in homes:
                        tried += 1
                        more = {**got, c: got[c] + _number(food[d]["kg"])}
                        wrong, _, minutes = drive(van, [*steps[:i], (d, ""), *steps[i:j], (d, c), *steps[j:]])
                        lowest = min((g / (_number(homes[h]["people"]) * sum(more.values()) / people) for h, g in more.items() if _number(homes[h]["people"])), default=0)
                        floor = problem.limit("lowest_share")
                        if not wrong and more[c] <= (_number(homes[c]["room"]) if homes[c].get("room") else math.inf) and (floor is None or lowest >= floor.value) and cost(more, driven - before + minutes) < now - 1e-6:
                            better.append(f"{van} could also bring {d} to {c}")
    # The search may stop before it has tried everything, so this informs and does not decide.
    checks.append(_check("nothing more fits", better, f"none of {tried:,} ways to add a donation left behind works or helps", "optimality", required=False))
    return checks
