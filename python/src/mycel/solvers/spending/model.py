"""What in a register deserves a question. Each finding is a rule applied to
rows, so it can be read back in them."""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


@dataclass
class Rules:
    tender_limit: Decimal | None
    split_days: int
    over: Decimal
    late_days: int
    share: Decimal
    today: dt.date


@dataclass
class Question:
    kind: str
    who: str
    amount: Decimal
    detail: str
    contracts: list[int] = field(default_factory=list)  # line numbers
    projects: list[int] = field(default_factory=list)


def same(name: str | None) -> str:
    return re.sub(r"[\W_]+", " ", (name or "").casefold()).strip()


def money(value: Decimal) -> str:
    return f"{value:,.2f}".removesuffix(".00")


def split(rows: list[Any], rules: Rules) -> list[Question]:
    """Purchases below the limit, by one buyer from one supplier within a few
    days, that pass the limit together. Each belongs to one group only."""
    if rules.tender_limit is None:
        return []
    out, pairs = [], defaultdict(list)
    for r in rows:
        if r["date"] and 0 < r["amount"] < rules.tender_limit:
            pairs[same(r["buyer"]), same(r["supplier"])].append(r)
    for found in pairs.values():
        found.sort(key=lambda r: (r["date"], r.line))
        i = 0
        while i < len(found):
            group = [r for r in found[i:] if (r["date"] - found[i]["date"]).days <= rules.split_days]
            total = sum(r["amount"] for r in group)
            if len(group) > 1 and total >= rules.tender_limit:
                days = (group[-1]["date"] - group[0]["date"]).days
                out.append(Question("split", group[0]["supplier"], total, f"{len(group)} purchases within {days} days, each under {money(rules.tender_limit)}, come to {money(total)}", [r.line for r in group]))
                i += len(group)
            else:
                i += 1
    return out


def repeated(rows: list[Any]) -> list[Question]:
    out, alike = [], defaultdict(list)
    for r in rows:
        if r["date"] and r["amount"] > 0:
            alike[same(r["supplier"]), same(r["buyer"]), r["amount"], r["date"], same(r["description"])].append(r)
    for group in alike.values():
        if len({r["contract"] for r in group}) > 1:
            out.append(Question("repeated", group[0]["supplier"], group[0]["amount"] * (len(group) - 1), f"{len(group)} contracts for {money(group[0]['amount'])} on {group[0]['date']}, alike but for their number", [r.line for r in group]))
    return out


def single_bids(rows: list[Any]) -> list[Question]:
    return [Question("one_bid", r["supplier"], r["amount"], f"one offer came in for {r['contract']}, {money(r['amount'])}", [r.line]) for r in rows if r["bids"] == 1]


def leaning(rows: list[Any], rules: Rules) -> list[Question]:
    """Buyers that spend most of their money with one supplier."""
    out, buyers = [], defaultdict(list)
    for r in rows:
        if r["buyer"] and r["amount"] > 0:
            buyers[same(r["buyer"])].append(r)
    for found in buyers.values():
        total, by = sum(r["amount"] for r in found), defaultdict(list)
        for r in found:
            by[same(r["supplier"])].append(r)
        top = max(by.values(), key=lambda g: sum(r["amount"] for r in g))
        part = sum(r["amount"] for r in top)
        if len(found) >= 10 and len(by) >= 3 and len(top) >= 2 and part >= rules.share * total:
            out.append(Question("one_supplier", top[0]["supplier"], part, f"{100 * part / total:.0f}% of what {found[0]['buyer']} spent, in {len(top)} of its {len(found)} contracts", [r.line for r in top]))
    return out


def projects(plans: list[Any], rows: list[Any], rules: Rules) -> list[Question]:
    out, paid = [], defaultdict(list)
    for r in rows:
        if r["project"]:
            paid[same(r["project"])].append(r)
    for p in plans:
        planned, actual = p["planned_cost"], p["actual_cost"]
        if actual is not None and actual > planned * (1 + rules.over) and planned > 0:
            out.append(Question("over_cost", p["project"], actual - planned, f"cost {money(actual)}, planned {money(planned)}, {100 * (actual / planned - 1):.0f}% over", projects=[p.line]))
        if p["planned_end"]:
            end = p["actual_end"] or rules.today
            days = (end - p["planned_end"]).days
            if days > rules.late_days:
                out.append(Question("late", p["project"], Decimal(0), f"{'finished' if p['actual_end'] else 'still open'} {days} days after {p['planned_end']}", projects=[p.line]))
        mine = paid.get(same(p["project"]), [])
        total, known = sum((r["amount"] for r in mine), Decimal(0)), planned if actual is None else actual
        if mine and total > known * (1 + rules.over):
            out.append(Question("contracts_over_project", p["project"], total - known, f"its {len(mine)} contracts come to {money(total)}, and the project says {money(known)}", [r.line for r in mine], [p.line]))
    return out


def review(rows: list[Any], plans: list[Any], rules: Rules) -> list[Question]:
    found = [*projects(plans, rows, rules), *split(rows, rules), *repeated(rows), *single_bids(rows), *leaning(rows, rules)]
    return sorted(found, key=lambda q: (-q.amount, q.kind, q.who, q.contracts, q.projects))


def around(rows: list[Any], limit: Decimal | None) -> tuple[int, int] | None:
    """How many purchases are just below the limit, and how many just above."""
    if limit is None:
        return None
    return sum(limit * Decimal("0.9") <= r["amount"] < limit for r in rows), sum(limit <= r["amount"] < limit * Decimal("1.1") for r in rows)
