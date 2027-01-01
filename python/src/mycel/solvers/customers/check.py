"""Judges the list from the orders alone. It imports nothing from the solver."""

from __future__ import annotations

import csv
import datetime as dt
from collections import Counter, defaultdict
from fractions import Fraction
from typing import Any

from mycel.core import Check, Problem


def _money(raw: str) -> Fraction:
    raw = raw.replace(",", "").strip("$£€ ")
    return -Fraction(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else Fraction(raw)


def _orders(path: str) -> tuple[dict[str, Counter[int]], int]:
    """What each customer bought on each day, as the number of the day, and the last day of the file."""
    bought: dict[str, Counter[int]] = defaultdict(Counter)
    last = 0
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
            if not any(r.values()):
                continue
            day = dt.date.fromisoformat(r["date"][:10]).toordinal()
            last, have = max(last, day), bought[r["customer"]]
            if (amount := _money(r["amount"])) > 0:
                have[day] += amount
    return bought, last


def _middle(values: list[int]) -> Fraction:
    values = sorted(values)
    return Fraction(values[(len(values) - 1) // 2] + values[len(values) // 2], 2)


def _quiet(bought: dict[str, Counter[int]], last: int, params: dict[str, Any]) -> tuple[set[str], dict[str, Fraction], list[Fraction]]:
    usual, pauses = {}, []
    for c, days in bought.items():
        at = sorted(d for d in days if d <= last)
        if len(at) >= 4:
            gaps = [at[i + 1] - at[i] for i in range(len(at) - 1)]
            usual[c] = _middle(gaps)
            pauses += [Fraction(g) / usual[c] for g in gaps]
    pauses.sort()
    far = pauses[min(len(pauses) - 1, int(params["sure"] * len(pauses)))] if pauses else Fraction(0)
    return {c for c, u in usual.items() if (s := last - max(d for d in bought[c] if d <= last)) >= params["least_silence"] and s > far * u}, usual, pauses


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent", required: bool = True) -> Check:
    return Check(name=name, kind=kind, passed=not wrong, required=required, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    bought, last = _orders(problem.datasets["orders"])
    near = lambda told, true: told is not None and abs(float(told) - float(true)) < 0.006 + abs(float(true)) * 1e-9  # noqa: E731
    real, usual, pauses = _quiet(bought, last, params)
    told = {r["customer"]: r for r in solution["quiet"]}
    wrong = [f"{c} is {'left out' if c in real else 'listed and is not quiet'}" for c in sorted(real ^ set(told))]
    if solution["last_day"] != str(dt.date.fromordinal(last)) or len(told) != len(solution["quiet"]):
        wrong.append("the last day is another one, or a customer is there twice")
    for c in real & set(told):
        days, r = bought[c], told[c]
        end, begin = max(days), min(days)
        worth = sum(a for d, a in days.items() if d < end) * 365 / max(end - begin, 1)
        shorter = sum(p * usual[c] < last - end for p in pauses) / len(pauses)
        for column, fine in (("last_order", r["last_order"] == str(dt.date.fromordinal(end))), ("silent_days", r["silent_days"] == last - end), ("usual_gap", abs(r["usual_gap"] - float(usual[c])) < 0.051), ("longer_than", abs(r["longer_than"] - shorter) < 1e-3), ("orders", r["orders"] == len(days)), ("yearly", near(r["yearly"], worth))):
            if not fine:
                wrong.append(f"{column} of {c} is wrong")
    ranks = [r["rank"] for r in sorted(solution["quiet"], key=lambda r: -r["yearly"])]
    if ranks != list(range(1, len(ranks) + 1)):
        wrong.append("the ranks do not follow the yearly value")
    checks = [_check("quiet", wrong, f"the rhythm of {len(usual)} customers worked out again")]

    wrong, listed = [], {r["customer"]: r for r in solution["less"]}
    for c, days in bought.items():
        quarters = [sum(a for d, a in days.items() if 90 * n <= last - d < 90 * n + 90) for n in range(5)]
        now, before = quarters[0], quarters[1:]
        middle = sum(before, Fraction(0)) / 4
        # Two and a half standard deviations, squared, so that no root is rounded.
        spread = sum((b - middle) ** 2 for b in before) / 3
        fell = bool(days) and c not in real and min(before) > 0 and last - min(days) >= 449 and now < min(before) and 10 * now < 6 * middle and (middle - now) ** 2 > Fraction(25, 4) * spread
        r = listed.pop(c, None)
        if fell != (r is not None):
            wrong.append(f"{c} is {'left out' if fell else 'listed and buys as before'}")
        elif r and not (near(r["before"], middle) and near(r["now"], now) and abs(r["change"] - float(now / middle - 1)) < 1e-4 and near(r["yearly"], (middle - now) * 365 / 90)):
            wrong.append(f"the sums of {c} are wrong")
    wrong += [f"nobody is called {c}" for c in listed]
    checks.append(_check("less", wrong, f"five quarters of {len(bought)} customers added up again"))

    then = last - params["test_days"]
    called, known, _ = _quiet(bought, then, params)
    gone = {c for c in known if max(bought[c]) <= then}
    groups = [("called quiet", called), ("the others", set(known) - called)]
    wrong = [] if solution["tested_on"] == str(dt.date.fromordinal(then)) and len(solution["test"]) == 2 else ["it was tested on another day"]
    for (name, who), r in zip(groups, solution["test"], strict=False):
        share = len(who & gone) / len(who) if who else None
        if (r["group"], r["customers"], r["bought_nothing_since"]) != (name, len(who), len(who & gone)) or (share is None) != (r["share"] is None) or share is not None and abs(r["share"] - share) > 1e-4:
            wrong.append(f"{len(who & gone)} of {len(who)} customers in the group {name!r} bought nothing since")
    checks.append(_check("test", wrong, f"what {len(known)} customers did after {dt.date.fromordinal(then)} counted again", "backtest"))
    stayed, rest = [len(who & gone) / len(who) if who else None for _, who in groups]
    checks.append(Check(name="foresight", kind="backtest", required=False, passed=None if stayed is None or rest is None or len(called) < 5 else stayed > 2 * rest, detail=f"{len(called)} customers would have been called quiet, and {stayed or 0:.0%} of them bought nothing since, against {rest or 0:.0%} of the others"))
    return checks
