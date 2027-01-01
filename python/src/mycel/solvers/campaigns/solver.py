from __future__ import annotations

import datetime as dt
import random
from collections import defaultdict
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from . import model
from .check import check

MAX_ROWS, WEEKS, RECENT, DRAWS = 200_000, 8, 4, 400


class Params(Strict):
    change_percent: float = Field(30, gt=0, le=100, description="How far the spend of one campaign may move from what it is today")
    weeks_of_stock: float = Field(2, ge=0, le=52, description="A campaign is named when its product sells out sooner than this")


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params = params
        rows = tables.read(problem.datasets["results"], {"date": tables.date, "campaign": tables.text, "spend": tables.positive, "conversions": tables.positive}, {"revenue": tables.positive})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} rows, and this solver takes {MAX_ROWS:,}.")
        about = tables.read(problem.datasets["campaigns"], {"campaign": tables.text}, {"value": tables.positive, "least": tables.positive, "most": tables.positive, "product": tables.text, "stock": tables.positive}) if "campaigns" in problem.datasets else []
        self.about = {r["campaign"]: r for r in about}
        last = max(r["date"] for r in rows)
        # Weeks are counted back from the last day, so that the last one is whole.
        self.end, self.count = last, (last - min(r["date"] for r in rows)).days // 7 + 1
        # A first week that is not whole is left out.
        if (last - min(r["date"] for r in rows)).days % 7 != 6 and len({r["date"] for r in rows}) > self.count:
            self.count -= 1
        if self.count < WEEKS:
            raise NeedsInput(f"The file covers {self.count} weeks. It takes {WEEKS} to see how results follow spend.")
        sums: dict[str, list[list[float]]] = defaultdict(lambda: [[0.0, 0.0, 0.0] for _ in range(self.count)])
        for r in rows:
            week = self.count - 1 - (last - r["date"]).days // 7
            if week >= 0:
                for k, column in enumerate(("spend", "conversions", "revenue")):
                    sums[r["campaign"]][week][k] += r[column] or 0
        if unknown := sorted(set(self.about) - set(sums)):
            raise NeedsInput(f"campaigns names {', '.join(unknown[:5])}, which results does not have.")
        self.weeks = {n: [(s, c) for s, c, _ in w] for n, w in sums.items()}
        self.value, ask = {}, []
        for n, w in sums.items():
            given = self.about[n]["value"] if n in self.about else None
            made, sold = sum(x[2] for x in w[-WEEKS:]), sum(x[1] for x in w[-WEEKS:])
            if given is None and not made and sold:
                ask.append(n)
            self.value[n] = given if given is not None else made / sold if sold else 0.0
        if ask:
            raise NeedsInput(f"Give what one conversion earns for {', '.join(sorted(ask)[:5])}, as value in campaigns, or the revenue in results.")
        self.from_revenue = [n for n in sums if not (n in self.about and self.about[n]["value"] is not None)]
        self.now = {n: sum(s for s, _ in w[-RECENT:]) / RECENT for n, w in self.weeks.items()}
        # What cannot be delivered earns nothing from now on.
        self.worth = {n: 0.0 if n in self.about and self.about[n]["stock"] == 0 else v for n, v in self.value.items()}
        self.running = [n for n in self.weeks if self.now[n] > 0]
        if not self.running:
            raise NeedsInput("No campaign spent anything in the last four weeks.")
        limits, move = constraints.at_most(problem), params.change_percent / 100
        self.budget = limits.get("budget", sum(self.now.values()))
        self.least, self.most = {}, {}
        for n in self.running:
            a = self.about.get(n)
            own = (a["least"] if a and a["least"] is not None else 0.0), (a["most"] if a and a["most"] is not None else float("inf"))
            if own[0] > own[1]:
                raise NeedsInput(f"{n} has a least spend above its most.")
            low, high = self.now[n] * (1 - move), self.now[n] * (1 + move)
            # A limit of the campaign's own goes before the change that is allowed.
            self.least[n], self.most[n] = min(max(low, own[0]), own[1]), max(min(high, own[1]), own[0])
            if a and a["stock"] == 0:
                self.least[n] = self.most[n] = own[0]
        if sum(self.least.values()) > self.budget * (1 + 1e-9):
            raise Infeasible([f"The least that the campaigns may spend comes to {sum(self.least.values()):,.2f} a week, and the budget is {self.budget:,.2f}. Allow a larger change or lower a limit."])


class CampaignBudget(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _profit(self, data: Data, curves: dict[str, model.Curve], spend: dict[str, float]) -> float:
        return sum(data.worth[n] * curves[n].at(spend[n]) - spend[n] for n in data.running)

    def _range(self, data: Data, plan: dict[str, float]) -> list[float]:
        """The gain on other curves that the same weeks allow, nine times in ten."""
        r, gains, weeks = random.Random(0), [], {n: data.weeks[n] for n in data.running}
        fitted = model.fit(weeks)
        for _ in range(DRAWS):
            curves = model.drawn(weeks, fitted, r)
            gains.append(self._profit(data, curves, plan) - self._profit(data, curves, data.now))
        gains.sort()
        return [round(gains[int(DRAWS * q)], 2) for q in (0.05, 0.95)]

    def _candidate(self, data: Data, name: str, plan: dict[str, float]) -> Candidate:
        curves = model.fit({n: data.weeks[n] for n in data.running})
        rows, now, then = [], self._profit(data, curves, data.now), self._profit(data, curves, plan)
        low, high = self._range(data, plan)
        for n in data.running:
            c, v, a, b = curves[n], data.worth[n], data.now[n], plan[n]
            rows.append({
                "campaign": n, "now": round(a, 2), "plan": round(b, 2), "change": round(b / a - 1, 4), "conversions_now": round(c.at(a), 2), "conversions_plan": round(c.at(b), 2),
                "profit_now": round(v * c.at(a) - a, 2), "profit_plan": round(v * c.at(b) - b, 2), "gain": round(v * (c.at(b) - c.at(a)) - (b - a), 2), 
                "curve": [c.a, c.b], "value": v, "least": round(data.least[n], 2), "most": round(data.most[n], 2),
            })
        rows.sort(key=lambda r: (r["plan"] - r["now"], r["campaign"]))
        losing, unsellable = [], []
        for n in data.running:
            about = data.about.get(n)
            product = (about["product"] if about else None) or ""
            spent, sold = (sum(w[k] for w in data.weeks[n][-RECENT:]) for k in (0, 1))
            old_spent, old_sold = (sum(w[k] for w in data.weeks[n][-2 * RECENT : -RECENT]) for k in (0, 1))
            if spent > sold * data.value[n]:
                losing.append({"campaign": n, "product": product, "spend": round(spent, 2), "conversions": round(sold, 2), "earned": round(sold * data.value[n], 2), "loss": round(spent - sold * data.value[n], 2), "cost_per_conversion": round(spent / sold, 2) if sold else None, "before": round(old_spent / old_sold, 2) if old_sold else None})
            stock = about["stock"] if about else None
            if stock is not None and (stock == 0 or sold and stock / (sold / RECENT) < data.params.weeks_of_stock):
                unsellable.append({"campaign": n, "product": product or n, "stock": int(stock) if stock == int(stock) else stock, "sells_per_week": round(sold / RECENT, 2), "spend": round(data.now[n], 2), "weeks_left": round(stock / (sold / RECENT), 1) if sold else 0.0})
        losing.sort(key=lambda r: -r["loss"])
        error, plain = self._seen(data)
        solution = {
            "plan": rows, "losing": losing, "unsellable": unsellable, "range": [low, high],
            "shift": [{"campaigns": sum(abs(r["change"]) >= 0.02 for r in rows), "spend": round(sum(plan.values()), 2), "gain": round(then - now, 2), "low": low, "high": high}] if low > 0 else [], "test": {"curves": error, "average": plain},
            "weeks": data.count, "last_day": str(data.end), "budget": round(data.budget, 2),
        }
        metrics = {"gain": round(then - now, 2), "gain_low": low, "gain_high": high, "profit_now": round(now, 2), "profit_plan": round(then, 2), "budget": round(data.budget, 2), "spend": round(sum(plan.values()), 2), "losing": len(losing), "forecast_error": error}
        return Candidate(name=name, solution=solution, metrics=metrics, score=-(then - now))

    def _seen(self, data: Data) -> tuple[float, float]:
        """How far off the conversions of the last weeks would have been, from the weeks before."""
        known = {n: w[:-RECENT] for n, w in data.weeks.items() if n in data.running and any(s for s, _ in w[:-RECENT])}
        curves, off, flat, all_ = model.fit(known), 0.0, 0.0, 0.0
        for n in known:
            before = [w for w in known[n][-WEEKS:] if w[0]]
            rate = sum(c for _, c in before) / sum(s for s, _ in before) if before else 0.0
            for s, c in data.weeks[n][-RECENT:]:
                off, flat, all_ = off + abs(curves[n].at(s) - c), flat + abs(rate * s - c), all_ + c
        return (round(off / all_, 4), round(flat / all_, 4)) if all_ else (0.0, 0.0)

    def baseline(self, data: Data) -> Candidate:
        """A usual rule: money follows what each campaign brought back on average."""
        back = {n: data.worth[n] * sum(c for _, c in data.weeks[n][-WEEKS:]) / max(sum(s for s, _ in data.weeks[n][-WEEKS:]), 1e-9) for n in data.running}
        weight = {n: data.now[n] * back[n] for n in data.running}
        whole = sum(weight.values()) or 1.0
        plan = {n: min(data.most[n], max(data.least[n], data.budget * weight[n] / whole)) for n in data.running}
        if (over := sum(plan.values()) - data.budget) > 0:
            room = sum(plan[n] - data.least[n] for n in plan)
            plan = {n: p - over * (p - data.least[n]) / room for n, p in plan.items()}
        return self._candidate(data, "in proportion to what each earned", plan)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        curves = model.fit({n: data.weeks[n] for n in data.running})
        return [self._candidate(data, "same return on the last unit", model.divide(curves, data.worth, data.least, data.most, data.budget))]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, findings = best.solution, best.metrics, []
        sure = m["gain_low"] > 0
        for r in s["losing"][:5]:
            was = f", and {r['before']:,.2f} in the four weeks before" if r["before"] and r["cost_per_conversion"] else ""
            each = f" One conversion cost {r['cost_per_conversion']:,.2f}{was}." if r["cost_per_conversion"] else ""
            findings.append(Finding(status="verified", text=f"{r['campaign']} cost {r['spend']:,.2f} in the last four weeks and earned {r['earned']:,.2f}.{each}"))
        for r in s["unsellable"][:5]:
            findings.append(Finding(status="verified", text=f"{r['campaign']} spends {r['spend']:,.2f} a week on {r['product']}, which {'is sold out' if not r['stock'] else 'sells out in ' + format(r['weeks_left'], '.1f') + ' weeks'}."))
        findings.append(Finding(status="estimate", text=f"The plan is expected to change the weekly profit by {m['gain']:+,.2f}. Nine times in ten it lies between {m['gain_low']:+,.2f} and {m['gain_high']:+,.2f}."))
        findings.append(Finding(status="estimate", text=f"For the last four weeks, the curves would have been {s['test']['curves']:.0%} off, and a plain average {s['test']['average']:.0%}."))
        if data.from_revenue:
            findings.append(Finding(status="assumption", text=f"For {len(data.from_revenue)} campaigns all revenue counts as earned, because no value of a conversion was given. The cost of the goods would make them look worse."))
        findings.append(Finding(status="uncertain", text="Ad platforms also count customers who would have come anyway. Try the plan for four weeks and compare."))
        if not sure:
            return "The data does not show that another division of the budget would earn more.", findings
        return f"Dividing {m['spend']:,.0f} a week anew is expected to earn {m['gain']:,.0f} more a week, between {m['gain_low']:,.0f} and {m['gain_high']:,.0f}.", findings
