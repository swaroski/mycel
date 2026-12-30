from __future__ import annotations

import math
from itertools import combinations
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from .check import check

MAX_ITEMS, MAX_MEASURES, LEAST = 2000, 12, 8
TESTED = 13


class Params(Strict):
    weeks: int = Field(52, ge=LEAST, le=520, description="How many of the latest weeks of each item to go by")


def percent(raw: str) -> float:
    value = tables.positive(raw.rstrip("% "))
    if value > 100:
        raise ValueError(f"{raw!r} is not a percentage up to 100")
    return value / 100


def rank(weeks: int, short: float) -> int:
    """Which of the weeks, from the quietest up, the level has to cover so that the next week falls
    short with at most this chance. It holds for weeks that are alike in any way (conformal prediction)."""
    return math.ceil((weeks + 1) * (1 - short) - 1e-9)


def handling(rows: list[Any], told: float | None) -> float:
    """What is lost for each unit used whatever is ordered, such as peelings. Where the file does not
    say, it cannot be more than what was thrown away in the week with the least waste."""
    return told if told is not None else min((r["thrown"] / r["used"] for r in rows if r["used"] > 0), default=0.0)


def play(needs: list[float], level: float, keeps: int, pack: float, stock: list[float] | None = None) -> tuple[list[float], float, int, list[float]]:
    """Plays weeks with orders up to a level: what is bought, what expires, how many weeks fall short, and the stock by age."""
    ages, bought, expired, short = stock or [0.0] * keeps, [], 0.0, 0
    for need in needs:
        order = max(0.0, math.ceil((level - sum(ages)) / pack - 1e-9) * pack)
        ages[0] += order
        bought.append(order)
        for a in reversed(range(keeps)):
            taken = min(ages[a], need)
            ages[a], need = ages[a] - taken, need - taken
        short += need > 1e-9
        expired += ages[-1]
        ages = [0.0, *ages[:-1]]
    return bought, expired, short, ages


class Data:
    def __init__(self, problem: Problem, params: Params):
        amount = tables.positive
        weeks = tables.read(problem.datasets["weeks"], {"item": tables.text, "week": tables.text, "bought": amount, "used": amount, "thrown": amount})
        items = tables.read(problem.datasets["items"], {"item": tables.text, "cost": amount}, {"keeps_weeks": tables.whole, "pack": amount, "loss_percent": percent})
        self.items = {r["item"]: r for r in items}
        self.weeks: dict[str, list[tables.Row]] = {}
        for r in weeks:
            self.weeks.setdefault(r["item"], []).append(r)
        ask = [f"{n} is in weeks and not in items. Add what it costs." for n in self.weeks if n not in self.items]
        ask += [f"Line {r.line} of items: `keeps_weeks` must be from 1 to 520 and `pack` above 0." for r in items if not 1 <= (1 if r["keeps_weeks"] is None else r["keeps_weeks"]) <= 520 or r["pack"] == 0]
        if len(self.items) != len(items):
            ask.append("items names an item twice.")
        for n, rows in self.weeks.items():
            if len({r["week"] for r in rows}) != len(rows):
                ask.append(f"{n} has a week twice.")
            elif len(rows) < LEAST:
                ask.append(f"{n} has {len(rows)} weeks, and {LEAST} are the least to go by. Add weeks or leave the item out.")
        limits = constraints.at_most(problem)
        self.short, self.budget = limits.get("short_weeks", 0.1), limits.get("budget", math.inf)
        if self.short >= 1:
            ask.append("Give `short_weeks` as a share below 1, such as `short_weeks <= 5%`.")
        self.measures: dict[str, dict[str | None, float]] = {}
        self.price: dict[str, float] = {}
        for r in tables.read(problem.datasets["measures"], {"measure": tables.text, "cuts_percent": percent}, {"item": tables.text, "cost_per_week": amount}) if "measures" in problem.datasets else []:
            if r["item"] and r["item"] not in self.items:
                ask.append(f"Line {r.line} of measures names {r['item']}, which is not in items.")
            if r["item"] in self.measures.setdefault(r["measure"], {}):
                ask.append(f"Line {r.line} of measures repeats {r['measure']} for the same item.")
            self.measures[r["measure"]][r["item"]] = r["cuts_percent"]
            self.price[r["measure"]] = self.price.get(r["measure"], 0.0) + (r["cost_per_week"] or 0.0)
        if ask:
            raise NeedsInput(ask[:5])
        if len(self.weeks) > MAX_ITEMS or len(self.measures) > MAX_MEASURES:
            raise TooLarge(f"There are {len(self.weeks):,} items and {len(self.measures)} measures, and this solver takes {MAX_ITEMS:,} and {MAX_MEASURES}.")
        self.weeks = {n: rows[-params.weeks :] for n, rows in self.weeks.items()}
        fewest = min(self.weeks, key=lambda n: len(self.weeks[n]))
        n = len(self.weeks[fewest])
        if rank(n, self.short) > n:
            wanted = f"or collect {math.ceil(1 / self.short - 1e-9) - 1} weeks" if self.short else "since no order can promise never to run short"
            raise Infeasible([f"{fewest} has {n} weeks to go by. The smallest `short_weeks` that they can promise is {math.ceil(1000 / (n + 1)) / 10:g}%, and the limit is {self.short:.4g}. Allow that much, {wanted}."], [Check(name="infeasible", kind="constraint", passed=True, detail="counted from the weeks in the file")])


class WasteReduction(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    @staticmethod
    def _level(d: Data, item: str, rows: list[tables.Row], busiest: bool = False) -> tuple[float, float]:
        lost = handling(rows, d.items[item]["loss_percent"])
        needs = sorted(r["used"] * (1 + lost) for r in rows)
        return needs[-1 if busiest else min(len(needs), rank(len(needs), d.short)) - 1], lost

    @staticmethod
    def _saving(d: Data, waste: dict[str, float], chosen: tuple[str, ...]) -> float:
        """The money that measures save a week. Two for the same item act on what the other leaves."""
        saved = 0.0
        for n, money in waste.items():
            left = 1.0
            for m in chosen:
                left *= 1 - d.measures[m].get(n, d.measures[m].get(None, 0.0))
            saved += money * (1 - left)
        return saved

    def _candidate(self, d: Data, name: str, busiest: bool) -> Candidate:
        orders, tests, waste = [], [], {}
        for n, rows in d.weeks.items():
            item, count = d.items[n], len(rows)
            keeps, pack = item["keeps_weeks"] or 1, item["pack"] or 1e-6
            level, lost = self._level(d, n, rows, busiest)
            bought, expired, short, _ = play([r["used"] * (1 + lost) for r in rows], level, keeps, pack)
            used = sum(r["used"] for r in rows)
            then = (expired + used * lost) / count
            waste[n] = then * item["cost"]
            orders.append({
                "item": n, "order_up_to": round(level, 4), "usual_order": round(sum(bought) / count, 4), "bought_now": round(sum(r["bought"] for r in rows) / count, 4), "used": round(used / count, 4),
                "thrown_now": round(sum(r["thrown"] for r in rows) / count, 4), "thrown_then": round(then, 4), "waste_cost_now": round(sum(r["thrown"] for r in rows) / count * item["cost"], 4), "waste_cost_then": round(waste[n], 4),
                "short_weeks": short, "weeks": count, "handling_loss": round(lost, 6),
            })
            # Played week by week with levels that knew only the weeks before.
            last, stock, missed, gone = min(TESTED, count - max(LEAST, math.ceil(1 / d.short - 1e-9) - 1 if d.short else count)), [0.0] * keeps, 0, 0.0
            if last <= 0:
                continue
            for i in range(count - last, count):
                known, lost = self._level(d, n, rows[:i], busiest)
                _, old, miss, stock = play([rows[i]["used"] * (1 + lost)], known, keeps, pack, stock)
                missed, gone = missed + miss, gone + old + rows[i]["used"] * lost
            tests.append({"item": n, "weeks": last, "short_weeks": missed, "thrown": round(gone / last, 4), "thrown_really": round(sum(r["thrown"] for r in rows[-last:]) / last, 4)})
        fits = [c for k in range(len(d.measures) + 1) for c in combinations(d.measures, k) if sum(d.price[m] for m in c) <= d.budget + 1e-9]
        if busiest:
            chosen: tuple[str, ...] = ()
            for m in sorted(d.measures, key=lambda m: d.price[m] - self._saving(d, waste, (m,))):
                if self._saving(d, waste, (m,)) > d.price[m] and (*chosen, m) and sum(d.price[x] for x in (*chosen, m)) <= d.budget + 1e-9:
                    chosen = (*chosen, m)
        else:
            chosen = max(fits, key=lambda c: (round(self._saving(d, waste, c) - sum(d.price[m] for m in c), 9), -len(c)))
        measures = [{"measure": m, "chosen": m in chosen, "cost_per_week": round(d.price[m], 4), "saves_per_week": round(self._saving(d, waste, (m,)), 4)} for m in d.measures]
        now, then, saved, cost = sum(o["waste_cost_now"] for o in orders), sum(waste.values()), self._saving(d, waste, chosen), sum(d.price[m] for m in chosen)
        totals = {"waste_now": round(now, 4), "waste_with_orders": round(then, 4), "waste_then": round(then - saved, 4), "measures_cost": round(cost, 4), "saved_per_week": round(now - then + saved - cost, 4)}
        metrics: dict[str, Any] = {k: round(totals[k], 2) for k in ("waste_now", "waste_then", "saved_per_week", "measures_cost")}
        metrics["short_share"] = round(sum(o["short_weeks"] for o in orders) / sum(o["weeks"] for o in orders), 4)
        metrics["tested_short_share"] = round(sum(t["short_weeks"] for t in tests) / sum(t["weeks"] for t in tests), 4) if tests else None
        return Candidate(name=name, solution={"orders": orders, "measures": measures, "tests": tests, "totals": totals, "lowest": not busiest}, metrics=metrics, score=totals["waste_then"] + totals["measures_cost"])

    def baseline(self, d: Data) -> Candidate:
        return self._candidate(d, "enough for the busiest week", True)

    def propose(self, d: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(d, "just enough", False)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.weeks, solution)

    def describe(self, d: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s, t = best.metrics, best.solution, best.solution["totals"]
        gain = sorted(s["orders"], key=lambda o: o["waste_cost_then"] - o["waste_cost_now"])
        findings = [Finding(status="estimate", text="The new orders save most on " + ", ".join(f"{o['item']} (up to {o['order_up_to']:.4g} a week, {o['bought_now']:.4g} are bought now)" for o in gain[:4] if o["waste_cost_then"] < o["waste_cost_now"]) + ".")] if gain[0]["waste_cost_then"] < gain[0]["waste_cost_now"] else []
        findings.append(Finding(status="verified", text=f"In the weeks of the file the new orders would have fallen short in {m['short_share']:.1%} of cases. The limit is {100 * d.short:.3g}% for each item."))
        if m["tested_short_share"] is not None:
            over = m["tested_short_share"] > d.short
            findings.append(Finding(status="uncertain" if over else "verified", text=f"Played on the latest weeks without knowing them, items fell short in {m['tested_short_share']:.1%} of cases." + (" That is more than the limit, so the use may be changing." if over else "")))
        findings.append(Finding(status="verified", text=f"Ordering enough for the busiest week would waste {baseline.solution['totals']['waste_with_orders']:,.2f} a week, against {t['waste_with_orders']:,.2f} here."))
        chosen, rest = ([r for r in s["measures"] if r["chosen"] is c] for c in (True, False))
        for r in sorted(chosen, key=lambda r: -r["saves_per_week"]):
            findings.append(Finding(status="estimate", text=f"{r['measure']} prevents {r['saves_per_week']:,.2f} of waste a week by itself and costs {r['cost_per_week']:,.2f}."))
        if dear := [r["measure"] for r in rest if r["saves_per_week"] <= r["cost_per_week"]]:
            findings.append(Finding(status="estimate", text=f"Once the orders are right, {', '.join(dear)} would cost more than it saves." if len(dear) == 1 else f"Once the orders are right, {', '.join(dear)} would each cost more than they save."))
        worse = [o["item"] for o in s["orders"] if o["thrown_then"] > o["thrown_now"] * 1.02 + 1e-6]
        if worse:
            findings.append(Finding(status="uncertain", text=f"For {', '.join(worse[:5])}{' and others' if len(worse) > 5 else ''} more is thrown away than now. The present orders there may leave more weeks short than the limit allows."))
        lean = [o for o in s["orders"] if d.items[o["item"]]["loss_percent"] is None and o["handling_loss"] > 0.03]
        if lean:
            findings.append(Finding(status="uncertain", text=f"Even in the week with the least waste {', '.join(o['item'] + ' lost ' + format(o['handling_loss'], '.0%') for o in lean[:5])}. The orders allow for that. If it is not peelings and the like, give the real share as `loss_percent`, and the orders can be lower."))
        out = [n for n, rows in d.weeks.items() if sum(r["used"] >= r["bought"] and not r["thrown"] and r["used"] > 0 for r in rows) > 0.1 * len(rows)]
        if out:
            findings.append(Finding(status="uncertain", text=f"{', '.join(out[:5])}{' and others' if len(out) > 5 else ''} may have sold out in some weeks. More may have been wanted, so order a little more there and watch."))
        lost = [(n, 1 - sum(r["used"] + r["thrown"] for r in rows) / b) for n, rows in d.weeks.items() if (b := sum(r["bought"] for r in rows))]
        if odd := [n for n, share in lost if abs(share) > 0.05]:
            findings.append(Finding(status="uncertain", text=f"For {', '.join(odd[:5])}{' and others' if len(odd) > 5 else ''} what was used and thrown away does not add up to what was bought, by more than 5%. Check the records."))
        moved = [n for n, rows in d.weeks.items() if len(rows) >= 24 and (a := sum(r["used"] for r in rows[:-8]) / (len(rows) - 8)) and abs(sum(r["used"] for r in rows[-8:]) / 8 / a - 1) > 0.2]
        if moved:
            findings.append(Finding(status="uncertain", text=f"The use of {', '.join(moved[:5])}{' and others' if len(moved) > 5 else ''} changed by more than a fifth in the last 8 weeks. Set `weeks` lower to go by the latest ones."))
        findings.append(Finding(status="assumption", text="The weeks ahead are like those in the file" + (", and the measures cut waste by what the file says." if s["measures"] else ".")))
        extra = f" and take {', '.join(r['measure'] for r in chosen)}" if chosen else ""
        return f"Order by the new levels{extra}. Waste then falls from {t['waste_now']:,.2f} to about {t['waste_then']:,.2f} a week, and {t['saved_per_week']:,.2f} a week is left after costs." if t["saved_per_week"] > 0 else "The present orders waste no more than orders that keep the promise would.", findings
