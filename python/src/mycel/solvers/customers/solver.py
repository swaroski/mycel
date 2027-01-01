from __future__ import annotations

import bisect
import datetime as dt
from decimal import Decimal
from statistics import mean, median, stdev
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MAX_ROWS, WINDOW, WINDOWS, YEAR = 1_000_000, 90, 5, 365


class Params(Strict):
    sure: float = Field(0.97, ge=0.8, le=0.999, description="Which share of all pauses a silence has to be longer than")
    least_silence: int = Field(21, ge=1, le=365, description="A shorter silence than this is never reported, in days")
    test_days: int = Field(90, ge=14, le=365, description="How long before the last day the method is tried")


History = dict[str, dict[dt.date, Decimal]]


def rhythm(history: History, sure: float) -> tuple[dict[str, float], list[float], float]:
    """The usual pause of each customer with four orders, all pauses as a multiple
    of that, and the multiple that the share `sure` of them stays below."""
    usual, ratios = {}, []
    for customer, days in history.items():
        if len(days) < 4:
            continue
        at = sorted(days)
        gaps = [(b - a).days for a, b in zip(at, at[1:], strict=False)]
        usual[customer] = float(median(gaps))
        ratios += [g / usual[customer] for g in gaps]
    ratios.sort()
    return usual, ratios, ratios[min(len(ratios) - 1, int(sure * len(ratios)))] if ratios else 0.0


def quiet(history: History, last: dt.date, params: Params) -> tuple[list[str], dict[str, float], list[float]]:
    usual, ratios, far = rhythm(history, params.sure)
    out = [c for c, u in usual.items() if (silence := (last - max(history[c])).days) >= params.least_silence and silence / u > far]
    return out, usual, ratios


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params = params
        rows = tables.read(problem.datasets["orders"], {"date": tables.date, "customer": tables.text, "amount": tables.decimal})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} orders, and this solver takes {MAX_ROWS:,}.")
        self.history: History = {}
        for r in rows:
            days = self.history.setdefault(r["customer"], {})
            if r["amount"] > 0:
                days[r["date"]] = days.get(r["date"], Decimal(0)) + r["amount"]
        self.first, self.last = min(r["date"] for r in rows), max(r["date"] for r in rows)
        if (self.last - self.first).days < 2 * params.test_days:
            raise NeedsInput(f"The orders cover {(self.last - self.first).days} days. It takes at least {2 * params.test_days} to learn how often customers buy, and to test that.")
        if not any(len(d) >= 4 for d in self.history.values()):
            raise NeedsInput("No customer has orders on four days, so there is no rhythm to compare with. Is every order in the file?")


def yearly(days: dict[dt.date, Decimal]) -> float:
    """What a customer bought in a year, while they did. The last order is left out, as nothing says how long it lasts."""
    first, last = min(days), max(days)
    return float(sum(a for d, a in days.items() if d != last)) / max((last - first).days, 1) * YEAR


class CustomerWatch(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, rule: Any) -> Candidate:
        listed, usual, ratios = rule(data.history, data.last)
        silent = []
        for c in listed:
            days = data.history[c]
            silence = (data.last - max(days)).days
            silent.append({"customer": c, "last_order": str(max(days)), "silent_days": silence, "usual_gap": round(usual[c], 1), "longer_than": round(bisect.bisect_left(ratios, silence / usual[c]) / len(ratios), 4), "orders": len(days), "yearly": round(yearly(days), 2)})
        silent.sort(key=lambda r: (-r["yearly"], r["customer"]))
        for n, r in enumerate(silent):
            r["rank"] = n + 1
        less = []
        for c, days in data.history.items():
            if c in listed or not days:
                continue
            sums = [0.0] * WINDOWS
            for d, a in days.items():
                if (n := (data.last - d).days // WINDOW) < WINDOWS:
                    sums[n] += float(a)
            now, before = sums[0], sums[1:]
            usually = mean(before)
            # Below every quarter before it, by far more than those differ among themselves.
            if min(before) > 0 and (data.last - min(days)).days >= WINDOWS * WINDOW - 1 and now < min(before) and now < 0.6 * usually and usually - now > 2.5 * stdev(before):
                less.append({"customer": c, "before": round(usually, 2), "now": round(now, 2), "change": round(now / usually - 1, 4), "yearly": round((usually - now) * YEAR / WINDOW, 2)})
        less.sort(key=lambda r: (-r["yearly"], r["customer"]))
        # What the same rule would have said some time ago, and what those customers did since.
        then = data.last - dt.timedelta(data.params.test_days)
        past = {c: kept for c, days in data.history.items() if (kept := {d: a for d, a in days.items() if d <= then})}
        called, known, _ = rule(past, then)
        gone = {c for c in known if max(data.history[c]) <= then}
        test = [{"group": group, "customers": len(who), "bought_nothing_since": len(who & gone), "share": round(len(who & gone) / len(who), 4) if who else None} for group, who in (("called quiet", set(called)), ("the others", set(known) - set(called)))]
        metrics = {"quiet": len(silent), "quiet_yearly": round(sum(r["yearly"] for r in silent), 2), "less": len(less), "less_yearly": round(sum(r["yearly"] for r in less), 2), "customers": len(data.history), "too_few_orders": len(data.history) - len(usual)}
        return Candidate(name=name, solution={"last_day": str(data.last), "tested_on": str(then), "quiet": silent, "less": less, "test": test}, metrics=metrics)

    def baseline(self, data: Data) -> Candidate:
        def rule(history: History, last: dt.date) -> Any:
            usual, ratios, _ = rhythm(history, data.params.sure)
            return [c for c in usual if (last - max(history[c])).days > 90], usual, ratios

        return self._candidate(data, "nothing for 90 days", rule)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "silence against each customer's own rhythm", lambda history, last: quiet(history, last, data.params))]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, out = best.solution, best.metrics, []
        for r in s["quiet"][:5]:
            out.append(Finding(status="uncertain", text=f"{r['customer']} has not ordered for {r['silent_days']} days and usually does every {r['usual_gap']:g}. They bought for {r['yearly']:,.0f} a year."))
        for r in s["less"][:3]:
            out.append(Finding(status="verified", text=f"{r['customer']} bought for {r['now']:,.0f} in the last 90 days, and for {r['before']:,.0f} in an average quarter before."))
        called, others = s["test"]
        if called["customers"]:
            out.append(Finding(status="verified", text=f"On {s['tested_on']} the same method would have called {called['customers']} {'customer' if called['customers'] == 1 else 'customers'} quiet. {called['share']:.0%} of them have bought nothing since. Of the other {others['customers']} it is {others['share'] or 0:.0%}."))
        if m["too_few_orders"]:
            out.append(Finding(status="uncertain", text=f"{m['too_few_orders']} {'customer has' if m['too_few_orders'] == 1 else 'customers have'} fewer than four orders, and so no rhythm to compare with."))
        return f"{m['quiet']} of {m['customers']} customers {'has' if m['quiet'] == 1 else 'have'} been quiet for longer than their rhythm explains. They bought for {m['quiet_yearly']:,.0f} a year. {m['less']} more {'buys' if m['less'] == 1 else 'buy'} much less than before.", out
