from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MAX_ROWS = 200_000
EMPTY = {"ltd", "limited", "inc", "llc", "gmbh", "plc", "corp", "the", "and", "company", "services", "service", "payment", "card", "com"}
CENT = Decimal("0.01")


class Params(Strict):
    receipt_from: float = Field(0, ge=0, description="Payments below this amount need no receipt")
    days_apart: int = Field(7, ge=0, le=92, description="How many days may lie between a receipt and its payment")
    tolerance: float = Field(0.02, ge=0, le=100, description="How far the tax of one sale may be off, for rounding")


def words(name: str) -> set[str]:
    return {w for w in re.findall(r"\w{3,}", name.lower()) if w not in EMPTY and not w.isdigit()}


def unique(rows: list[tables.Row], column: str, file: str) -> None:
    seen: set[str] = set()
    for r in rows:
        if r[column] in seen:
            raise NeedsInput(f"{file} line {r.line}: {column} {r[column]} is there twice. Each row needs its own.")
        seen.add(r[column])


class Data:
    def __init__(self, problem: Problem, params: Params):
        files, text, date, money = problem.datasets, tables.text, tables.date, tables.decimal
        optional = lambda role, *columns: tables.read(files[role], *columns) if role in files else []  # noqa: E731
        self.paid = tables.read(files["transactions"], {"transaction_id": text, "date": date, "payee": text, "amount": money}, {"category": text, "note": text})
        self.receipts = optional("receipts", {"receipt_id": text, "date": date, "payee": text, "total": money}, {"tax": money, "transaction_id": text})
        self.rules = optional("rules", {"words": text, "category": text})
        self.sales = optional("sales", {"sale_id": text, "date": date, "net": money, "tax": money}, {"rate": money})
        self.returns = optional("returns", {"from": date, "to": date, "tax_due": money}, {"tax_paid": money})
        if (n := len(self.paid) + len(self.receipts) + len(self.sales)) > MAX_ROWS:
            raise TooLarge(f"There are {n:,} rows, and this solver takes {MAX_ROWS:,}. Send a year at a time.")
        unique(self.paid, "transaction_id", "transactions")
        unique(self.receipts, "receipt_id", "receipts")
        unique(self.sales, "sale_id", "sales")
        known = {r["transaction_id"] for r in self.paid}
        ask = [f"receipts line {r.line}: no payment is called {r['transaction_id']}." for r in self.receipts if r["transaction_id"] and r["transaction_id"] not in known]
        ask += [f"returns line {r.line}: it ends before it begins." for r in self.returns if r["to"] < r["from"]]
        if self.returns and not self.sales:
            ask.append("Filed returns are compared with sales. Add the sales.")
        if any(r["tax_paid"] is not None for r in self.returns) and not any(r["tax"] is not None for r in self.receipts):
            ask.append("The returns claim tax on purchases. Add the receipts with the tax printed on them.")
        if ask:
            raise NeedsInput(ask[:5])
        self.params = params
        self.need = [r for r in self.paid if r["amount"] > 0 and r["amount"] >= Decimal(str(params.receipt_from))]
        # The receipts that fit each payment, the nearest day first.
        by_total = defaultdict(list)
        for r in self.receipts:
            by_total[r["total"]].append(r)
        named = defaultdict(list)
        for r in self.receipts:
            if r["transaction_id"]:
                named[r["transaction_id"]].append(r["receipt_id"])
        self.fits: dict[str, list[str]] = {}
        self.alike: dict[str, list[str]] = {}
        for p in self.need:
            near = sorted((abs((r["date"] - p["date"]).days), r["receipt_id"], bool(words(r["payee"]) & words(p["payee"]))) for r in by_total[p["amount"]] if not r["transaction_id"] and abs((r["date"] - p["date"]).days) <= params.days_apart)
            self.fits[p["transaction_id"]] = named[p["transaction_id"]] or [i for _, i, same in near if same]
            self.alike[p["transaction_id"]] = [i for _, i, same in near if not same]


def first_fit(fits: dict[str, list[str]]) -> dict[str, str]:
    used: dict[str, str] = {}
    for payment, options in fits.items():
        if free := next((o for o in options if o not in used), None):
            used[free] = payment
    return used


def most(fits: dict[str, list[str]]) -> dict[str, str]:
    """A receipt for as many payments as can have one: each payment that finds none
    free asks the others, in turn, to take another."""
    used = first_fit(fits)
    done = set(used.values())
    for payment in fits:
        if payment in done:
            continue
        came: dict[str, str] = {}  # receipt: the payment that asked for it
        line, end = [payment], None
        while line and end is None:
            asker = line.pop(0)
            for r in fits[asker]:
                if r not in came:
                    came[r] = asker
                    if r not in used:
                        end = r
                        break
                    line.append(used[r])
        while end is not None:
            asker = came[end]
            before = next((r for r, p in used.items() if p == asker and r != end), None) if asker != payment else None
            used[end] = asker
            end = before
    return used


def category(row: Any, rules: list[Any]) -> tuple[str | None, str]:
    """The category of a payment, or why it has none."""
    if row["category"]:
        return row["category"], ""
    text = f"{row['payee']} {row['note'] or ''}".lower()
    hits = [(len(r["words"]), r["category"]) for r in rules if r["words"].lower() in text]
    best = {c for n, c in hits if n == max(hits)[0]}
    if len(best) == 1:
        return best.pop(), ""
    return None, f"the rules say {' and '.join(sorted(best))}" if best else "no rule names it"


class TaxRecords(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, used: dict[str, str]) -> Candidate:
        pairs = {p: r for r, p in used.items()}
        placed = {r["transaction_id"]: category(r, data.rules) for r in data.paid}
        missing = [{
            "transaction": p["transaction_id"], "date": str(p["date"]), "payee": p["payee"], "amount": float(p["amount"]), "category": placed[p["transaction_id"]][0] or "",
            "possible": next((r for r in data.alike[p["transaction_id"]] if r not in used), ""),
        } for p in data.need if p["transaction_id"] not in pairs]
        missing.sort(key=lambda m: (-m["amount"], m["transaction"]))
        # A receipt for a payment that needs none is not left over.
        spare = {r["transaction_id"] for r in data.paid} - set(pairs)
        unused = [{"receipt": r["receipt_id"], "date": str(r["date"]), "payee": r["payee"], "total": float(r["total"])} for r in data.receipts if r["receipt_id"] not in used and r["transaction_id"] not in spare]
        sums: dict[str, list[Any]] = defaultdict(lambda: [0, Decimal(0), Decimal(0)])
        for p in data.paid:
            s = sums[placed[p["transaction_id"]][0] or "not placed"]
            s[0], s[1], s[2] = s[0] + 1, s[1] + p["amount"], s[2] + (p["amount"] if p["transaction_id"] in pairs else 0)
        errors = []
        for s in data.sales:
            if s["rate"] is None:
                continue
            expected = (s["net"] * s["rate"] / 100).quantize(CENT)
            if abs(s["tax"] - expected) > Decimal(str(data.params.tolerance)):
                errors.append({"sale": s["sale_id"], "date": str(s["date"]), "net": float(s["net"]), "rate": float(s["rate"]), "tax": float(s["tax"]), "expected": float(expected), "difference": float(s["tax"] - expected)})
        errors.sort(key=lambda e: (-abs(e["difference"]), e["sale"]))
        periods = []
        for r in data.returns:
            inside = lambda row: r["from"] <= row["date"] <= r["to"]  # noqa: E731, B023
            for what, filed, real in (("tax on sales", r["tax_due"], sum((s["tax"] for s in data.sales if inside(s)), Decimal(0))), ("tax on purchases", r["tax_paid"], sum((x["tax"] or Decimal(0) for x in data.receipts if inside(x)), Decimal(0)))):
                if filed is not None and abs(filed - real) >= 1:
                    periods.append({"from": str(r["from"]), "to": str(r["to"]), "what": what, "filed": float(filed), "records": float(real), "difference": float(filed - real)})
        needed = sum((p["amount"] for p in data.need), Decimal(0))
        lacking = sum((p["amount"] for p in data.need if p["transaction_id"] not in pairs), Decimal(0))
        solution = {
            "missing": missing, "periods": periods, "tax_errors": errors,
            "uncategorized": [{"transaction": p["transaction_id"], "date": str(p["date"]), "payee": p["payee"], "amount": float(p["amount"]), "why": placed[p["transaction_id"]][1]} for p in data.paid if not placed[p["transaction_id"]][0]],
            "unused": unused,
            "categories": [{"category": c, "payments": n, "amount": float(a), "documented": float(d), "share_documented": round(float(d / a), 4) if a else None} for c, (n, a, d) in sorted(sums.items(), key=lambda x: -x[1][1])],
            "pairs": [{"transaction": p, "receipt": r} for p, r in sorted(pairs.items())],
        }
        metrics = {
            "missing": len(missing), "missing_amount": float(lacking), "documented_share": round(float(1 - lacking / needed), 4) if needed else 1.0, "tax_errors": len(errors),
            "return_difference": round(sum(abs(p["difference"]) for p in periods), 2), "uncategorized": len(solution["uncategorized"]), "payments": len(data.paid),
        }
        return Candidate(name=name, solution=solution, metrics=metrics, score=len(missing))

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "first receipt that fits", first_fit(data.fits))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "most payments with a receipt", most(data.fits))]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, findings = best.solution, best.metrics, []
        if s["missing"]:
            first = s["missing"][0]
            findings.append(Finding(status="verified", text=f"{m['missing']} payments over {m['missing_amount']:,.2f} have no receipt. The largest is {first['amount']:,.2f} to {first['payee']} on {first['date']}."))
            if n := sum(bool(x["possible"]) for x in s["missing"]):
                findings.append(Finding(status="uncertain", text=f"For {n} of them there is a receipt of the same amount under another name. Look at those first."))
        for p in s["periods"][:4]:
            findings.append(Finding(status="verified", text=f"{p['what'][0].upper()}{p['what'][1:]} from {p['from']} to {p['to']}: {p['filed']:,.2f} was filed, and the records come to {p['records']:,.2f}."))
        if s["tax_errors"]:
            findings.append(Finding(status="verified", text=f"{m['tax_errors']} {'sale has' if m['tax_errors'] == 1 else 'sales have'} a tax that does not follow from the rate, off by {sum(abs(e['difference']) for e in s['tax_errors']):,.2f} in all."))
        if s["uncategorized"]:
            findings.append(Finding(status="verified", text=f"{m['uncategorized']} payments have no category, because no rule names them or two rules disagree."))
        if s["unused"]:
            findings.append(Finding(status="uncertain", text=f"{len(s['unused'])} receipts belong to no payment. They may have been paid in cash or from a private account."))
        findings.append(Finding(status="uncertain", text="Whether an expense may be deducted and which rate applies is for your accountant to say."))
        return f"{m['documented_share']:.0%} of the money that needs a receipt has one. {m['missing']} payments have none.", findings
