from __future__ import annotations

import datetime as dt
import math
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import finance, tables

from .check import check

CURVE = (0.25, 0.5, 0.75, 0.9, 1.0)
HOUR = dt.timedelta(hours=1)


class Params(Strict):
    price: float | None = Field(None, ge=0, description="What a kWh from the grid costs, when the hours have no price")
    feed_in: float = Field(0.0, ge=0, description="What a kWh sold to the grid earns")
    interest_percent: float = Field(0.0, ge=0, le=50, description="What borrowing the money costs a year, or what it would earn elsewhere")
    battery_efficiency: float = Field(0.85, gt=0.3, le=1, description="The share of the energy that comes out of the battery again. 0.85 is what NREL's Annual Technology Baseline uses")
    battery_hours: float = Field(4.0, ge=0.25, le=100, description="How many hours the battery takes to empty at full power")


def moment(raw: str) -> dt.datetime:
    try:
        return dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{raw!r} is not a time like 2025-03-31 14:00") from None


class Data:
    def __init__(self, problem: Problem, params: Params):
        import numpy as np

        from . import model

        self.params = params
        items = tables.read(problem.datasets["equipment"], {"item": tables.text, "cost": tables.positive, "years": tables.positive}, {"upkeep": tables.positive, "most": tables.positive})
        # The names are columns in the other file, and those are read without capitals.
        names = [r["item"].lower() for r in items]
        if len(set(names)) != len(names) or any(r["years"] == 0 for r in items):
            raise NeedsInput("Every item in equipment needs its own name and a life of more than 0 years.")
        self.items = [n for n in names if n != "battery"]
        if not self.items:
            raise NeedsInput("Add at least one generator to equipment, such as solar.")
        rows = tables.read(problem.datasets["hours"], {"time": moment, "demand": tables.positive, **{n: tables.positive for n in self.items}}, {"price": tables.positive})
        if len(rows) > 8784:
            raise TooLarge(f"There are {len(rows):,} hours, and this solver takes a year of 8,784. Pick one year.")
        if len(rows) < 48:
            raise NeedsInput("Give at least two days of hours, and a whole year if you can.")
        ask = [f"Line {b.line} of hours is not one hour after the line before. Fill gaps, and use one time without summer time." for a, b in zip(rows, rows[1:]) if b["time"].replace(tzinfo=None) - a["time"].replace(tzinfo=None) != HOUR]
        ask += [f"Line {r.line} of hours: one kW of {n} cannot make {r[n]:g} kWh in an hour. Give the production per kW." for r in rows for n in self.items if r[n] > 1.5]
        if any(r["price"] is None for r in rows) and params.price is None:
            ask.append("Say what a kWh from the grid costs, as the parameter `price` or as a column in hours.")
        if ask:
            raise NeedsInput(ask[:5])
        budget, share = math.inf, 0.0
        for c in problem.limits():
            if c.op != {"budget": "<=", "renewable_share": ">="}[c.name] or c.value < 0 or c.name == "renewable_share" and c.value > 1:
                raise NeedsInput("Give the limits as `budget <= amount` and `renewable_share >= share`, with a share from 0 to 1.")
            budget, share = (c.value, share) if c.name == "budget" else (budget, c.value)
        self.share, self.times = share, [r["time"].isoformat(sep=" ", timespec="minutes") for r in rows]
        self.has_battery = "battery" in names
        order = [items[names.index(n)] for n in [*self.items, *["battery"] * self.has_battery]]
        demand = np.array([r["demand"] for r in rows])
        if demand.sum() <= 0:
            raise NeedsInput("The site uses nothing. Fill in `demand`.")
        prices = np.array([params.price if r["price"] is None else r["price"] for r in rows], dtype=float)
        if prices.min() < params.feed_in:
            raise NeedsInput("In some hours the grid sells below the feed_in price, so buying to sell would pay without end. Check both prices.")
        none = [] if self.has_battery else [0.0]
        self.site = model.Site(
            demand, np.array([[r[n] for n in self.items] for r in rows]), prices, params.feed_in,
            np.array([finance.yearly_cost(r["cost"], r["years"], params.interest_percent / 100) + (r["upkeep"] or 0.0) for r in order] + none), np.array([r["cost"] for r in order] + none),
            np.array([math.inf if r["most"] is None else r["most"] for r in order] + none), math.sqrt(params.battery_efficiency), params.battery_hours, budget, (1 - share) * float(demand.sum()),
        )


class RenewablePlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    @staticmethod
    def _sums(d: Data, sizes: Any, flows: Any) -> dict[str, float]:
        s, w = d.site, d.site.weight
        bought = float(flows[0].sum())
        return {
            "yearly_cost": round(float(s.yearly @ sizes) + w * float(flows[0] @ s.price) - w * s.sell * float(flows[1].sum()), 4),
            "upfront": round(float(s.upfront @ sizes), 4), "renewable_share": round(1 - bought / float(s.demand.sum()), 6), "grid_kwh": round(w * bought, 3), "sold_or_unused_kwh": round(w * float(flows[1].sum()), 3),
        }

    def _candidate(self, d: Data, name: str, sizes: Any, flows: Any) -> Candidate:
        import numpy as np

        from . import model

        s, sizes, flows = d.site, np.round(sizes, 5), np.round(flows, 6)
        totals = self._sums(d, sizes, flows)
        made = [*(s.made.sum(axis=0) * sizes[:-1] * s.weight), flows[3].sum() * s.weight]
        rows = [{"item": n, "size": float(z), "unit": "kWh" if n == "battery" else "kW", "upfront": round(float(z * u), 4), "yearly_cost": round(float(z * y), 4), "yearly_kwh": round(float(m), 3)} for n, z, u, y, m in zip([*d.items, *["battery"] * d.has_battery], sizes, s.upfront, s.yearly, made)]
        hours = [dict(zip(("time", "grid", "sold", "charge", "discharge", "stored"), (t, *map(float, f)))) for t, f in zip(d.times, flows.T)]
        simple = self._sums(d, sizes, model.run(s, sizes))
        solution = {"sizes": rows, "totals": totals, "simple_rule": simple, "hours": hours}
        metrics = {"yearly_cost": round(totals["yearly_cost"], 2), "upfront_cost": round(totals["upfront"], 2), "renewable_share": round(totals["renewable_share"], 4), "grid_kwh": round(totals["grid_kwh"], 1), "unused_kwh": round(totals["sold_or_unused_kwh"], 1)}
        return Candidate(name=name, solution=solution, metrics=metrics, score=totals["yearly_cost"])

    def baseline(self, d: Data) -> Candidate:
        """A few round sizes of the generator with the cheapest kWh, each with a few batteries."""
        import numpy as np

        from . import model

        s, tries = d.site, []
        made = s.made.sum(axis=0) * s.weight
        g = min(range(len(d.items)), key=lambda i: s.yearly[i] / made[i] if made[i] else math.inf)
        need, day = float(s.demand.sum()) * s.weight, float(s.demand.mean()) * 24
        for part in (0, 0.25, 0.5, 0.75, 1, 1.5, 2, 3):
            for days in (0, 0.25, 0.5, 1, 2) if d.has_battery else (0,):
                sizes = np.zeros(len(s.yearly))
                sizes[g], sizes[-1] = min(part * need / made[g], s.most[g]) if made[g] else 0.0, min(days * day, s.most[-1])
                flows = model.run(s, sizes)
                sums = self._sums(d, sizes, flows)
                tries.append((max(0.0, d.share - sums["renewable_share"]) if sums["upfront"] <= s.budget else 9.0, sums["yearly_cost"], len(tries), sizes, flows))
        return self._candidate(d, "round sizes of the cheapest source", *min(tries, key=lambda t: t[:3])[3:])

    def propose(self, d: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from dataclasses import replace

        from . import model

        found = model.best(d.site, seconds)
        if found.status == "unbounded":
            raise NeedsInput("At this feed_in price every extra kW earns more than it costs, so there is no best size. Give the largest size that fits as `most`, or a budget.")
        if found.status == "infeasible":
            self._explain(d, seconds)
        if found.status != "optimal":
            return []
        best = self._candidate(d, "least cost", found.sizes, found.flows)
        for row, used, kept in zip(best.solution["hours"], *found.worth):
            row |= {"worth": float(used), "stored_worth": float(kept)}
        best.solution |= {"limits_worth": {"grid": max(0.0, found.share), "budget": max(0.0, found.money)}, "curve": []}
        need, other = float(d.site.demand.sum()), None
        for share in CURVE:
            # The cheapest plan for a smaller share stays the cheapest if it already covers more.
            if other is None or other.status != "optimal" or other.flows[0].sum() > (1 - share) * need:
                other = model.best(replace(d.site, budget=math.inf, bought=(1 - share) * need), seconds)
            sizes = other.sizes.round(5) if other.status == "optimal" else None
            sums = self._sums(d, sizes, model.run(d.site, sizes)) if sizes is not None else {}
            possible = {"optimal": True, "infeasible": False}.get(other.status)
            best.time_limited |= possible is None
            best.solution["curve"].append({"wanted_share": share, "possible": possible, **{k: sums.get(k) for k in ("renewable_share", "yearly_cost", "upfront")}, **{n: float(z) for n, z in zip([*d.items, "battery"], sizes if sums else [])}})
        gap = _bound(d, best)
        best.solution["bound"] = gap
        best.metrics["gap"] = round(max(0.0, best.score - gap) / max(1.0, abs(best.score)), 6)
        return [best]

    def _explain(self, d: Data, seconds: float) -> None:
        from . import model

        proof = [Check(name="infeasible", kind="constraint", passed=True, detail="the optimizer proved that the limits clash")]
        reasons, most = [], model.best(d.site, seconds, "grid")
        if most.status == "optimal":
            top = 1 - float(most.flows[0].sum()) / float(d.site.demand.sum())
            reasons.append(f"Within the budget and the largest sizes, at most {math.floor(top * 1000) / 10:g}% of the demand can do without the grid, and the limit asks for {d.share:.4g}.")
        least = model.best(d.site, seconds, "upfront")
        if least.status == "optimal" and d.site.budget < math.inf:
            reasons.append(f"It would take a budget of at least {math.ceil(float(d.site.upfront @ least.sizes)):,}.")
        raise Infeasible(reasons or ["The limits clash."], proof)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, d: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, best.solution
        buy = [r for r in s["sizes"] if r["size"] > 0.005]
        fair = b["renewable_share"] >= d.share - 1e-4 and b["upfront_cost"] <= d.site.budget + 0.01
        findings = [Finding(status="verified", text=f"The best round size of {d.items[0] if len(d.items) == 1 else 'the cheapest source'} costs {b['yearly_cost']:,.0f} a year" + ("" if fair else f" and reaches only {b['renewable_share']:.0%} without the grid") + f", against {m['yearly_cost']:,.0f} here.")]
        everything = d.site.weight * float(d.site.demand @ d.site.price)
        findings.append(Finding(status="verified", text=f"Buying everything from the grid costs {everything:,.0f} a year."))
        findings.append(Finding(status="verified", text="No other sizes are cheaper for these hours." if m["gap"] < 1e-5 else f"No other sizes can be cheaper by more than {m['gap']:.2%}."))
        rule = s["simple_rule"]
        if buy:
            findings.append(Finding(status="estimate", text=f"The battery plan knows the weather ahead. With a simple rule that does not, the same equipment costs {rule['yearly_cost']:,.0f} a year and covers {rule['renewable_share']:.0%} without the grid." if any(r["item"] == "battery" for r in buy) else "No battery is bought, so nothing hangs on knowing the weather ahead."))
        if rule["renewable_share"] < d.share - 1e-4:
            findings.append(Finding(status="uncertain", text=f"With the simple rule the share falls below the {d.share:.0%} that is wanted. Buy a little more, or use a controller with a weather forecast."))
        for r in s["curve"]:
            if r["wanted_share"] in (0.5, 0.9) and r["upfront"] is not None and r["wanted_share"] > m["renewable_share"]:
                findings.append(Finding(status="estimate", text=f"{'Without the budget, covering' if d.site.budget < math.inf else 'Covering'} {r['renewable_share']:.0%} without the grid would cost {r['yearly_cost']:,.0f} a year and {r['upfront']:,.0f} up front."))
        if len(d.times) < 8700:
            findings.append(Finding(status="uncertain", text=f"The file has {len(d.times) / 24:.0f} days, scaled up to a year. Other seasons can change the sizes a lot, so use a whole year before you buy."))
        findings.append(Finding(status="assumption", text="Costs, lifetimes and prices stay as the files say, and next years have the weather of this one."))
        text = " and ".join(filter(None, [", ".join(f"{r['size']:,.1f} {r['unit']} of {r['item']}" for r in buy[:-1]), *(f"{r['size']:,.1f} {r['unit']} of {r['item']}" for r in buy[-1:])]))
        return (f"Buy {text} for {m['upfront_cost']:,.0f}. The site then costs {m['yearly_cost']:,.0f} a year and covers {m['renewable_share']:.0%} without the grid." if buy else f"Buy nothing. The grid is cheapest, at {m['yearly_cost']:,.0f} a year."), findings


def _bound(d: Data, best: Candidate) -> float:
    """What no plan can cost less than, by the value of a kWh in each hour."""
    import numpy as np

    s, hours, extra = d.site, best.solution["hours"], best.solution["limits_worth"]
    used, kept = (np.array([h[k] for h in hours]) for k in ("worth", "stored_worth"))
    paid = s.yearly + extra["budget"] * s.upfront
    over = np.append(used @ s.made, np.maximum(0, np.roll(kept, -1) - kept).sum() + (np.maximum(0, s.keep * kept - used) + np.maximum(0, used - kept / s.keep)).sum() / s.hours) - paid
    capped = np.where(np.isfinite(s.most), s.most, 0.0)
    return float(used @ s.demand - extra["grid"] * s.bought - (extra["budget"] * s.budget if extra["budget"] else 0.0) - np.maximum(0, over) @ capped)
