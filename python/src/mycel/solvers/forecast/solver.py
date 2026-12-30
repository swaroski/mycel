from __future__ import annotations

import calendar
import datetime as dt
from typing import Any, Literal

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from . import model
from .check import check

MAX_CELLS, NEW = 300_000, 4
YEAR = {"day": 7, "week": 52, "month": 12}
# How many days may be missing at the end of a period that still counts as whole.
SPARE = {"day": 0, "week": 2, "month": 3}


class Params(Strict):
    period: Literal["day", "week", "month"] = Field("month", description="What to add sales up by, and to forecast")
    horizon: int = Field(6, ge=1, le=60, description="How many periods ahead to forecast")
    sure: float = Field(0.8, ge=0.5, le=0.95, description="The share of cases in which sales should end up inside the range")
    until: dt.date | None = Field(None, description="Leave out sales after this date")


def number_of(day: dt.date, period: str) -> int:
    return {"day": day.toordinal(), "week": (day.toordinal() - 1) // 7, "month": day.year * 12 + day.month - 1}[period]


def start_of(number: int, period: str) -> dt.date:
    return dt.date(number // 12, number % 12 + 1, 1) if period == "month" else dt.date.fromordinal(number * 7 + 1 if period == "week" else number)


def whole_periods(days: list[dt.date], period: str) -> tuple[int, int]:
    """The first and last period that are complete. With one date in each period, the sales were added up before."""
    first, last = number_of(days[0], period), number_of(days[-1], period)
    if len(days) > last - first + 1:
        end = calendar.monthrange(days[-1].year, days[-1].month)[1] if period == "month" else 0
        left = {"day": 0, "week": 6 - days[-1].weekday(), "month": end - days[-1].day}[period]
        late = {"day": 0, "week": days[0].weekday(), "month": days[0].day - 1}[period]
        first, last = first + (late > SPARE[period]), last - (left > SPARE[period])
    return first, last


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, p = params, params.period
        rows = tables.read(problem.datasets["sales"], {"date": tables.date, "item": tables.text, "quantity": tables.number})
        rows = [r for r in rows if params.until is None or r["date"] <= params.until]
        if not rows:
            raise NeedsInput(f"There are no sales up to {params.until}.")
        begin, end = whole_periods(sorted({r["date"] for r in rows}), p)
        self.begin, self.cut_short = begin, end < max(number_of(r["date"], p) for r in rows)
        items = {name: i for i, name in enumerate(sorted({r["item"] for r in rows}))}
        if len(items) * (end - begin + 1) > MAX_CELLS:
            raise TooLarge(f"{len(items):,} items over {end - begin + 1:,} {p}s are {len(items) * (end - begin + 1):,} figures, and this solver takes {MAX_CELLS:,}. Split the items over several files, or forecast by a longer period.")
        sold = np.zeros((len(items), max(1, end - begin + 1)))
        for r in rows:
            if begin <= (n := number_of(r["date"], p)) <= end:
                sold[items[r["item"]], n - begin] += r["quantity"]
        self.returned = int((sold < 0).sum())
        sold = np.maximum(sold, 0)
        now = sold.shape[1]
        first = np.where(sold.any(1), (sold > 0).argmax(1), now)
        keep = now - first >= NEW
        self.items = [name for name, k in zip(items, keep) if k]
        self.new = [name for name, k in zip(items, keep) if not k]
        self.sold, self.first = sold[keep], first[keep]
        self.year, h = YEAR[p], params.horizon
        least = next(t for t in range(1, 9999) if len(model.Planner(np.zeros((1, t)), np.zeros(1), 1, h, 0.8).rounds()))
        if now < least or not self.items or now - self.first.min() < least:
            longest = int(now - self.first.min()) if self.items else 0
            raise NeedsInput(f"To forecast {h} {p}s and test it on past sales, at least one item needs {least} whole {p}s of history. The longest here has {longest}. Lower `horizon`, or forecast by a shorter `period`.")
        self.planner = model.Planner(self.sold, self.first, self.year, h, params.sure)


class DemandForecaster(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, always: int | None = None) -> Candidate:
        plan, h, p, now = data.planner, data.params.horizon, data.params.period, data.sold.shape[1]
        tests, miss, total = [], np.zeros(len(data.items)), np.zeros(len(data.items))
        for cut in plan.rounds():
            c, there = plan.choose(cut, always), cut - data.first >= NEW
            real, simple = data.sold[there, cut : cut + h], plan.at(cut)[0][there]
            off = np.abs(c.forecast[there] - real)
            miss[there] += off.sum(1)
            total[there] += real.sum(1)
            tests.append({
                "decided_before": start_of(data.begin + cut, p).isoformat(), "forecasts": int(real.size), "sold": float(real.sum()), "missed_by": float(off.sum()),
                "simple_missed_by": float(np.abs(simple - real).sum()), "inside_range": int(((real >= c.low[there] - 1e-9) & (real <= c.high[there] + 1e-9)).sum()),
            })
        c = plan.choose(now, always)
        starts = [start_of(data.begin + now + s, p).isoformat() for s in range(h)]
        forecasts = [
            {"item": item, "period": day, "forecast": round(float(c.forecast[i, s]), 4), "low": round(float(c.low[i, s]), 4), "high": round(float(c.high[i, s]), 4)}
            for i, item in enumerate(data.items) for s, day in enumerate(starts)
        ]
        items = [
            {"item": item, "method": model.METHODS[c.pick[i]], "history": int(now - data.first[i]), "sold_before": float(data.sold[i, now - h :].sum()), "forecast": round(float(c.forecast[i].sum()), 4), "tested_error": round(float(miss[i] / total[i]), 4) if total[i] else None}
            for i, item in enumerate(data.items)
        ]
        methods = [{"method": m, "error_against_average": round(float(c.record[k]), 4), "items": int((c.pick == k).sum())} for k, m in enumerate(model.METHODS)]
        add = lambda key: sum(t[key] for t in tests)  # noqa: E731
        sold = add("sold")
        share = lambda off: round(off / sold, 4) if sold else None  # noqa: E731
        metrics = {"tested_error": share(add("missed_by")), "simple_error": share(add("simple_missed_by")), "inside_range": round(add("inside_range") / add("forecasts"), 4), "forecast_total": round(float(c.forecast.sum()), 2), "items": len(data.items)}
        solution: dict[str, Any] = {"strategy": name, "forecasts": forecasts, "items": items, "methods": methods, "tests": tests, "too_new": data.new, "totals": metrics}
        return Candidate(name=name, solution=solution, metrics=metrics, score=add("missed_by") / sold if sold else 0.0)

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "same period a year before", always=0)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "best method for each item")]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s, p, h, findings = best.metrics, best.solution, data.params.period, data.params.horizon, []
        count = sum(t["forecasts"] for t in s["tests"])
        if m["tested_error"] is not None:
            better = m["tested_error"] < m["simple_error"]
            findings.append(Finding(status="verified" if better else "uncertain", text=f"Tested {len(s['tests'])} times on {h} {p}s it had not seen, the forecasts were off by {m['tested_error']:.1%} of what was sold. Repeating the year before was off by {m['simple_error']:.1%}." + ("" if better else " Here the simple way does as well or better, so prefer it.")))
        short = m["inside_range"] < data.params.sure - 0.05
        findings.append(Finding(status="uncertain" if short else "verified", text=f"In those tests {m['inside_range']:.1%} of {count:,} sales figures fell inside their range. {data.params.sure:.0%} should." + (" Take the ranges as too narrow." if short else "")))
        used = sorted((r for r in s["methods"] if r["items"]), key=lambda r: -r["items"])
        findings.append(Finding(status="verified", text="Methods that did best on past sales, with the number of items: " + ", ".join(f"{r['method']} ({r['items']})" for r in used[:4]) + (" and others" if len(used) > 4 else "") + ". Each takes the item's season into account where there is one."))
        hard = sorted((r for r in s["items"] if r["tested_error"] is not None), key=lambda r: -r["tested_error"])[:3]
        if len(s["items"]) > 3 and hard:
            findings.append(Finding(status="verified", text="Hardest to forecast: " + ", ".join(f"{r['item']} (off by {r['tested_error']:.0%})" for r in hard) + "."))
        quiet = [r["item"] for r in s["items"] if not r["sold_before"]]
        for names, why in ((data.new, f"sold for fewer than {NEW} {p}s, so they have no forecast"), (quiet, f"sold nothing in the last {h} {p}s. Check whether they are still for sale")):
            if names:
                findings.append(Finding(status="uncertain", text=f"{', '.join(names[:5])}{f' and {len(names) - 5} more' if len(names) > 5 else ''}: {why}."))
        if data.cut_short:
            findings.append(Finding(status="assumption", text=f"The last {p} in the file is not over, so it was left out."))
        if data.returned:
            findings.append(Finding(status="assumption", text=f"In {data.returned} cases more came back than was sold in a {p}. They count as nothing sold."))
        findings.append(Finding(status="assumption", text=f"A {p} without a row means that nothing was sold. If an item was out of stock, its demand was higher than its sales."))
        return f"Expect to sell {m['forecast_total']:,.0f} units of {len(s['items'])} items over the next {h} {p}s, against {baseline.metrics['forecast_total']:,.0f} in the same {p}s {'the week' if p == 'day' else 'the year'} before. Past forecasts made this way were off by {m['tested_error'] or 0:.1%} per item and {p}.", findings
