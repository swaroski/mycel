"""Judges the advice from the files. It imports nothing from the solver and
prices every reading by itself, in decimals."""

from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from decimal import Decimal
from statistics import median
from typing import Any

from mycel.core import Check, Problem


def _csv(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _amount(raw: str | None) -> Decimal:
    return Decimal((raw or "0").replace(",", "").strip("$£€% ") or "0")


def _works(row: dict[str, str], at: dt.datetime) -> bool:
    kind = row.get("days", "").lower()
    if kind == "weekdays" and at.isoweekday() > 5 or kind == "weekends" and at.isoweekday() < 6:
        return False
    first, end = (tuple(map(int, (row.get(k) or d).split(":")[:2])) if ":" in (row.get(k) or d) else (int(row[k]), 0) for k, d in (("from", "0:00"), ("to", "24:00")))
    now = (at.hour, at.minute)
    return first <= now < end if first < end else now >= first or now < end


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    files = problem.datasets
    readings = sorted((dt.datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")).replace(tzinfo=None), _amount(r["kwh"])) for r in _csv(files["readings"]))
    tariffs: dict[str, list[dict[str, str]]] = {}
    for r in _csv(files["tariffs"]):
        tariffs.setdefault(r["tariff"], []).append(r)
    measures = {r["measure"]: r for r in _csv(files["measures"])} if "measures" in files else {}
    gaps = [b[0] - a[0] for a, b in zip(readings, readings[1:])]
    step = median(gaps)
    scale = Decimal(365) / (Decimal(len(readings)) * Decimal(step.total_seconds()) / 86400)
    kinds: dict[tuple[int, int, int], Decimal] = defaultdict(Decimal)
    for at, kwh in readings:
        kinds[at.isoweekday(), at.hour, at.minute] += kwh
    # A week that has every kind of moment in it, to ask each row whether it holds.
    moments = {k: dt.datetime(2024, 1, k[0], k[1], k[2]) for k in kinds}
    works = {name: {k for k, at in moments.items() if _works(r, at)} for name, r in measures.items()}
    price = {name: {k: next(_amount(r["price"]) for r in rows if _works(r, at)) for k, at in moments.items()} for name, rows in tariffs.items()}

    def year(tariff: str, chosen: list[str]) -> tuple[Decimal, Decimal]:
        money = use = Decimal(0)
        for k, kwh in kinds.items():
            for m in chosen:
                if k in works[m]:
                    kwh -= kwh * _amount(measures[m]["saves_percent"]) / 100
            use += kwh
            money += kwh * price[tariff][k]
        fee = max(_amount(r.get("standing_per_day")) for r in tariffs[tariff])
        return money * scale + fee * 365, use * scale

    near = lambda a, b: abs(a - Decimal(str(b))) <= Decimal("0.01") + abs(a) * Decimal("1e-6")  # noqa: E731
    t, chosen, tariff = solution["totals"], solution["measures"], solution["tariff"]
    strange = [m for m in chosen if m not in measures] + ([tariff] if tariff not in tariffs else [])
    checks = [_check("known", [f"{s} is not in the files" for s in strange], "the tariff and every measure are in the files", "constraint")]
    if strange:
        return checks
    now = next(iter(tariffs))
    (before, used), (after, left) = year(now, []), year(tariff, chosen)
    said = [("present cost", before, t["yearly_cost_now"]), ("cost", after, t["yearly_cost"]), ("saving", before - after, t["yearly_saving"]), ("use now", used, t["yearly_kwh_now"]), ("use", left, t["yearly_kwh"])]
    broken = [f"the yearly {name} is {true:.2f}, and the plan says {told}" for name, true, told in said if abs(true - Decimal(str(told))) > Decimal("0.06") + abs(true) * Decimal("1e-6")]
    checks.append(_check("bill", broken, f"{len(readings):,} readings come to {after:,.2f} a year, against {before:,.2f} now"))
    alone = {name: year(name, [])[0] for name in tariffs}
    broken = [f"{r['tariff']} costs {alone[r['tariff']]:.2f}, not {r['yearly_cost']}" for r in solution["tariffs"] if not near(alone[r["tariff"]], r["yearly_cost"])]
    if len(solution["tariffs"]) != len(tariffs):
        broken.append("a tariff is missing from the comparison")
    checks.append(_check("tariffs", broken, f"{len(tariffs)} tariffs priced again"))

    limits = {c.name: Decimal(str(c.value)) for c in problem.limits()}
    spent = sum((_amount(measures[m]["cost"]) for m in chosen), Decimal(0))
    broken = [] if near(spent, t["upfront_cost"]) else [f"the measures cost {spent}, not {t['upfront_cost']}"]
    if spent > limits.get("budget", spent):
        broken.append(f"the measures cost {spent}, over the budget of {limits['budget']}")

    def allowed(m: str, on: str) -> bool:
        gain = alone[on] - year(on, [m])[0]
        return "payback_years" not in limits or _amount(measures[m]["cost"]) <= limits["payback_years"] * gain * Decimal("1.000001")

    broken += [f"{m} takes too long to earn back its cost" for m in chosen if not allowed(m, tariff)]
    checks.append(_check("limits", broken, f"{spent:,.2f} up front, within every limit", "constraint"))

    interest = Decimal(str(problem.parameters.get("interest_percent", 0))) / 100

    def per_year(m: str) -> Decimal:
        price, years = _amount(measures[m]["cost"]), _amount(measures[m]["years"])
        # The payments that are worth the price today: 1 / (1 + i) + 1 / (1 + i)^2 and so on for its life.
        return price / ((1 - (1 + interest) ** -years) / interest if interest else years)

    def worth(on: str, picks: list[str]) -> Decimal:
        return year(on, picks)[0] + sum((per_year(m) for m in picks), Decimal(0))

    ours, better = worth(tariff, chosen), []
    if chosen or not measures:
        others = [m for m in measures if m not in chosen and allowed(m, tariff)]
        tries = [(tariff, [m for m in chosen if m != x]) for x in chosen] + [(tariff, [*chosen, o]) for o in others]
        tries += [(tariff, [*(m for m in chosen if m != x), o]) for x in chosen for o in others]
        tries += [(other, chosen) for other in tariffs if all(allowed(m, other) for m in chosen)]
        for on, picks in tries:
            if sum((_amount(measures[m]["cost"]) for m in picks), Decimal(0)) <= limits.get("budget", Decimal("Infinity")) and worth(on, picks) < ours - Decimal("0.01"):
                better.append(f"{on} with {', '.join(picks) or 'no measure'} is cheaper")
    else:
        better = [f"{o} is cheaper" for o in tariffs if alone[o] < alone[tariff] - Decimal("0.01")]
    checks.append(_check("no_better_neighbor", better, "adding, dropping or swapping one measure, or changing the tariff, does not help"))

    broken = []
    at_slot = defaultdict(list)
    hourly: dict[dt.datetime, Decimal] = defaultdict(Decimal)
    for at, kwh in readings:
        hourly[at.replace(minute=0, second=0, microsecond=0)] += kwh
    for at, kwh in hourly.items():
        at_slot[at.weekday(), at.hour].append(kwh)
    typical = {k: median(v) for k, v in at_slot.items()}
    for e in solution.get("unusual", []):
        first, last = dt.datetime.fromisoformat(e["from"]), dt.datetime.fromisoformat(e["to"])
        part = [(at, k) for at, k in hourly.items() if first <= at <= last]
        total = sum((k for _, k in part), Decimal(0))
        if abs(total - Decimal(str(e["kwh"]))) > Decimal("0.02") or e["kwh"] <= e["normally"]:
            broken.append(f"the stretch from {e['from']} used {total:.2f} kWh, not {e['kwh']}")
    above = sum(sum(k for at, k in hourly.items() if dt.datetime.fromisoformat(e["from"]) <= at <= dt.datetime.fromisoformat(e["to"])) > sum(typical[at.weekday(), at.hour] for at in hourly if dt.datetime.fromisoformat(e["from"]) <= at <= dt.datetime.fromisoformat(e["to"])) for e in solution.get("unusual", [])[:20])
    checks.append(_check("unusual", broken, f"the use of every unusual stretch was added up again; {above} of the {min(20, len(solution.get('unusual', [])))} largest are also above the middle of the same hours in other weeks"))
    if f := solution.get("forecast"):
        checks.append(_check("forecast", _forecast(f, readings, [_amount(r["price"]) for r in tariffs[now]], max(_amount(r.get("standing_per_day")) for r in tariffs[now])), f"its {len(f['tested'])} test days were added up from the readings again, and it was {f['error'] or 0:.1%} off on them"))
    return checks


def _forecast(f: dict[str, Any], readings: list[tuple[dt.datetime, Decimal]], prices: list[Decimal], fee: Decimal) -> list[str]:
    broken, day = [], dt.timedelta(1)
    last = readings[-1][0].replace(minute=0)
    at = [dt.datetime.fromisoformat(r["from"]) for r in f["days"]]
    if at[0] != last + dt.timedelta(hours=1) or any(b - a != day for a, b in zip(at, at[1:])):
        broken.append("the days do not follow the last reading one after another")
    for r in f["days"]:
        kwh, cost = Decimal(str(r["kwh"])), Decimal(str(r["cost"])) - fee
        if not r["low"] <= r["kwh"] <= r["high"] or not kwh * min(prices) - 1 <= cost <= kwh * max(prices) + 1:
            broken.append(f"the day from {r['from']} does not fit its range or the tariff")
    if abs(sum(r["kwh"] for r in f["days"]) - f["kwh"]) > 0.02 * len(at) or abs(sum(r["cost"] for r in f["days"]) - f["cost"]) > 0.02 * len(at):
        broken.append("the days do not add up to the total")
    off = used = 0.0
    for r in f["tested"]:
        first = dt.datetime.fromisoformat(r["from"])
        real = float(sum(k for t, k in readings if first <= t < first + day))
        if abs(real - r["used"]) > 0.02:
            broken.append(f"the day from {r['from']} used {real:.2f} kWh, not {r['used']}")
        off, used = off + abs(real - r["forecast"]), used + real
    if used and abs(off / used - f["error"]) > 1e-3:
        broken.append(f"it was {off / used:.2%} off, not {f['error']:.2%}")
    return broken
