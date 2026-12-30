"""Judges the rises from the bill itself, in exact decimals. It imports nothing
from the solver."""

from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Any

from mycel.core import Check, Problem

_FOCUS = {"date": "chargeperiodstart", "service": "servicename", "cost": "billedcost", "account": "subaccountid", "region": "regionid", "resource": "resourceid", "usage_type": "chargedescription", "usage": "consumedquantity"}
_DAY = dt.timedelta(1)


def _money(raw: str) -> Decimal:
    raw = raw.replace(",", "").strip("$£€ ")
    return -Decimal(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else Decimal(raw)


def _bill(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    rows = [r for r in rows if any(r.values())]
    return [{k: r.get(v, "").replace("NULL", "") for k, v in _FOCUS.items()} for r in rows] if "billedcost" in rows[0] else rows


def _usual(cost: dict[dt.date, Decimal], before: list[dt.date], day: dt.date) -> Decimal:
    same = [cost.get(b, Decimal(0)) for b in before if b.weekday() == day.weekday()] or [cost.get(b, Decimal(0)) for b in before]
    same.sort()
    return (same[(len(same) - 1) // 2] + same[len(same) // 2]) / 2


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    rows = _bill(problem.datasets["bill"])
    near = lambda told, true: abs(Decimal(str(told)) - true) <= Decimal("0.0002") + abs(true) / 10**9  # noqa: E731
    by_day: dict[str, dict[dt.date, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    charged: dict[str, dict[dt.date, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    credit: dict[dt.date, Decimal] = defaultdict(Decimal)
    of: dict[str, list[tuple[dt.date, Decimal, dict[str, str]]]] = defaultdict(list)
    for r in rows:
        day, cost = dt.date.fromisoformat(r["date"][:10]), _money(r["cost"])
        by_day[r["service"]][day] += cost
        if cost > 0:
            charged[r["service"]][day] += cost
            of[r["service"]].append((day, cost, r))
        else:
            credit[day] -= cost
    first, last = min(min(d) for d in by_day.values()), max(max(d) for d in by_day.values())
    days = [first + i * _DAY for i in range((last - first).days + 1)]

    wrong, parts, spans = [], [], defaultdict(list)
    for r in solution["rises"]:
        cost, name = charged.get(r["service"], {}), f"{r['service']} from {r['from']}"
        start, end = dt.date.fromisoformat(r["from"]), dt.date.fromisoformat(r["to"])
        its, before = [d for d in days if start <= d <= end], [dt.date.fromisoformat(d) for d in r["compared_with"]]
        if not its or len(its) != r["days"] or len(set(before)) != len(before) or len(before) < 7 or max(before) >= start or min(before) < first:
            wrong.append(f"{name} is not compared with days before it")
            continue
        wanted = sum(_usual(cost, before, d) for d in its)
        true = sum(cost.get(d, Decimal(0)) for d in its)
        if not (near(r["before_per_day"], wanted / len(its)) and near(r["after_per_day"], true / len(its)) and near(r["extra"], true - wanted) and true > wanted):
            wrong.append(f"{name} costs {true - wanted:.2f} more, not {r['extra']}")
        # Of the two days after the end, one at least is nearer to the usual cost of its weekday.
        after = [cost.get(d, Decimal(0)) - _usual(cost, before, d) for d in (end + _DAY, end + 2 * _DAY) if d <= last]
        if r["over"] and (len(after) < 2 or min(after) >= (true - wanted) / len(its)):
            wrong.append(f"{name} is not over")
        spans[r["service"]] += its
        inside, early = set(its), set(before)
        for p in r["parts"]:
            was = sum((c for d, c, x in of[r["service"]] if d in early and x.get(p["kind"]) == p["name"]), Decimal(0)) / len(before)
            now = sum((c for d, c, x in of[r["service"]] if d in inside and x.get(p["kind"]) == p["name"]), Decimal(0)) / len(its)
            whole = sum((c for d, c, x in of[r["service"]] if d in inside and x.get(p["kind"])), Decimal(0)) / len(its) - sum((c for d, c, x in of[r["service"]] if d in early and x.get(p["kind"])), Decimal(0)) / len(before)
            if not (near(p["before_per_day"], was) and near(p["after_per_day"], now) and whole > 0 and near(p["share"], (now - was) / whole)):
                parts.append(f"{p['kind']} {p['name']} of {name} is not as told")
        if u := r["usage"]:
            used = [[(_money(x["usage"]), c) for d, c, x in of[r["service"]] if d in when] for when in (early, inside)]
            sums = [(sum(q for q, _ in side), sum(c for _, c in side)) for side in used]
            told = ((u["before_per_day"], u["price_before"], len(before)), (u["after_per_day"], u["price_after"], len(its)))
            if not all(near(q, amount / n) and near(price, money / amount) for (amount, money), (q, price, n) in zip(sums, told)):
                parts.append(f"the use of {name} is not as told")
    checks = [_check("rises", wrong, f"{len(solution['rises'])} rises added up again"), _check("where", parts, f"{sum(len(r['parts']) for r in solution['rises'])} parts of them added up again", "evidence")]

    # A week in which every day costs far more than any day of the four weeks before it.
    least, share = Decimal(str(solution["least_per_day"])), Decimal(str(params["rise_percent"])) / 100
    average = sum((sum(c.values()) for c in by_day.values()), Decimal(0)) / len(days)
    wanted_least = Decimal(str(params["least_per_day"])) if params.get("least_per_day") else max(average / 100, Decimal("0.01"))
    missed = [] if near(solution["least_per_day"], wanted_least) else ["the smallest rise that counts is not the one asked for"]
    for service, cost in charged.items() if solution["totals"]["rises"] <= len(solution["rises"]) else ():
        line = [cost.get(d, Decimal(0)) for d in days]
        for i in range(28, len(days) - 6):
            before, week = line[i - 28 : i], line[i : i + 7]
            top = max(before)
            if min(week) > top + max(least, share * abs(top), 2 * (top - min(before))) and not set(days[i : i + 7]) & set(spans[service]):
                missed.append(f"{service} cost more in every day of the week from {days[i]} than in the 28 days before")
                break
    checks.append(_check("complete", missed, "no week stands above the four before it without being listed", "independent"))

    wrong, t = [], solution["totals"]
    if not near(t["cost"], sum((sum(c.values()) for c in by_day.values()), Decimal(0))) or t["days"] != len(days) or (t["first_day"], t["last_day"]) != (str(first), str(last)) or t["services"] != len(by_day):
        wrong.append("the total of the bill is not as told")
    n = min(28, len(days) // 2)
    for s in solution["services"]:
        cost = by_day.get(s["service"], {})
        true = (sum(cost.values(), Decimal(0)), sum((cost.get(d, Decimal(0)) for d in days[:n]), Decimal(0)) / n, sum((cost.get(d, Decimal(0)) for d in days[-n:]), Decimal(0)) / n)
        if not all(near(a, b) for a, b in zip((s["total"], s["first_weeks_per_day"], s["last_weeks_per_day"]), true)):
            wrong.append(f"{s['service']} is not added up right")
    if not all(near(told, sum((credit.get(d, Decimal(0)) for d in part), Decimal(0)) / n) for told, part in zip(solution["credits"], (days[:n], days[-n:]))):
        wrong.append("the credits are not added up right")
    for c in solution["chart"]:
        if any(not near(p["cost"], charged[c["service"]].get(dt.date.fromisoformat(p["day"]), Decimal(0))) for p in c["points"]):
            wrong.append(f"the chart of {c['service']} is wrong")
    checks.append(_check("totals", wrong, f"{len(rows):,} charges and {len(by_day)} services added up again"))
    return checks
