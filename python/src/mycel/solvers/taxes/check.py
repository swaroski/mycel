"""Judges the review from the files, in exact decimals. It imports nothing from the solver."""

from __future__ import annotations

import csv
import datetime as dt
import re
from collections import Counter, defaultdict
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from mycel.core import Check, Problem

_VAGUE = {"ltd", "limited", "inc", "llc", "gmbh", "plc", "corp", "the", "and", "company", "services", "service", "payment", "card", "com"}


def _rows(path: str | None) -> list[dict[str, str]]:
    if not path:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _money(raw: str) -> Decimal:
    raw = raw.replace(",", "").strip("$£€ ")
    return -Decimal(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else Decimal(raw)


def _day(row: dict[str, str], column: str = "date") -> dt.date:
    return dt.date.fromisoformat(row[column][:10])


def _named(text: str) -> set[str]:
    return {w for w in re.split(r"\W+", text.lower()) if len(w) > 2 and not w.isdigit()} - _VAGUE


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    files = problem.datasets
    paid = {r["transaction_id"]: r for r in _rows(files["transactions"])}
    slips = {r["receipt_id"]: r for r in _rows(files.get("receipts"))}
    sales, rules, returns = _rows(files.get("sales")), _rows(files.get("rules")), _rows(files.get("returns"))
    same = lambda told, true: abs(Decimal(str(told)) - true) < Decimal("0.005")  # noqa: E731

    def fits(p: dict[str, str], r: dict[str, str]) -> bool:
        if r.get("transaction_id"):
            return r["transaction_id"] == p["transaction_id"]
        return _money(r["total"]) == _money(p["amount"]) and abs(_day(r) - _day(p)).days <= params["days_apart"] and bool(_named(r["payee"]) & _named(p["payee"]))

    pairs, wrong = {x["transaction"]: x["receipt"] for x in solution["pairs"]}, []
    wrong += [f"receipt {r} is used {n} times" for r, n in Counter(pairs.values()).items() if n > 1]
    wrong += [f"receipt {r} does not fit payment {p}" for p, r in pairs.items() if p not in paid or r not in slips or not fits(paid[p], slips[r])]
    checks = [_check("pairs", wrong, f"{len(pairs)} receipts held against their payments", "evidence")]

    need = {i for i, p in paid.items() if _money(p["amount"]) > 0 and _money(p["amount"]) >= Decimal(str(params["receipt_from"]))}
    told = {m["transaction"]: m for m in solution["missing"]}
    wrong = [f"{i} is {'listed and has a receipt' if i in told else 'left out'}" for i in sorted(set(told) ^ (need - set(pairs)))]
    wrong += [f"{i} is not {m['amount']}" for i, m in told.items() if i in paid and not same(m["amount"], _money(paid[i]["amount"]))]
    wrong += [f"{i} has no receipt {m['possible']} like it" for i, m in told.items() if m["possible"] and (m["possible"] not in slips or i not in paid or _money(slips[m["possible"]]["total"]) != _money(paid[i]["amount"]))]
    # One more payment could have a receipt if a free receipt leads, from swap to
    # swap, to a payment without one. This walks from the receipts, the other way round.
    by_amount = defaultdict(list)
    for i in need:
        by_amount[_money(paid[i]["amount"])].append(i)
    held = {r: p for p, r in pairs.items()}
    seen: set[str] = set()
    queue = [r for r in slips if r not in held]
    while queue:
        r = queue.pop()
        slip = slips[r]
        for i in [slip["transaction_id"]] if slip.get("transaction_id") else by_amount[_money(slip["total"])]:
            if i in seen or i not in need or not fits(paid[i], slip) or any(x.get("transaction_id") == i for x in slips.values() if x is not slip and not slip.get("transaction_id")):
                continue
            seen.add(i)
            if i not in pairs:
                wrong.append(f"{i} could have a receipt, starting from {r}")
            else:
                queue.append(pairs[i])
    checks.append(_check("missing", wrong, f"{len(told)} payments without a receipt, and no pairing leaves fewer"))

    left = {u["receipt"] for u in solution["unused"]}
    real = {r for r, slip in slips.items() if r not in held and not (slip.get("transaction_id") and slip["transaction_id"] not in pairs)}
    checks.append(_check("unused", [f"receipt {r} is {'used or unknown' if r in left else 'left out'}" for r in sorted(left ^ real)] + [f"receipt {u['receipt']} is not over {u['total']}" for u in solution["unused"] if u["receipt"] in slips and not same(u["total"], _money(slips[u["receipt"]]["total"]))], f"{len(left)} receipts without a payment", "evidence"))

    wrong, sums = [], defaultdict(lambda: [0, Decimal(0), Decimal(0)])
    unsure = {u["transaction"] for u in solution["uncategorized"]}
    for i, p in paid.items():
        text, place = f"{p['payee']} {p.get('note', '')}".lower(), p.get("category") or None
        if not place:
            hits = sorted(((len(r["words"]), r["category"]) for r in rules if r["words"].lower() in text), reverse=True)
            best = {c for n, c in hits if n == hits[0][0]}
            place = best.pop() if len(best) == 1 else None
        if (place is None) != (i in unsure):
            wrong.append(f"{i} {'has no category' if place is None else 'belongs to ' + place}")
        s = sums[place or "not placed"]
        s[0], s[1], s[2] = s[0] + 1, s[1] + _money(p["amount"]), s[2] + (_money(p["amount"]) if i in pairs else 0)
    listed = {c["category"]: c for c in solution["categories"]}
    if set(listed) != set(sums):
        wrong.append("the list of categories is not the one in the files")
    wrong += [f"{c} is not added up right" for c, (n, a, d) in sums.items() if c in listed and not (listed[c]["payments"] == n and same(listed[c]["amount"], a) and same(listed[c]["documented"], d) and (not a or abs(listed[c]["share_documented"] - float(d / a)) < 1e-4))]
    checks.append(_check("categories", wrong, f"{len(paid)} payments placed again by the rules"))

    wrong, errors = [], {e["sale"]: e for e in solution["tax_errors"]}
    for s in sales:
        if not s.get("rate"):
            continue
        right = (_money(s["net"]) * _money(s["rate"]) / 100).quantize(Decimal("0.01"), ROUND_HALF_EVEN)
        off, e = _money(s["tax"]) - right, errors.pop(s["sale_id"], None)
        if (abs(off) > Decimal(str(params["tolerance"]))) != (e is not None) or e and not (same(e["difference"], off) and same(e["expected"], right) and same(e["net"], _money(s["net"])) and same(e["tax"], _money(s["tax"])) and same(e["rate"], _money(s["rate"]))):
            wrong.append(f"the tax of {s['sale_id']} should be {right}")
    wrong += [f"no sale is called {s}" for s in errors]
    checks.append(_check("sales_tax", wrong, f"the tax of {len(sales)} sales worked out again"))

    wrong, told_periods = [], {(p["from"], p["to"], p["what"]): p for p in solution["periods"]}
    for r in returns:
        first, last = _day(r, "from"), _day(r, "to")
        for what, column, rows, tax in (("tax on sales", "tax_due", sales, "tax"), ("tax on purchases", "tax_paid", list(slips.values()), "tax")):
            if not r.get(column):
                continue
            true = sum((_money(x[tax]) for x in rows if x.get(tax) and first <= _day(x) <= last), Decimal(0))
            p = told_periods.pop((str(first), str(last), what), None)
            if (abs(_money(r[column]) - true) >= 1) != (p is not None) or p and not (same(p["records"], true) and same(p["filed"], _money(r[column])) and same(p["difference"], _money(r[column]) - true)):
                wrong.append(f"{what} from {first} to {last} comes to {true}")
    wrong += [f"no return covers {k[0]} to {k[1]}" for k in told_periods]
    checks.append(_check("returns", wrong, f"{len(returns)} filed returns added up again"))
    return checks
