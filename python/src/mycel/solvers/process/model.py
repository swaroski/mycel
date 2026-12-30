"""The rules a case can break, and the map that follows the most cases."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from mycel import compute

Arc = tuple[str, str]


@dataclass
class Event:
    step: str
    early: float
    late: float  # the same, or the end of the day for steps that only have a date
    who: str | None


def arcs(path: tuple[str, ...]) -> frozenset[Arc]:
    return frozenset(zip(path, path[1:]))


def said(rule: str, step: str, other: str | None, hours: float | None) -> str:
    return {"required": f"every case has {step}", "never": f"no case has {step}", "once": f"{step} happens at most once", "before": f"{step} comes before {other}", "other_person": f"{step} and {other} are done by different people",
            "followed_by": f"{step} is followed by {other}" + (f" within {hours:g} hours" if hours is not None else "")}[rule]


def broken(events: list[Event], rule: tuple, last: float, is_open: bool) -> tuple[bool, str | None]:
    """Whether the rule concerns a case, and what breaks it. Where only the date of a step is known, a rule is broken
    only if no hour of that day would keep it."""
    kind, step, other, hours = rule
    mine, theirs = [e for e in events if e.step == step], [e for e in events if e.step == other]
    if kind == "required":
        return True, None if mine or is_open else f"{step} never happened"
    if kind == "never":
        return True, f"{step} happened" if mine else None
    if kind == "once":
        return bool(mine), f"{step} happened {len(mine)} times" if len(mine) > 1 else None
    if kind == "before":
        fine = not theirs or mine and min(e.early for e in mine) <= min(e.late for e in theirs)
        return bool(theirs), None if fine else f"{other} happened before {step}" if mine else f"{other} happened without {step}"
    if kind == "other_person":
        same = {e.who for e in mine if e.who} & {e.who for e in theirs if e.who}
        return bool(mine and theirs), f"both by {min(same)}" if same else None
    for e in mine:
        after = [o.early for o in theirs if o.late >= e.early]
        if not after and not (is_open and (hours is None or last - e.late <= hours * 3600)):
            return True, f"{step} was not followed by {other}"
        if after and hours is not None and min(after) - e.late > hours * 3600:
            return True, f"{other} came {(min(after) - e.early) / 3600:.1f} hours after {step}"
    return bool(mine), None


def best_map(paths: Counter, most: float, seconds: float) -> tuple[set[Arc], bool]:
    """The connections, at most so many, along which the most cases run from their first step to their last."""
    sets: Counter = Counter()
    for path, n in paths.items():
        sets[arcs(path)] += n
    sets = Counter({s: n for s, n in sets.items() if 0 < len(s) <= most})
    model = compute.LinearModel()
    on = {a: model.var() for a in sorted({a for s in sets for a in s})}
    for s, n in sets.items():
        whole = model.var(cost=-n, integer=False)
        for a in sorted(s):
            model.add({whole: 1, on[a]: -1}, high=0)
    if len(on) <= most:
        return set(on), True
    model.add({v: 1 for v in on.values()}, high=most)
    found = model.solve("highs", seconds)
    chosen = {a for a, v in on.items() if found.values and found.values[v] > 0.5}
    # A connection that no whole case needs says nothing.
    return {a for s in sets if s <= chosen for a in s}, found.status == "optimal"
