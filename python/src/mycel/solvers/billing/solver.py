from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import anomalies, tables

from .check import check

MAX_ROWS, MAX_DAYS, SHOWN, CHARTED = 1_000_000, 1100, 50, 5
PARTS = ("region", "account", "resource", "usage_type")
# The names of FOCUS, the FinOps Foundation's common format for bills.
FOCUS = {
    "chargeperiodstart": "date", "servicename": "service", "billedcost": "cost", "subaccountid": "account", "regionid": "region",
    "resourceid": "resource", "chargedescription": "usage_type", "consumedquantity": "usage", "consumedunit": "unit", "billingcurrency": "currency",
}
REQUIRED = {"date": tables.date, "service": tables.text, "cost": tables.decimal}
OPTIONAL = {**{p: tables.text for p in PARTS}, "usage": tables.decimal, "unit": tables.text, "currency": tables.text}


class Params(Strict):
    rise_percent: float = Field(20, ge=1, le=1000, description="How far over its usual cost a day has to be")
    least_per_day: float | None = Field(None, gt=0, description="Smaller rises than this, in money a day, are left out. Without it, 1% of the average day")


def read(path: str) -> list[dict[str, Any]]:
    with Path(path).open(newline="", encoding="utf-8-sig", errors="replace") as file:
        heads = [h.strip().lower() for h in next(csv.reader(file), [])]
    if "billedcost" not in heads:
        return [r.values for r in tables.read(path, REQUIRED, OPTIONAL)]
    parse = {**REQUIRED, **OPTIONAL}
    needed = {k: parse[v] for k, v in FOCUS.items() if v in REQUIRED}
    # An export from a database writes NULL in an empty cell.
    empty = lambda read: lambda raw: None if raw == "NULL" else read(raw)  # noqa: E731
    rest = {k: empty(parse[v]) for k, v in FOCUS.items() if v not in REQUIRED}
    return [{FOCUS[k]: v for k, v in r.values.items()} for r in tables.read(path, needed, rest)]


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.rows = read(problem.datasets["bill"])
        if len(self.rows) > MAX_ROWS:
            raise TooLarge(f"The bill has {len(self.rows):,} rows, and this solver takes {MAX_ROWS:,}. Export it by day.")
        self.currencies = sorted({r["currency"] for r in self.rows if r["currency"]})
        if len(self.currencies) > 1:
            raise NeedsInput(f"The bill is in {', '.join(self.currencies)}. Send one currency at a time.")
        self.start, last = min(r["date"] for r in self.rows), max(r["date"] for r in self.rows)
        self.days = (last - self.start).days + 1
        if self.days <= anomalies.USUAL:
            raise NeedsInput(f"The bill covers {self.days} days. It takes more than {anomalies.USUAL} to know what is usual, and a month or more is better.")
        if self.days > MAX_DAYS:
            raise TooLarge(f"The bill covers {self.days:,} days, and this solver takes {MAX_DAYS:,}.")
        self.cost: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0)] * self.days)
        self.charges: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0)] * self.days)
        self.of: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.credits = [Decimal(0)] * self.days
        for r in self.rows:
            r["day"] = (r["date"] - self.start).days
            self.cost[r["service"]][r["day"]] += r["cost"]
            # A credit or a refund would make a day look cheap, and the days like it look dear.
            if r["cost"] > 0:
                self.charges[r["service"]][r["day"]] += r["cost"]
                self.of[r["service"]].append(r)
            else:
                self.credits[r["day"]] -= r["cost"]
        self.total = sum((r["cost"] for r in self.rows), Decimal(0))
        self.least = params.least_per_day or max(float(self.total) / self.days / 100, 0.01)
        self.share = params.rise_percent / 100

    def date(self, day: int) -> str:
        return (self.start + dt.timedelta(day)).isoformat()


def mean(cost: list[Decimal], days: range | list[int]) -> Decimal:
    return sum((cost[d] for d in days), Decimal(0)) / len(days)


class CloudCosts(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _parts(self, data: Data, service: str, rise: anomalies.Rise) -> list[dict[str, Any]]:
        """For each way to divide the service, the part whose cost grew most."""
        out, days = [], rise.last - rise.first + 1
        before, after = set(rise.compared), range(rise.first, rise.last + 1)
        for kind in PARTS:
            grew: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
            for r in data.of[service]:
                if r[kind] and (r["day"] in before or r["day"] in after):
                    grew[r[kind]][r["day"] in after] += r["cost"]
            if len(grew) < 2:
                continue
            by = {name: (b / len(before), a / days) for name, (b, a) in grew.items()}
            total = sum(a - b for b, a in by.values())
            name = min(by, key=lambda n: (by[n][0] - by[n][1], n))
            if total > 0:
                b, a = by[name]
                out.append({"kind": kind, "name": name, "before_per_day": round(float(b), 4), "after_per_day": round(float(a), 4), "share": round(float((a - b) / total), 4)})
        return out

    def _usage(self, data: Data, service: str, rise: anomalies.Rise) -> dict[str, Any] | None:
        """Whether more was used or the same cost more, where every row has a quantity in one unit."""
        before, after = set(rise.compared), range(rise.first, rise.last + 1)
        rows = [r for r in data.of[service] if r["day"] in before or r["day"] in after]
        if any(r["usage"] is None for r in rows) or len({r["unit"] for r in rows}) != 1:
            return None
        sums = [[sum((r[what] for r in rows if (r["day"] in after) == late), Decimal(0)) for what in ("usage", "cost")] for late in (False, True)]
        if any(u <= 0 or c <= 0 for u, c in sums):
            return None
        return {
            "unit": rows[0]["unit"] or "units", "before_per_day": round(float(sums[0][0] / len(before)), 4), "after_per_day": round(float(sums[1][0] / len(after)), 4),
            "price_before": round(float(sums[0][1] / sums[0][0]), 6), "price_after": round(float(sums[1][1] / sums[1][0]), 6),
        }

    def _candidate(self, data: Data, name: str, found: list[tuple[str, anomalies.Rise]]) -> Candidate:
        rows = []
        for service, r in found:
            cost, days = data.charges[service], range(r.first, r.last + 1)
            wanted = sum((anomalies.expected(cost, r.compared, d) for d in days), Decimal(0))
            extra = sum((cost[d] for d in days), Decimal(0)) - wanted
            rows.append({
                "service": service, "from": data.date(r.first), "to": data.date(r.last), "days": len(days), "over": r.over,
                "before_per_day": round(float(wanted / len(days)), 4), "after_per_day": round(float(mean(cost, days)), 4), "extra": round(float(extra), 4),
                "parts": self._parts(data, service, r), "usage": self._usage(data, service, r), "compared_with": [data.date(d) for d in r.compared],
            })
        rows.sort(key=lambda r: (-r["extra"], r["service"], r["from"]))
        weeks = range(min(28, data.days // 2))
        services = [{
            "service": s, "total": round(float(sum(c)), 4), "first_weeks_per_day": round(float(mean(c, weeks)), 4),
            "last_weeks_per_day": round(float(mean(c, [data.days - 1 - d for d in weeks])), 4),
        } for s, c in data.cost.items()]
        services.sort(key=lambda s: (-s["total"], s["service"]))
        charted = list(dict.fromkeys(r["service"] for r in rows))[:CHARTED]
        solution = {
            "rises": rows[:SHOWN], "services": services[:SHOWN], "currency": data.currencies[0] if data.currencies else "", "least_per_day": data.least,
            "totals": {"cost": round(float(data.total), 4), "days": data.days, "first_day": data.date(0), "last_day": data.date(data.days - 1), "services": len(services), "weeks_compared_days": len(weeks), "rises": len(rows)},
            "chart": [{"service": s, "points": [{"day": data.date(d), "cost": round(float(c), 4)} for d, c in enumerate(data.charges[s])]} for s in charted],
        }
        extra = sum(r["extra"] for r in rows)
        solution["credits"] = [round(float(mean(data.credits, days)), 4) for days in (weeks, [data.days - 1 - d for d in weeks])]
        return Candidate(name=name, solution=solution, metrics={"rises": len(rows), "extra": round(extra, 2), "total": round(float(data.total), 2), "days": data.days, "services": len(services)})

    def weekly(self, data: Data) -> list[tuple[str, anomalies.Rise]]:
        n, found = data.days, []
        for s, cost in data.charges.items():
            before, after = list(range(n - 14, n - 7)), range(n - 7, n)
            if float(mean(cost, after) - mean(cost, before)) > max(data.least, data.share * float(mean(cost, before))):
                found.append((s, anomalies.Rise(n - 7, n - 1, before, False)))
        return found

    def baseline(self, data: Data) -> Candidate:
        """The usual look: which services cost more in the last seven days than in the seven before."""
        return self._candidate(data, "the last week against the one before", self.weekly(data))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        found = [(s, r) for s, cost in data.charges.items() for r in anomalies.rises([float(c) for c in cost], data.start, data.least, data.share)]
        return [self._candidate(data, "every day against the weeks before it", found)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, findings = best.solution, []
        unit = f" {s['currency']}" if s["currency"] else ""
        for r in s["rises"][:5]:
            until = f"since {r['from']}" if not r["over"] else f"on {r['from']}" if r["days"] == 1 else f"from {r['from']} to {r['to']}"
            during = f" in {r['days']} days" if r["days"] > 1 else ""
            findings.append(Finding(status="verified", text=f"{r['service']} cost {r['after_per_day']:,.2f}{unit} a day {until}, and {r['before_per_day']:,.2f} before. That is {r['extra']:,.2f} more{during}."))
            # The most exact place that explains most of it.
            if part := next((p for kind in ("resource", "usage_type", "region", "account") for p in r["parts"] if p["kind"] == kind and p["share"] >= 0.7), None):
                findings.append(Finding(status="verified", text=f"{min(part['share'], 1):.0%} of it is in {part['kind'].replace('_', ' ')} {part['name']}."))
            if u := r["usage"]:
                used, price = u["after_per_day"] / u["before_per_day"] - 1 if u["before_per_day"] else 0, u["price_after"] / u["price_before"] - 1
                findings.append(Finding(status="verified", text=f"Use went from {u['before_per_day']:,.4g} to {u['after_per_day']:,.4g} {u['unit']} a day ({used:+.0%}), and the price of one {f'changed by {price:+.0%}' if abs(price) >= 0.005 else 'stayed the same'}."))
        lasting = [r for r in s["rises"] if not r["over"] and r["to"] >= data.date(data.days - 2)]
        if lasting:
            more = sum(r["after_per_day"] - r["before_per_day"] for r in lasting) * 30
            findings.append(Finding(status="estimate", text=f"If nothing changes, the rises that still last add about {more:,.0f}{unit} in 30 days."))
        named = {r["service"] for r in s["rises"]}
        slow = [x for x in s["services"] if x["service"] not in named and x["last_weeks_per_day"] - x["first_weeks_per_day"] > max(data.least, 0.2 * x["first_weeks_per_day"])]
        for x in slow[:3]:
            findings.append(Finding(status="verified", text=f"{x['service']} grew without a sudden rise, from {x['first_weeks_per_day']:,.2f} to {x['last_weeks_per_day']:,.2f}{unit} a day."))
        was, now = s["credits"]
        if abs(was - now) > data.least:
            findings.append(Finding(status="verified", text=f"Credits and refunds went from {was:,.2f} to {now:,.2f}{unit} a day, which changes the bill as well."))
        findings.append(Finding(status="uncertain", text="The bill shows where the money went. Whether it was wasted depends on what the service had to do."))
        total = s["totals"]
        if not s["rises"]:
            return f"No service had a sudden rise in {total['days']} days. The bill comes to {total['cost']:,.2f}{unit}.", findings
        first = s["rises"][0]
        return f"{len(named)} of {total['services']} services had a sudden rise. The largest is {first['service']}, with {first['extra']:,.2f}{unit} more than usual since {first['from']}.", findings
