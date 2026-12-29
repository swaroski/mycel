"""Judges a review from the files. It imports nothing from the solver, rebuilds
every finding from its rows and counts each kind again."""

from __future__ import annotations

import csv
import datetime as dt
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import groupby
from typing import Any

from mycel.core import Check, Problem


_SHOWN = 2000  # as many as an answer lists


def _rows(path: str) -> dict[int, dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader, out = csv.DictReader(f), {}
        for r in reader:
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
            if any(row.values()):
                out[reader.line_num] = row
    return out


def _amount(raw: str | None) -> Fraction:
    raw = (raw or "0").replace(",", "").strip("$£€ ")
    return -Fraction(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else Fraction(raw)


def _name(raw: str | None) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in (raw or "").casefold()).split())


def _day(raw: str | None) -> dt.date | None:
    return dt.date.fromisoformat(raw[:10]) if raw else None


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    contracts = _rows(problem.datasets["contracts"])
    projects = _rows(problem.datasets["projects"]) if "projects" in problem.datasets else {}
    limit = Fraction(str(params["tender_limit"])) if params["tender_limit"] else None
    over, share = 1 + Fraction(str(params["over_percent"])) / 100, Fraction(str(params["supplier_share"])) / 100
    amount = {n: _amount(r["amount"]) for n, r in contracts.items()}
    day = {n: _day(r.get("date")) for n, r in contracts.items()}
    pair = {n: (_name(r.get("buyer")), _name(r["supplier"])) for n, r in contracts.items()}
    days = [d for d in day.values() if d] + [d for r in projects.values() if (d := _day(r.get("actual_end")))]
    today = _day(params["today"]) or max(days, default=None)
    near = lambda a, b: abs(float(a) - b) <= 0.005 + 1e-9 * abs(b)  # noqa: E731
    by_project, spent = defaultdict(list), defaultdict(Fraction)
    for n, r in contracts.items():
        if r.get("project"):
            by_project[_name(r["project"])].append(n)
        if amount[n] > 0:
            spent[pair[n][0]] += amount[n]

    def holds(q: dict[str, Any]) -> bool:
        lines, kind = q["contract_lines"], q["kind"]
        if any(n not in contracts for n in lines) or any(n not in projects for n in q["project_lines"]) or len(set(lines)) != len(lines):
            return False
        total = sum(amount[n] for n in lines)
        if q["project_lines"]:
            p = projects[q["project_lines"][0]]
            planned, actual = _amount(p["planned_cost"]), _amount(p["actual_cost"]) if p.get("actual_cost") else None
            if kind == "over_cost":
                return actual is not None and actual > planned * over and near(actual - planned, q["amount"])
            if kind == "late":
                return ((_day(p.get("actual_end")) or today) - _day(p["planned_end"])).days > params["late_days"]
            known = planned if actual is None else actual
            return kind == "contracts_over_project" and sorted(lines) == sorted(by_project[_name(p["project"])]) and total > known * over and near(total - known, q["amount"])
        if not lines or any(_name(q["who"]) != pair[n][1] for n in lines):
            return False
        if kind == "one_bid":
            return len(lines) == 1 and Fraction(contracts[lines[0]].get("bids") or 0) == 1 and near(total, q["amount"])
        if len({pair[n] for n in lines}) != 1:
            return False
        if kind == "split":
            when = [day[n] for n in lines]
            return limit is not None and len(lines) > 1 and all(0 < amount[n] < limit for n in lines) and (max(when) - min(when)).days <= params["split_days"] and total >= limit and near(total, q["amount"])
        if kind == "repeated":
            return len({(amount[n], day[n], _name(contracts[n].get("description"))) for n in lines}) == 1 and len({contracts[n]["contract"] for n in lines}) > 1 and near(total - amount[lines[0]], q["amount"])
        return kind == "one_supplier" and total >= share * spent[pair[lines[0]][0]] and near(total, q["amount"])

    shown = solution["questions"]
    broken = [f"{q['who']}: {q['detail']} does not follow from its rows" for q in shown if not holds(q)]
    checks = [_check("evidence", broken, f"{len(shown)} findings rebuilt from the rows they name", "evidence")]

    count: Counter[str] = Counter()
    for p in projects.values():
        planned, actual = _amount(p["planned_cost"]), _amount(p["actual_cost"]) if p.get("actual_cost") else None
        count["over_cost"] += actual is not None and planned > 0 and actual > planned * over
        count["late"] += bool(p.get("planned_end")) and ((_day(p.get("actual_end")) or today) - _day(p["planned_end"])).days > params["late_days"]
        mine = by_project[_name(p["project"])]
        count["contracts_over_project"] += bool(mine) and sum(amount[n] for n in mine) > (planned if actual is None else actual) * over
    count["one_bid"] = sum(Fraction(r.get("bids") or 0) == 1 for r in contracts.values())
    alike = lambda n: (pair[n], amount[n], str(day[n]), _name(contracts[n].get("description")))  # noqa: E731
    dated = sorted((n for n in contracts if day[n] and amount[n] > 0), key=alike)
    count["repeated"] = sum(len({contracts[n]["contract"] for n in g}) > 1 for _, g in groupby(dated, key=alike))
    if limit is not None:
        for _, g in groupby(sorted((n for n in dated if amount[n] < limit), key=lambda n: (pair[n], day[n], n)), key=lambda n: pair[n]):
            waiting = list(g)
            while waiting:
                first = day[waiting[0]]
                inside = [n for n in waiting if day[n] <= first + dt.timedelta(days=params["split_days"])]
                hit = len(inside) > 1 and sum(amount[n] for n in inside) >= limit
                count["split"] += hit
                waiting = waiting[len(inside) if hit else 1 :]
    for buyer in {b for b, _ in pair.values() if b}:
        mine = [n for n in contracts if pair[n][0] == buyer and amount[n] > 0] if spent[buyer] else []
        each, often = defaultdict(Fraction), Counter(pair[n][1] for n in mine)
        for n in mine:
            each[pair[n][1]] += amount[n]
        if len(mine) >= 10 and len(each) >= 3:
            top = max(each, key=each.__getitem__)
            count["one_supplier"] += often[top] >= 2 and each[top] >= share * spent[buyer]
    said = solution["counts"]
    broken = [f"{count[k]} of kind {k}, not {said.get(k, 0)}" for k in count.keys() | said.keys() if count[k] != said.get(k, 0)]
    if len(shown) != min(sum(count.values()), _SHOWN):
        broken.append(f"{len(shown)} findings are listed, and there are {sum(count.values())}")
    checks.append(_check("complete", broken, f"{sum(count.values())} findings counted again, kind by kind"))

    t = solution["totals"]
    asked = {n for q in shown for n in q["contract_lines"]}
    broken = [] if near(sum(amount.values()), t["amount"]) else [f"the contracts come to {float(sum(amount.values())):,.2f}, not {t['amount']:,.2f}"]
    if sum(said.values()) == len(shown) and not near(sum(amount[n] for n in asked), t["in_question"]):
        broken.append("the amount in question is not that of the rows named")
    checks.append(_check("totals", broken, f"{len(contracts):,} contracts added up again to {float(sum(amount.values())):,.2f}"))
    return checks
