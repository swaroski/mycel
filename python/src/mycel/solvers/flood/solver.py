from __future__ import annotations

import math
import time
from itertools import combinations
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from .check import check

MOST, MAX_STEPS = 14, 6000
NOTHING = 0.5  # m³ that count as no overflow
HEAVIER = (1.1, 1.25, 1.5)
RANGE = {"curve_number": (1, 100), "lag_hours": (0.01, 1000), "capacity": (0, math.inf), "volume": (0, math.inf), "release": (0, math.inf)}
KINDS = {"catchment": ("area_km2", "curve_number", "lag_hours"), "channel": ("travel_hours", "capacity"), "basin": ("volume", "release")}


class Params(Strict):
    initial_share: float = Field(0.2, ge=0, le=0.5, description="The share of the soil's storage that fills before water runs off. 0.2 is the standard of NEH 630, chapter 10, and newer studies use 0.05 with other curve numbers")


class Data:
    def __init__(self, problem: Problem, params: Params):
        import numpy as np

        from . import model

        files, amount = problem.datasets, tables.positive
        rain = tables.read(files["rain"], {"hour": tables.number, "mm": amount})
        gaps = {round(b["hour"] - a["hour"], 6) for a, b in zip(rain, rain[1:])}
        if len(gaps) != 1 or min(gaps) <= 0:
            raise NeedsInput("The steps in rain must all be equally long and follow each other, and there must be two at least. Write 0 mm for dry ones.")
        gap = rain[1]["hour"] - rain[0]["hour"]
        ask, kind, to, facts = [], {}, {}, {}
        for role, columns in KINDS.items():
            more = {"to": tables.text, **({"x": amount} if role == "channel" else {})}
            for r in tables.read(files[f"{role}s"], {role: tables.text, **dict.fromkeys(columns, amount)}, more) if f"{role}s" in files else []:
                if r[role] in kind:
                    ask.append(f"Line {r.line} of {role}s: the name {r[role]} is taken. Every element needs its own.")
                kind[r[role]], to[r[role]], facts[r[role]] = role, r["to"], {c: r[c] for c in columns}
                if role == "channel":
                    facts[r[role]]["x"] = 0.2 if r["x"] is None else r["x"]
        ask += [f"{n} flows to {t}, which is no channel or basin in the files." for n, t in to.items() if t is not None and kind.get(t) not in ("channel", "basin")]
        ask += [f"{n}: the {c} must be from {low:g} to {high:g}." for n, f in facts.items() for c, (low, high) in {**RANGE, "x": (0, 0.5)}.items() if c in f and not low <= f[c] <= high]
        self.measures, self.cost = {}, {}
        for r in tables.read(files["measures"], {"measure": tables.text, "element": tables.text, "column": tables.text, "change": tables.number}, {"cost": amount}) if "measures" in files else []:
            if r["column"] not in RANGE or r["column"] not in facts.get(r["element"], {}):
                ask.append(f"Line {r.line} of measures: {r['element']} has no {r['column']} that could be changed.")
            self.measures.setdefault(r["measure"], []).append((r["element"], r["column"], r["change"]))
            self.cost[r["measure"]] = self.cost.get(r["measure"], 0.0) + (r["cost"] or 0.0)
        limits = constraints.at_most(problem)
        self.budget, self.allowed = limits.get("budget", math.inf), limits.get("overflow")
        if ask:
            raise NeedsInput(ask[:5])
        for n, f in facts.items():
            for c in RANGE.keys() & f.keys():
                changes = [v for m in self.measures.values() for e, k, v in m if (e, k) == (n, c)]
                low, high = f[c] + sum(v for v in changes if v < 0), f[c] + sum(v for v in changes if v > 0)
                if not RANGE[c][0] <= low <= high <= RANGE[c][1]:
                    raise NeedsInput(f"The measures together would bring the {c} of {n} to {low if low < RANGE[c][0] else high:g}, and it can only be from {RANGE[c][0]:g} to {RANGE[c][1]:g}.")
        if len(self.measures) > MOST:
            raise TooLarge(f"There are {len(self.measures)} measures. Combinations are simulated one by one, so this solver takes {MOST}. Leave out those that cannot matter.")
        order: list[str] = []
        waiting = dict(to)
        while waiting:
            free = [n for n in waiting if n not in waiting.values()]
            if not free:
                raise NeedsInput(f"The water runs in a circle through {', '.join(list(waiting)[:5])}. Check `to`.")
            order += free
            waiting = {n: t for n, t in waiting.items() if n not in free}
        lags = [f["lag_hours"] + sum(min(0.0, v) for m in self.measures.values() for e, c, v in m if (e, c) == (n, "lag_hours")) for n, f in facts.items() if "lag_hours" in f]
        # Steps of at most an eighth of the shortest lag. HEC-HMS asks for 0.29 of it at most.
        self.split = max(1, math.ceil(gap / (min(lags) / 8) - 1e-9))
        step = gap / self.split
        ways = {n: 0.0 for n in order}
        for n in reversed(order):
            ways[n] = facts[n].get("travel_hours", 0.0) + (ways[to[n]] if to[n] else 0.0)
        after = 6 * max(f["lag_hours"] for f in facts.values() if "lag_hours" in f) + 5 * max(ways.values())
        steps = len(rain) * self.split + math.ceil(after / step)
        if steps > MAX_STEPS:
            raise TooLarge(f"That takes {steps:,} time steps, and this solver takes {MAX_STEPS:,}. Join catchments with a very short lag, or give a shorter storm.")
        self.fell = sum(r["mm"] for r in rain)
        mm = np.concatenate([np.repeat([r["mm"] / self.split for r in rain], self.split), np.zeros(steps - len(rain) * self.split)])
        pieces = {n: max(1, math.ceil(2 * f["travel_hours"] * f["x"] / step - 1e-9)) for n, f in facts.items() if "x" in f}
        self.start = rain[0]["hour"]
        self.net = model.Net(step, mm, params.initial_share, kind, to, order, facts, pieces)


class FloodSimulator(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    @staticmethod
    def _run(d: Data, chosen: tuple[str, ...], rain: float = 1.0) -> dict[str, dict]:
        from . import model

        return model.run(d.net, [c for m in chosen for c in d.measures[m]], rain)

    def _over(self, d: Data, chosen: tuple[str, ...], rain: float = 1.0) -> float:
        from . import model

        return model.overflow(self._run(d, chosen, rain))

    def _price(self, d: Data, chosen: tuple[str, ...]) -> float:
        return sum(d.cost[m] for m in chosen)

    def _candidate(self, d: Data, name: str, chosen: tuple[str, ...]) -> Candidate:
        import numpy as np

        from . import model

        net, now, before = d.net, self._run(d, chosen), self._run(d, ())
        hour = lambda i: round(d.start + i * net.step, 4)  # noqa: E731
        places = []
        for n in net.order:
            if net.kind[n] == "catchment":
                continue
            r = now[n]
            wet = np.flatnonzero(r["over"] > 1e-9 * max(1.0, r["over"].max()))
            over = float(r["over"].sum())
            places.append({
                "place": n, "kind": net.kind[n], "limit": r["limit"], "peak": round(r["peak"], 4), "overflow": round(over, 2),
                "first_hour": hour(wet[0]) if over > NOTHING else None, "last_hour": hour(wet[-1] + 1) if over > NOTHING else None, "overflow_before": round(float(before[n]["over"].sum()), 2),
            })
        areas = [{"catchment": n, "runoff_mm": round(float(model.runoff(net.rain, self._fact(d, chosen, n, "curve_number"), net.share).sum()), 4), "volume": round(float(now[n]["flow"].sum()), 2), "peak": round(float(now[n]["flow"].max()) / net.step / 3600, 4)} for n in net.order if net.kind[n] == "catchment"]
        ends = [n for n in net.order if net.to[n] is None]
        away, was = (sum(run[n]["flow"] for n in ends) for run in (now, before))
        ran = sum(a["runoff_mm"] * net.facts[a["catchment"]]["area_km2"] * 1000 for a in areas)
        left = sum(r["left"] for r in now.values())
        out = [{"hour": hour(i), "before": round(float(was[i : i + d.split].mean()) / net.step / 3600, 4), "after": round(float(away[i : i + d.split].mean()) / net.step / 3600, 4)} for i in range(0, len(away) - d.split + 1, d.split)]
        totals = {
            "rain_mm": round(d.fell, 4), "runoff": round(ran, 2), "left_the_map": round(float(away.sum()), 2), "still_inside": round(left, 2), "overflow": round(model.overflow(now), 2), "overflow_before": round(model.overflow(before), 2),
            "cost": round(self._price(d, chosen), 2), "peak_out": round(float(away.max()) / net.step / 3600, 4), "peak_out_before": round(float(was.max()) / net.step / 3600, 4),
        }
        solution = {"measures": [{"measure": m, "cost": d.cost[m]} for m in chosen], "places": places, "catchments": areas, "outflow": out, "totals": totals, "settings": {"step_hours": net.step, "steps": len(net.rain), "pieces": net.pieces}}
        metrics: dict[str, Any] = {k: totals[k] for k in ("overflow", "overflow_before", "cost", "peak_out", "peak_out_before")}
        metrics["balance_error"] = round(abs(ran - totals["left_the_map"] - left) / ran, 6) if ran else 0.0
        # Any plan that holds goes before any that does not.
        holds = totals["overflow"] <= max(NOTHING, d.allowed or 0.0)
        return Candidate(name=name, solution=solution, metrics=metrics, score=totals["cost"] if holds else sum(d.cost.values()) + 1 + totals["overflow"])

    @staticmethod
    def _fact(d: Data, chosen: tuple[str, ...], element: str, column: str) -> float:
        return d.net.facts[element][column] + sum(v for m in chosen for e, c, v in d.measures[m] if (e, c) == (element, column))

    def baseline(self, d: Data) -> Candidate:
        """Again and again the measure that cuts the overflow most, while the budget allows it."""
        chosen: tuple[str, ...] = ()
        now = self._over(d, chosen)
        while now > max(NOTHING, d.allowed or 0.0):
            tries = [(self._over(d, (*chosen, m)), m) for m in d.measures if m not in chosen and self._price(d, (*chosen, m)) <= d.budget + 1e-6]
            if not tries or min(tries)[0] >= now - 1e-6:
                break
            now, best = min(tries)
            chosen = (*chosen, best)
        return self._candidate(d, "largest effect first", chosen)

    def propose(self, d: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        until, target = time.monotonic() + seconds, max(NOTHING, d.allowed or 0.0)
        every = sorted((c for n in range(len(d.measures) + 1) for c in combinations(d.measures, n)), key=lambda c: (self._price(d, c), len(c)))
        steps, late, dear = [], False, None
        for chosen in every:
            if time.monotonic() > until:
                late = True
                break
            if self._price(d, chosen) > d.budget + 1e-6:
                # Only looked at to say what a larger budget would do.
                if dear is None and self._over(d, chosen) <= target:
                    dear = chosen
                    break
                continue
            over = self._over(d, chosen)
            if not steps or over <= target or over < steps[-1][1] - NOTHING:
                steps.append((chosen, over))
            if over <= target:
                break
        if late:
            # The best of the search so far and of the simple way, improved one measure at a time.
            for given in (tuple(r["measure"] for r in self.baseline(d).solution["measures"]), steps[-1][0]):
                chosen, over = given, self._over(d, given)
                for _ in d.measures:
                    near = [(self._over(d, c), self._price(d, c), c) for m in d.measures if self._price(d, c := tuple(x for x in d.measures if (x in chosen) != (x == m))) <= d.budget + 1e-6]
                    left, _, c = min(near, default=(math.inf, 0.0, ()))
                    if left >= over - NOTHING or over <= target:
                        break
                    chosen, over = c, left
                steps = [*(s for s in steps if self._price(d, s[0]) < self._price(d, chosen) and s[1] > over), (chosen, over)] if over < steps[-1][1] else steps
        chosen, over = steps[-1]
        if d.allowed is not None and over > target and not late:
            reasons = [f"The least overflow these measures reach within the budget is {math.ceil(over):,} m³, and the limit is {d.allowed:,.0f}."]
            reasons.append(f"It would take {self._price(d, dear):,.0f}, for {', '.join(dear)}." if dear else "No combination of the measures reaches it. Add measures.")
            raise Infeasible(reasons, [Check(name="infeasible", kind="simulation", passed=True, detail=f"{len(every):,} combinations of measures considered")])
        best = self._candidate(d, "cheapest that holds", chosen)
        best.time_limited = late
        best.solution["complete"] = not late
        best.solution["steps"] = [{"cost": round(self._price(d, c), 2), "overflow": round(o, 2), "measures": list(c)} for c, o in steps]
        best.solution["enough"] = {"cost": round(self._price(d, dear), 2), "measures": list(dear)} if dear else None
        best.solution["heavier"] = [{"rain": f, "overflow": round(self._over(d, chosen, f), 2), "overflow_before": round(self._over(d, (), f), 2)} for f in HEAVIER]
        return [best]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.initial_share, solution)

    def describe(self, d: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, best.solution
        worst = sorted((p for p in s["places"] if p["overflow_before"] > NOTHING), key=lambda p: -p["overflow_before"])
        where = ", ".join(f"{p['place']} ({p['overflow_before']:,.0f} m³)" for p in worst[:5])
        findings = [Finding(status="estimate", text=f"Without measures the storm goes over the banks at {where}." if worst else "Without any measure nothing overflows in this storm.")]
        still = [p for p in s["places"] if p["overflow"] > NOTHING]
        if still:
            findings.append(Finding(status="estimate", text="Still over the banks with the plan: " + ", ".join(f"{p['place']}, {p['overflow']:,.0f} m³ from hour {p['first_hour']:g} to {p['last_hour']:g}" for p in still[:4]) + "."))
        if s["enough"]:
            findings.append(Finding(status="estimate", text=f"For {s['enough']['cost']:,.0f} nothing would overflow any more, with {', '.join(s['enough']['measures'])}."))
        if d.measures and worst:
            findings.append(Finding(status="verified", text=f"Taking the measure with the largest effect first costs {b['cost']:,.0f} and leaves {b['overflow']:,.0f} m³. This plan costs {m['cost']:,.0f} and leaves {m['overflow']:,.0f}."))
        if best.time_limited:
            findings.append(Finding(status="uncertain", text="Time ran out before all combinations were simulated, so a better one may exist."))
        findings.append(Finding(status="verified", text=f"Of {s['totals']['rain_mm']:g} mm of rain {s['totals']['runoff']:,.0f} m³ run off, and all but {m['balance_error']:.2%} of that is found again at the end."))
        r = s["heavier"][1]
        findings.append(Finding(status="estimate", text=f"With a quarter more rain {r['overflow']:,.0f} m³ would go over the banks with this plan, and {r['overflow_before']:,.0f} without it."))
        findings.append(Finding(status="assumption", text="Curve numbers and lags are the ones in the files. No measured flood was used to adjust them, so take the volumes as rough."))
        findings.append(Finding(status="uncertain", text="This does not show that any place is safe. Have an engineer check it before anything is built."))
        names = ", ".join(r["measure"] for r in s["measures"])
        if not worst:
            return "Nothing overflows in this storm.", findings
        if not s["measures"]:
            return f"The storm overflows at {len(worst)} {'place' if len(worst) == 1 else 'places'}, with {m['overflow']:,.0f} m³ in all" + (", and no measure within the budget helps." if d.measures else "."), findings
        return f"Build {names} for {m['cost']:,.0f}. " + (f"The storm then stays within {'the limit' if d.allowed else 'the banks'} everywhere." if not still or d.allowed else f"That cuts the overflow from {m['overflow_before']:,.0f} to {m['overflow']:,.0f} m³."), findings
