"""Judges an audit from the files. It imports nothing from `solver`: it reads
the files itself, looks every quoted value up again and redoes the arithmetic
of every finding in whole cents."""

from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from mycel.core import Check, Problem
from mycel.skills import documents


def _table(path: str) -> dict[int, dict[str, str]]:
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for r in reader:
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
            if any(row.values()):
                out[reader.line_num] = row
    return out


def _cents(raw: str) -> int:
    clean = raw.strip().replace(",", "").strip("$£€ ")
    sign = -1 if clean.startswith("(") else 1
    return sign * int((Decimal(clean.strip("()$£€ ")) * 100).to_integral_value(ROUND_HALF_UP))


def _same(cell: str, quoted: str) -> bool:
    if cell == quoted:
        return True
    try:
        return _cents(cell) == _cents(quoted) and any(c.isdigit() for c in cell)
    except ArithmeticError:
        return cell.upper() == quoted.upper()


def check(problem: Problem, solution: dict[str, Any], terms: int) -> list[Check]:
    files = {role: Path(p) for role, p in problem.datasets.items()}
    sheets = {p.name: _table(str(p)) for role, p in files.items() if role != "documents"}
    bills, paid = sheets[files["invoices"].name], sheets[files["payments"].name]
    money = {r["payment_id"]: _cents(r["amount"]) for r in paid.values()}
    papers = {p.name: documents.text(p) for p in sorted(files["documents"].iterdir()) if p.suffix.lower() in documents.READABLE} if "documents" in files else {}
    as_of = dt.date.fromisoformat(solution["as_of"])
    found, splits = solution["findings"], solution["allocations"]

    def result(name: str, kind: str, wrong: list[str], fine: str) -> Check:
        return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)

    # 1. Every quoted value is where the finding says it is.
    wrong, quoted = [], 0
    for f in found:
        for e in f["evidence"]:
            quoted += 1
            if e["file"] in sheets:
                there = _same(sheets[e["file"]].get(e["line"], {}).get(e["field"], ""), e["value"])
            else:
                text = papers.get(e["file"], [])
                there = 0 < e["line"] <= len(text) and text[e["line"] - 1].strip() == e["value"]
            if not there:
                wrong.append(f"{e['file']} line {e['line']} does not say {e['value']!r}")
        if not f["evidence"] and f["type"] != "unreadable_document":
            wrong.append(f"{f['type']} on {f['subject']} quotes nothing")
    checks = [result("evidence", "evidence", wrong, f"all {quoted} quoted values are in their files, at the line given")]

    # 2. Money is conserved: what was split is what was paid, and all of it is accounted for.
    split_by_payment, split_by_bill, bases = defaultdict(int), defaultdict(int), defaultdict(int)
    for s in splits:
        split_by_payment[s["payment_id"]] += _cents(s["amount"])
        split_by_bill[int(s["line"])] += _cents(s["amount"])
        bases[s["basis"]] += 1
    explained = {f["subject"] for f in found if f["type"] in ("ambiguous_payment", "currency_mismatch", "possible_short_payment", "payment_without_invoice")}
    wrong = [f"{p} is {money.get(p, 0) / 100:.2f} and {c / 100:.2f} of it is split" for p, c in split_by_payment.items() if money.get(p) != c]
    wrong += [f"{p} is neither matched nor explained" for p in money if p not in split_by_payment and p not in explained]
    wrong += [f"{p} is both matched and reported as unmatched" for p in explained if p in split_by_payment]
    checks.append(result("payments_conserved", "independent", wrong, f"all {len(money)} payments are matched to the cent or explained, none twice"))

    # 3. Each invoice's balance follows from the splits.
    wrong, listed = [], {b["line"]: b for b in solution["invoices"]}
    if listed.keys() != bills.keys():
        wrong.append("the invoices listed are not the invoices in the file")
    for line, row in bills.items():
        b = listed.get(line)
        if b and (_cents(b["paid"]) != split_by_bill[line] or _cents(b["open"]) != _cents(row["total"]) - split_by_bill[line]):
            wrong.append(f"the balance of {row['invoice_id']} on line {line} is wrong")
        if b and b["copy_of_line"] and split_by_bill[line]:
            wrong.append(f"the copy of {row['invoice_id']} on line {line} has payments")
    checks.append(result("balances", "independent", wrong, f"the balance of all {len(bills)} invoices was recomputed"))

    # 4. Nothing overdue or overpaid is left out.
    said = {(f["type"], f["subject"]) for f in found} | {(f["type"], f.get("other")) for f in found}
    wrong = []
    for line, row in bills.items():
        if listed.get(line, {}).get("copy_of_line"):
            continue
        left, i = _cents(row["total"]) - split_by_bill[line], row["invoice_id"]
        due = dt.date.fromisoformat(row["due_date"][:10]) if row.get("due_date") else dt.date.fromisoformat(row["date"][:10]) + dt.timedelta(days=terms)
        if left > 0 and due < as_of and not {("unpaid_invoice", i), ("partly_paid_invoice", i)} & said:
            wrong.append(f"{i} is overdue and not reported")
        if left < 0 and not {("overpaid_invoice", i), ("duplicate_payment", i), ("possible_duplicate_payment", i)} & said:
            wrong.append(f"{i} is overpaid and not reported")
    checks.append(result("nothing_left_out", "independent", wrong, f"every invoice open past its due date on {as_of}, or overpaid, is reported"))

    # 5. The arithmetic of each certain finding, from the values it quotes.
    wrong, redone = [], 0
    by_id: dict[str, tuple[int, dict[str, str]]] = {}
    for line, row in bills.items():
        by_id.setdefault(row["invoice_id"], (line, row))
    for f in found:
        values: dict[str, list[Decimal]] = defaultdict(list)
        for e in f["evidence"]:
            if e["file"] in sheets and e["field"] in ("amount", "total", "quantity", "unit_price"):
                role = next(r for r, p in files.items() if p.name == e["file"])
                values[f"{role}.{e['field']}"].append(Decimal(_cents(e["value"])) / 100 if e["field"] in ("amount", "total") else Decimal(e["value"].replace(",", "").strip("$£€ ")))
        one = lambda key, v=values: v[key][0]  # noqa: E731
        cents = lambda v: int((v * 100).to_integral_value(ROUND_HALF_UP))  # noqa: E731
        kind = f["type"]
        if kind == "total_error":
            expected = cents(one("invoices.total") - sum(values["lines.amount"]))
        elif kind == "line_error":
            expected = cents(one("lines.amount")) - cents(one("lines.quantity") * one("lines.unit_price"))
        elif kind == "price_above_contract":
            expected = cents((one("lines.unit_price") - one("contracts.unit_price")) * one("lines.quantity"))
        elif kind == "billed_not_received":
            expected = cents((one("lines.quantity") - sum(values["receipts.quantity"])) * (values["lines.unit_price"] or [Decimal(0)])[0])
        elif kind in ("unpaid_invoice", "partly_paid_invoice", "overpaid_invoice", "duplicate_payment", "possible_duplicate_payment"):
            line, row = by_id[f["other"] if kind.endswith("duplicate_payment") else f["subject"]]
            expected = abs(_cents(row["total"]) - split_by_bill[line])
        elif kind in ("duplicate_invoice", "possible_duplicate_invoice"):
            expected = _cents(bills[f["line"]]["total"])
        elif kind == "entered_wrong":
            quote = next(e["value"] for e in f["evidence"] if e["file"] == f["other"] and e["field"] == "total")
            expected = cents(one("invoices.total")) - _cents(quote.split()[-1])
        else:
            continue
        redone += 1
        if expected != _cents(f["amount"]) or (kind not in ("total_error", "line_error", "entered_wrong") and expected <= 0) or expected == 0:
            wrong.append(f"{kind} on {f['subject']} should be {expected / 100:.2f}, not {f['amount']}")
    checks.append(result("arithmetic", "independent", wrong, f"the amounts of {redone} findings were worked out again and agree"))
    return checks
