"""Judges who gets which home from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _set(raw: str | None) -> set[str]:
    return {w.strip().lower() for w in (raw or "").split(";")} - {""}


def _check(name: str, broken: list[str], fine: str, kind: str = "independent", required: bool = True) -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine, required=required)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    number = lambda r, k: float(r[k].replace(",", ""))  # noqa: E731
    people = {r["household"]: r for r in _rows(problem.datasets["households"])}
    homes = {r["home"]: r for r in _rows(problem.datasets["homes"])}
    limits = {c.name: c.value for c in problem.limits()}
    most, spare = limits.get("rent_share", params["rent_share"]), limits.get("spare_bedrooms", params["spare_bedrooms"])
    wants = {p: (number(r, "bedrooms"), number(r, "income"), _set(r.get("needs")), _set(r.get("areas"))) for p, r in people.items()}
    has = {h: (number(r, "bedrooms"), number(r, "rent"), _set(r.get("features")), r.get("area", "").lower()) for h, r in homes.items()}

    def share(p: str, h: str) -> float:
        income, rent = wants[p][1], has[h][1]
        return rent / income if income else (math.inf if rent else 0.0)

    def wrong(p: str, h: str) -> list[str]:
        """The rules that this home breaks for this household."""
        (size, _, needs, areas), (rooms, _, features, area) = wants[p], has[h]
        out = [] if size <= rooms <= size + spare else ["bedrooms"]
        out += [] if needs <= features else ["needs"]
        out += [] if not areas or area in areas else ["area"]
        return out + ([] if share(p, h) <= most + 1e-9 else ["rent"])

    placed, left = solution["housed"], solution["left_out"]
    names, given = [r["household"] for r in placed] + [r["household"] for r in left], [r["home"] for r in placed]
    broken = [] if sorted(names) == sorted(people) else ["a household is missing, there twice or not in the file"]
    if len(set(given)) < len(given) or not set(given) <= set(homes) or sorted(solution["empty_homes"] + given) != sorted(homes):
        broken.append("a home is missing, given twice or not in the file")
    if broken:
        return [_check("one home each", broken, "", "constraint")]
    checks = [_check("one home each", [], f"{len(people)} households and {len(homes)} homes each appear once", "constraint")]
    broken = [f"{r['home']} is wrong for {r['household']}: {', '.join(bad)}" for r in placed if (bad := wrong(r["household"], r["home"]))]
    checks.append(_check("homes fit", broken, "size, needs, area and rent are right for everybody housed", "constraint"))

    # Follow every chain of moves from each household left out. It may end at no free home, and at nobody with less need.
    faults = {p: {h: wrong(p, h) for h in homes} for p in [r["household"] for r in placed + left]}
    fits = {p: [h for h in homes if not faults[p][h]] for p in people}
    key = lambda p: (-number(people[p], "points"), people[p].get("since") or "9999")  # noqa: E731
    holder, better, why = {r["home"]: r["household"] for r in placed}, [], []
    for r in left:
        p = r["household"]
        seen, todo, free = {p}, [p], ""
        for who in todo:
            for h in fits[who]:
                if h not in holder:
                    free = free or h
                elif holder[h] not in seen:
                    seen.add(holder[h])
                    todo.append(holder[h])
        lower = [q for q in seen if key(q) > key(p)]
        if free or lower:
            better.append(f"{p} could have a home if others moved" + (f", as {free} is empty" if free else f", and {lower[0]} has less need"))
        only = [share(p, h) for h in homes if faults[p][h] in ([], ["rent"])]
        least = min(only, default=math.inf)
        if fits[p]:
            reason = "a home is free" if free else "others need them more"
        elif only:
            reason = "rent too high"
        else:
            never = [k for k in ("bedrooms", "needs", "area") if all(k in bad for bad in faults[p].values())]
            reason = {"bedrooms": "no home of that size", "needs": "no home with what they need", "area": "no home in their areas"}[never[0]] if never else "no home has it all"
        beat = min((number(people[q], "points") for q in seen - {p}), default=None) if fits[p] and not free else None
        told = r["least_rent_share"]
        same = told is None if math.isinf(least) else told is not None and abs(told - least) < 1e-4
        if r["reason"] != reason or r["homes_that_fit"] != len(fits[p]) or r["points_to_beat"] != beat or not same or r["points"] != number(people[p], "points"):
            why.append(f"{p} is left out because: {reason}, with {len(fits[p])} homes that fit")
    checks.append(_check("most need met", better, f"no chain of moves gives a home to any of the {len(left)} left out without taking one from somebody with as much need", "optimality"))
    checks.append(_check("reasons", why, f"the reason of each of the {len(left)} left out found again"))

    broken = []
    for r in placed:
        p, h = r["household"], r["home"]
        if r["points"] != number(people[p], "points") or r["rent"] != has[h][1] or abs(r["rent_share"] - share(p, h)) > 1e-4 or r["spare_bedrooms"] != has[h][0] - wants[p][0]:
            broken.append(f"the row of {p} does not match the files")
    met, whole = sum(number(people[r["household"]], "points") for r in placed), sum(number(r, "points") for r in people.values())
    mine = {
        "housed": len(placed),
        "left_out": len(left),
        "points_met": met,
        "points_met_share": met / whole if whole else 1.0,
        "mean_rent_share": sum(share(r["household"], r["home"]) for r in placed) / len(placed) if placed else 0.0,
        "spare_bedrooms": sum(has[r["home"]][0] - wants[r["household"]][0] for r in placed),
        "empty_homes": len(homes) - len(placed),
    }
    broken += [f"{k} is {v:.6g}, not {solution['totals'][k]:.6g}" for k, v in mine.items() if abs(v - solution["totals"][k]) > (1e-3 if k == "points_met" else 1.01e-4)]
    checks.append(_check("figures", broken, "points, rents and spare bedrooms added up again"))
    return checks
