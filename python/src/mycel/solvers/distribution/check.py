"""Judges a distribution plan from the input files, in exact fractions. It
shares no code with the solver."""

from __future__ import annotations

import csv
from collections import defaultdict
from fractions import Fraction
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _n(raw: str | None) -> Fraction:
    return Fraction(raw.replace(",", "").strip("$£€ ")) if raw else Fraction(0)


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    files, limits = problem.datasets, {c.name: Fraction(str(c.value)) for c in problem.limits()}
    houses = {r["warehouse"]: r for r in _rows(files["warehouses"])}
    needs = {r["customer"]: _n(r["demand"]) for r in _rows(files["customers"])}
    lanes = {(r["warehouse"], r["customer"]): r for r in _rows(files["lanes"])}
    total = sum(needs.values())
    near = Fraction(1, 10**6) * max(1, total)
    open_ = [o["warehouse"] for o in solution["open"]]
    checks = []

    def say(name: str, broken: list[str], fine: str, kind: str = "constraint") -> None:
        checks.append(Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + (f" and {len(broken) - 3} more" if len(broken) > 3 else "") if broken else fine))

    got, sent, shipping, bad, slow = defaultdict(Fraction), defaultdict(Fraction), Fraction(0), [], []
    for s in solution["shipments"]:
        pair, units = (s["warehouse"], s["customer"]), Fraction(s["units"])
        if pair not in lanes or units < 0 or pair[0] not in open_:
            bad.append(f"{pair[0]} cannot ship to {pair[1]}")
            continue
        if "days" in limits and _n(lanes[pair].get("days")) > limits["days"]:
            slow.append(f"{pair[0]} to {pair[1]} takes {lanes[pair]['days']} days")
        got[pair[1]] += units
        sent[pair[0]] += units
        shipping += units * _n(lanes[pair]["cost_per_unit"])
    say("lanes", bad + slow, "every shipment uses a lane from the file that is allowed")
    say("supply", [f"{c} gets {float(got[c]):g} of {float(d):g}" for c, d in needs.items() if abs(got[c] - d) > near], f"all {len(needs)} customers get what they need")
    say("capacity", [f"{w} ships {float(u):g} of {houses[w]['capacity']}" for w, u in sent.items() if u > _n(houses[w]["capacity"]) + near], "no warehouse ships more than it can")
    lost = [w for w, r in houses.items() if r.get("keep", "").lower() in ("yes", "true", "1") and w not in open_] + [w for w in open_ if w not in houses]
    if len(set(open_)) > limits.get("warehouses", len(houses)):
        lost.append(f"{len(open_)} warehouses are open")
    say("open", lost, f"{len(open_)} warehouses are open, within the limit, and those to keep are among them")
    running = sum((_n(houses[w].get("running_cost")) for w in open_ if w in houses), Fraction(0))
    said = solution["totals"]
    slack = Fraction(1, 10**6) * max(1, shipping + running)
    off = [f"{name} is {float(real):.2f} and the plan says {said[name]:.2f}" for name, real in (("shipping", shipping), ("running", running)) if abs(Fraction(said[name]) - real) > slack]
    say("costs", off, f"shipping {float(shipping):,.2f} and running {float(running):,.2f}, added up again", "independent")

    # Prices that no lane undercuts bound every way to ship from these warehouses.
    pay = {c: Fraction(v) for c, v in solution["prices"]["customers"].items()}
    rent = {w: max(Fraction(0), Fraction(v)) for w, v in solution["prices"]["warehouses"].items()}
    allowed = [(w, c, _n(r["cost_per_unit"])) for (w, c), r in lanes.items() if w in open_ and c in needs and ("days" not in limits or _n(r.get("days")) <= limits["days"])]
    under: dict[str, Fraction] = {}
    for w, c, cost in allowed:
        under[c] = min(under.get(c, cost + rent.get(w, 0)), cost + rent.get(w, 0))
    bound = sum(needs[c] * min(pay.get(c, Fraction(0)), under.get(c, Fraction(0))) for c in needs) - sum(rent.get(w, 0) * _n(houses[w]["capacity"]) for w in open_ if w in houses)
    checks.append(Check(name="cheapest_shipping", kind="optimality", passed=shipping - bound <= slack, detail=f"no way to ship from these warehouses costs less than {float(bound):,.2f}; the plan costs {float(shipping):,.2f}"))

    broken = []
    for f in solution["failures"]:
        left = sum((_n(houses[w]["capacity"]) for w in open_ if w != f["warehouse"] and w in houses), Fraction(0))
        if Fraction(f["units_missing"]) < total - left - near or Fraction(f["units_missing"]) > total + near:
            broken.append(f"without {f['warehouse']} at least {float(total - left):g} units are missing")
    if sorted(f["warehouse"] for f in solution["failures"]) != sorted(open_):
        broken.append("not every open warehouse was tried")
    say("failures", broken, "each open warehouse was taken away once, and what is missing fits the capacity that is left", "simulation")
    return checks
