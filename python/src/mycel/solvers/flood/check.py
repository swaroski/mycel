"""Judges a flood simulation from the files. It imports nothing from the solver. The storm is routed
by its own program, which follows the water stored in each channel instead of using coefficients."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel.core import Check, Problem

# Time and flow of the dimensionless unit hydrograph, NEH 630 chapter 16, table 16-1.
CURVE = [(0, 0), (0.1, 0.03), (0.2, 0.1), (0.3, 0.19), (0.4, 0.31), (0.5, 0.47), (0.6, 0.66), (0.7, 0.82), (0.8, 0.93), (0.9, 0.99), (1, 1), (1.1, 0.99), (1.2, 0.93), (1.3, 0.86), (1.4, 0.78), (1.5, 0.68), (1.6, 0.56), (1.7, 0.46), (1.8, 0.39), (1.9, 0.33), (2, 0.28), (2.2, 0.207), (2.4, 0.147), (2.6, 0.107), (2.8, 0.077), (3, 0.055), (3.2, 0.04), (3.4, 0.029), (3.6, 0.021), (3.8, 0.015), (4, 0.011), (4.5, 0.005), (5, 0)]


def _rows(path: str | None) -> list[dict[str, str]]:
    if path is None:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _n(raw: str | None, empty: float = 0.0) -> float:
    raw = (raw or "").replace(",", "").strip("$£€ ")
    return float(raw) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _arrived(t: float) -> float:
    """The part of the runoff that has passed by a time, in shares of the time to peak."""
    total = 0.0
    for (a, p), (b, q) in zip(CURVE, CURVE[1:]):
        if t <= a:
            break
        end = min(t, b)
        total += (end - a) * (p + p + (q - p) * (end - a) / (b - a)) / 2
    return total


def _ran(mm: float, curve: float, share: float) -> float:
    storage = 25400 / curve - 254
    return (mm - share * storage) ** 2 / (mm + (1 - share) * storage) if mm > share * storage else 0.0


class Storm:
    def __init__(self, problem: Problem, share: float, step: float, steps: int, pieces: dict[str, int]):
        files = problem.datasets
        self.rain, self.share, self.step, self.steps, self.pieces = _rows(files["rain"]), share, step, steps, pieces
        self.gap = _n(self.rain[1]["hour"]) - _n(self.rain[0]["hour"])
        self.rows = {r[k]: (k, r) for k in ("catchment", "channel", "basin") for r in _rows(files.get(f"{k}s"))}
        self.measures: dict[str, list[dict[str, str]]] = {}
        for r in _rows(files.get("measures")):
            self.measures.setdefault(r["measure"], []).append(r)
        self.known: dict[tuple, list[float]] = {}

    def cost(self, chosen: Any) -> float:
        return math.fsum(_n(r.get("cost")) for m in chosen for r in self.measures[m])

    def fact(self, name: str, column: str, chosen: Any) -> float:
        return _n(self.rows[name][1].get(column), 0.2 if column == "x" else 0.0) + math.fsum(_n(r["change"]) for m in chosen for r in self.measures[m] if r["element"] == name and r["column"].lower() == column)

    def area(self, name: str, chosen: Any, factor: float) -> list[float]:
        """The m³ per step that come from a catchment."""
        curve, lag = self.fact(name, "curve_number", chosen), self.fact(name, "lag_hours", chosen)
        key = name, curve, lag, factor
        if key not in self.known:
            per, fallen, before, depth = round(self.gap / self.step), 0.0, 0.0, []
            for r in self.rain:
                for _ in range(per):
                    fallen += _n(r["mm"]) * factor / per
                    depth.append(_ran(fallen, curve, self.share) - before)
                    before += depth[-1]
            peak, whole = self.step / 2 + lag, _arrived(5)
            passed = [_arrived(j * self.step / peak) / whole for j in range(math.ceil(5 * peak / self.step) + 1)]
            out, size = [0.0] * (self.steps + len(passed) + len(depth)), _n(self.rows[name][1]["area_km2"]) * 1000
            for i, d in enumerate(depth):
                if d:
                    for j in range(1, len(passed)):
                        out[i + j - 1] += d * size * (passed[j] - passed[j - 1])
            self.known[key] = out[: self.steps]
        return self.known[key]

    def run(self, chosen: Any = (), factor: float = 1.0) -> dict[str, dict[str, Any]]:
        done: dict[str, dict[str, Any]] = {}

        def pass_through(name: str) -> dict[str, Any]:
            if name in done:
                return done[name]
            kind, _ = self.rows[name]
            above = [pass_through(n)["flow"] for n, (_, r) in self.rows.items() if r.get("to") == name]
            flow, over, high = [math.fsum(v) for v in zip(*above)] if above else [0.0] * self.steps, [0.0] * self.steps, 0.0
            if kind == "catchment":
                flow = self.area(name, chosen, factor)
                into = flow
            elif kind == "channel":
                into, top, high = flow, self.fact(name, "capacity", chosen) * self.step * 3600, max(flow) / self.step / 3600
                over = [max(0.0, v - top) for v in flow]
                k, x = self.fact(name, "travel_hours", chosen) / self.pieces[name] / self.step, self.fact(name, "x", chosen)
                for _ in range(self.pieces[name] if 1 <= 2 * k * (1 - x) else 0):
                    held = last_in = last_out = 0.0
                    out = []
                    for v in flow:
                        # What is stored is k (x in + (1 - x) out), and it changes by what comes less what goes.
                        go = (held + (v + last_in - last_out) / 2 - k * x * v) / (k * (1 - x) + 0.5)
                        held, last_in, last_out = k * (x * v + (1 - x) * go), v, go
                        out.append(go)
                    flow = out
            else:
                into, room, gate, held, out = flow, self.fact(name, "volume", chosen), self.fact(name, "release", chosen) * self.step * 3600, 0.0, []
                for i, v in enumerate(flow):
                    let = min(held + v, gate)
                    over[i] = max(0.0, held + v - let - room)
                    high = max(high, held + v - let)
                    held = held + v - let - over[i]
                    out.append(let + over[i])
                flow = out
            done[name] = {"kind": kind, "flow": flow, "over": over, "spill": math.fsum(over), "high": high, "held": math.fsum(into) - math.fsum(flow)}
            return done[name]

        for n in self.rows:
            pass_through(n)
        return done


def check(problem: Problem, share: float, solution: dict[str, Any]) -> list[Check]:
    told, t = solution["settings"], solution["totals"]
    storm = Storm(problem, share, told["step_hours"], told["steps"], told["pieces"])
    chosen, limits, every = [r["measure"] for r in solution["measures"]], {c.name: c.value for c in problem.limits()}, storm.rows
    near = lambda a, b: math.isclose(a, b, rel_tol=2e-5, abs_tol=0.05)  # noqa: E731
    fine = lambda a, b: math.isclose(a, b, rel_tol=1e-4, abs_tol=2e-3)  # noqa: E731
    broken = [f"{m} is not in measures" for m in chosen if m not in storm.measures] + ["a measure is taken twice"] * (len(set(chosen)) != len(chosen))
    if broken:
        return [_check("measures", broken, "", "constraint")]
    lags = [storm.fact(n, "lag_hours", chosen) for n, (k, _) in every.items() if k == "catchment"]
    rivers = {n: max(1, math.ceil(2 * storm.fact(n, "travel_hours", ()) * storm.fact(n, "x", ()) / storm.step - 1e-9)) for n, (k, _) in every.items() if k == "channel"}
    per = storm.gap / storm.step
    if abs(per - round(per)) > 1e-6 or storm.step > 0.29 * min(lags) or rivers != storm.pieces or len(solution["outflow"]) != storm.steps // round(per) or storm.steps < per * len(storm.rain):
        return [_check("time steps", [f"steps of {storm.step:g} hours do not suit the storm or the network"], "")]
    now, before = storm.run(chosen), storm.run()

    cost, spill, was = storm.cost(chosen), math.fsum(r["spill"] for r in now.values()), math.fsum(r["spill"] for r in before.values())
    broken = [f"{r['measure']} costs {storm.cost([r['measure']]):,.2f}" for r in solution["measures"] if not near(storm.cost([r["measure"]]), r["cost"])]
    if cost > limits.get("budget", math.inf) + 0.01:
        broken.append(f"the measures cost {cost:,.2f}, over the budget")
    if spill > max(0.5, limits.get("overflow", math.inf)) * (1 + 1e-6) + 0.05:
        broken.append(f"{spill:,.1f} m³ overflow, over the limit")
    checks = [_check("limits", broken, f"{len(chosen)} measures for {cost:,.2f}, with {spill:,.1f} m³ over the banks", "constraint")]

    broken, begun = [], _n(storm.rain[0]["hour"])
    if sorted(p["place"] for p in solution["places"]) != sorted(rivers | {n: 1 for n, (k, _) in every.items() if k == "basin"}) or sorted(a["catchment"] for a in solution["catchments"]) != sorted(n for n, (k, _) in every.items() if k == "catchment"):
        return [*checks, _check("places", ["a place or a catchment is missing"], "")]
    for p in solution["places"]:
        n, r = p["place"], now[p["place"]]
        wet = [i for i, v in enumerate(r["over"]) if v > 1e-9 * max(1.0, *r["over"])] if r["spill"] > 0.5 else []
        hours = (begun + wet[0] * storm.step, begun + (wet[-1] + 1) * storm.step) if wet else (None, None)
        same = (hours[0] is None) == (p["first_hour"] is None) and (hours[0] is None or abs(hours[0] - p["first_hour"]) < 1.5 * storm.step and abs(hours[1] - p["last_hour"]) < 1.5 * storm.step)
        limit = storm.fact(n, "capacity" if r["kind"] == "channel" else "volume", chosen)
        # The level of a basin is told with what spills in that step.
        if not (near(limit, p["limit"]) and fine(r["high"], p["peak"]) and near(r["spill"], p["overflow"]) and near(before[n]["spill"], p["overflow_before"]) and same and p["kind"] == r["kind"]):
            broken.append(f"{n} peaks at {r['high']:,.4f} and {r['spill']:,.1f} m³ go over, not as told")
    checks.append(_check("places", broken, f"{len(solution['places'])} channels and basins routed again, with and without the measures"))

    fell = math.fsum(_n(r["mm"]) for r in storm.rain)
    depth = {n: _ran(fell, storm.fact(n, "curve_number", chosen), share) for n, (k, _) in every.items() if k == "catchment"}
    ran = math.fsum(d * _n(every[n][1]["area_km2"]) * 1000 for n, d in depth.items())
    broken = [f"the runoff of {a['catchment']} is not as told" for a in solution["catchments"] if not (fine(depth[a["catchment"]], a["runoff_mm"]) and near(depth[a["catchment"]] * _n(every[a["catchment"]][1]["area_km2"]) * 1000, a["volume"]) and fine(max(now[a["catchment"]]["flow"]) / storm.step / 3600, a["peak"]))]
    ends = [n for n, (_, r) in every.items() if not r.get("to")]
    away, once = ([math.fsum(v) for v in zip(*(run[n]["flow"] for n in ends))] for run in (now, before))
    held = math.fsum(r["held"] for r in now.values())
    if not near(ran, math.fsum(away) + held) or not (near(ran, t["runoff"]) and near(math.fsum(away), t["left_the_map"]) and near(held, t["still_inside"]) and fine(fell, t["rain_mm"])):
        broken.append(f"{ran:,.1f} m³ run off, {math.fsum(away):,.1f} leave and {held:,.1f} stay, not as told")
    checks.append(_check("balance", broken, f"{ran:,.0f} m³ run off by hand calculation, {math.fsum(away):,.0f} leave the network and {max(0, round(held)):,} are still in it"))

    rate, k = 1 / storm.step / 3600, round(per)
    broken = [f"{name} is {v:,.4f}, not {t[name]:,.4f}" for name, v in {"overflow": spill, "overflow_before": was, "cost": cost, "peak_out": max(away) * rate, "peak_out_before": max(once) * rate}.items() if not (near if name in ("overflow", "overflow_before", "cost") else fine)(v, t[name])]
    for i, r in enumerate(solution["outflow"]):
        if abs(begun + i * storm.gap - r["hour"]) > 1e-3 or not all(fine(math.fsum(s[i * k : (i + 1) * k]) / k * rate, r[c]) for s, c in ((once, "before"), (away, "after"))):
            broken.append(f"the outflow at hour {r['hour']:g} is not as told")
    checks.append(_check("totals", broken, f"the flow out of the network compared in {len(solution['outflow'])} steps"))
    if "steps" not in solution:
        return checks

    amount = lambda c, f=1.0: math.fsum(r["spill"] for r in storm.run(c, f).values())  # noqa: E731
    broken = []
    for r in [*solution["steps"], *([{**solution["enough"], "overflow": 0.0}] if solution["enough"] else [])]:
        if not near(storm.cost(r["measures"]), r["cost"]) or abs(amount(r["measures"]) - r["overflow"]) > max(0.55 + limits.get("overflow", 0.0) * (r is not solution["steps"][-1]), 1e-4 * r["overflow"]):
            broken.append(f"{', '.join(r['measures']) or 'no measure'} for {r['cost']:,.0f} is not as told")
    if any(b["cost"] < a["cost"] or b["overflow"] > a["overflow"] for a, b in zip(solution["steps"], solution["steps"][1:])) or solution["steps"][-1]["measures"] != chosen or solution["steps"][0]["measures"]:
        broken.append("the steps do not lead from nothing to the plan")
    if [r["rain"] for r in solution["heavier"]] != [1.1, 1.25, 1.5]:
        broken.append("a heavier storm is missing")
    broken += [f"with {r['rain']:g} times the rain it is not as told" for r in solution["heavier"] if not (near(amount(chosen, r["rain"]), r["overflow"]) and near(amount((), r["rain"]), r["overflow_before"]))]
    checks.append(_check("other plans", broken, f"{len(solution['steps'])} plans and {len(solution['heavier'])} heavier storms run again", "simulation"))

    target, better = max(0.5, limits.get("overflow", 0.0)), []
    for out in (None, *chosen):
        for into in (None, *(m for m in storm.measures if m not in chosen)):
            other = [m for m in chosen if m != out] + [into] * (into is not None)
            price = storm.cost(other)
            if out == into or price > limits.get("budget", math.inf) or spill <= target and price >= cost - 0.01:
                continue
            left = amount(other)
            if left <= target if spill <= target else left < spill - 1:
                better.append(f"{', '.join(other) or 'no measure'} for {price:,.0f} leaves {left:,.0f} m³")
    found = _check("no better swap", better, "leaving out, adding or swapping one measure does no better", "optimality")
    # A search that ran out of time does not claim to have the best plan.
    checks.append(found.model_copy(update={"required": solution["complete"]}))

    half = Storm(problem, share, storm.step / 2, storm.steps * 2, storm.pieces).run(chosen)
    gap = max((abs(half[n]["high"] - now[n]["high"]) / max(now[n]["high"], 1e-9) for n in half if now[n]["high"] > 0), default=0.0)
    checks.append(Check(name="half the time step", kind="simulation", passed=gap <= 0.05, required=False, detail=f"the highest flows and levels move by {gap:.1%} at most"))
    return checks
