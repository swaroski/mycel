from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from typing import Any

from pydantic import Field as Setting

from mycel.answer import names
from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict
from mycel.skills import documents, tables

from .check import check

CENT = Decimal("0.01")
EXTRAS = re.compile(r"^(sales )?(tax|vat|gst|shipping|freight|delivery)\b", re.IGNORECASE)
SUFFIXES = re.compile(r"\b(incorporated|inc|llc|ltd|limited|plc|corp|corporation|company|co|gmbh|ag|sa|bv|pty)\b")
# Beyond this many open invoices of one vendor, sums that explain a payment turn up by chance.
MAX_COMBINED, MAX_OPEN = 6, 25


class Params(Strict):
    as_of: dt.date | None = Setting(None, description="The day to judge overdue invoices on. The last payment date when not given")
    payment_terms_days: int = Setting(30, ge=0, le=365, description="Days to pay an invoice that has no due date")
    duplicate_window_days: int = Setting(10, ge=0, le=90, description="How close two look-alike invoices must be to be questioned")


@lru_cache(maxsize=None)
def squash(number: str) -> str:
    """INV-00123, inv 123 and INV123 are one number."""
    return re.sub(r"(?<!\d)0+(?=\d)", "", re.sub(r"[^A-Z0-9]", "", number.upper()))


@lru_cache(maxsize=None)
def company(name: str) -> str:
    return "".join(SUFFIXES.sub(" ", re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and "))).split())


def same_company(one: str, two: str) -> bool:
    """Banks cut names short, so the start of a name is enough from eight letters on."""
    a, b = company(one), company(two)
    return a == b or (min(len(a), len(b)) >= 8 and (a.startswith(b) or b.startswith(a)))


def by_company(bills: list[Bill]) -> dict[str, list[Bill]]:
    """Names that `same_company` could accept share their first eight letters."""
    out: dict[str, list[Bill]] = defaultdict(list)
    for b in bills:
        out[company(b.vendor)[:8]].append(b)
    return out


def money(value: Decimal) -> str:
    return f"{value.quantize(CENT)}"


@dataclass
class Bill:
    id: str
    vendor: str
    date: dt.date
    due: dt.date
    total: Decimal
    currency: str
    line: int
    paid: Decimal = Decimal(0)
    by: list[str] = field(default_factory=list)
    # A payment that names no invoice was matched here although its sum does not settle it.
    guessed: bool = False

    @property
    def open(self) -> Decimal:
        return self.total - self.paid


@dataclass
class Data:
    params: Params
    names: dict[str, str]
    bills: list[Bill]
    payments: list[tables.Row]
    lines: dict[str, list[tables.Row]]
    contracts: list[tables.Row]
    receipts: list[tables.Row]
    papers: list[documents.Document]
    unread: list[str]
    as_of: dt.date


def evidence(file: str, line: int, column: str, value: str) -> dict[str, Any]:
    return {"file": file, "line": line, "field": column, "value": value}


# What an audit can report, for reading one from elsewhere. Kinds that share a
# number describe one problem in different words.
KINDS = {
    "duplicate_payment": 1, "possible_duplicate_payment": 1, "overpaid_invoice": 1, "duplicate_invoice": 2, "possible_duplicate_invoice": 2, "total_error": 3, "entered_wrong": 3,
    "line_error": 3, "partly_paid_invoice": 4, "possible_short_payment": 4, "payment_without_invoice": 5, "ambiguous_payment": 5, "payee_mismatch": 6, "reference_mismatch": 7,
    "currency_mismatch": 8, "price_above_contract": 9, "outside_contract": 10, "billed_not_received": 11, "document_not_entered": 12, "unreadable_document": 13, "unpaid_invoice": 14,
}


def _kind(raw: str) -> str:
    kind = re.sub(r"[\s-]+", "_", raw.strip().lower())
    if kind not in KINDS:
        raise ValueError(f"{raw!r} is not one of {', '.join(sorted(KINDS))}")
    return kind


class DocumentAudit(Solver):
    Params = Params
    answer = ({"type": _kind, "subject": tables.text}, {})

    def outside(self, data: Data, rows: list[tables.Row]) -> tuple[Candidate, list[Check]]:
        """An audit is a list of findings, so it is held against a complete one."""
        ours = self.propose(data, 0, [], 0)[0]
        known = {squash(x) for x in [*(b.id for b in data.bills), *(p["payment_id"] for p in data.payments), *data.unread, *(d.file for d in data.papers), *(f["subject"] for f in ours.solution["findings"])]}
        strange = [f"{r['subject']} is not in your files" for r in rows if squash(r["subject"]) not in known]
        # Of a pair, such as two payments of one invoice, either may be named.
        true = [({squash(f["subject"]), squash(f.get("other") or f["subject"])}, f) for f in ours.solution["findings"]]
        said = {(KINDS[r["type"]], squash(r["subject"])) for r in rows}
        missed = [f["text"] for subjects, f in true if f["confidence"] == "certain" and not any((KINDS[f["type"]], s) in said for s in subjects)]
        extra = [f"{r['subject']} as {r['type'].replace('_', ' ')}" for r in rows if squash(r["subject"]) in known and not any(KINDS[f["type"]] == KINDS[r["type"]] and squash(r["subject"]) in subjects for subjects, f in true)]
        sure = sum(f["confidence"] == "certain" for _, f in true)
        few = lambda texts: "; ".join(texts[:5]) + (f" and {len(texts) - 5} more" if len(texts) > 5 else "")  # noqa: E731
        return Candidate(name="the answer", solution=ours.solution), [
            names(list(dict.fromkeys(strange))),
            Check(name="nothing_missed", kind="constraint", passed=not missed, detail=f"{len(missed)} of {sure} are missing: {few(missed)}" if missed else f"all {sure} findings that are certain are in the answer"),
            Check(name="nothing_extra", kind="constraint", required=False, passed=not extra, detail=f"Mycel did not find {few(extra)}. Look at these yourself" if extra else "Mycel found everything it reports too"),
        ]

    def prepare(self, problem: Problem, params: Params) -> Data:
        files = problem.datasets
        invoices = tables.read(files["invoices"], {"invoice_id": tables.text, "vendor": tables.text, "date": tables.date, "total": tables.decimal}, {"due_date": tables.date, "currency": tables.text})
        payments = tables.read(files["payments"], {"payment_id": tables.text, "date": tables.date, "payee": tables.text, "amount": tables.decimal}, {"reference": tables.text, "currency": tables.text})
        lines = tables.read(files["lines"], {"invoice_id": tables.text, "item": tables.text, "amount": tables.decimal}, {"quantity": tables.decimal, "unit_price": tables.decimal}) if "lines" in files else []
        contracts = tables.read(files["contracts"], {"vendor": tables.text, "item": tables.text, "unit_price": tables.decimal}, {"valid_from": tables.date, "valid_to": tables.date}) if "contracts" in files else []
        receipts = tables.read(files["receipts"], {"invoice_id": tables.text, "item": tables.text, "quantity": tables.decimal}) if "receipts" in files else []
        twice = [p for p, n in Counter(r["payment_id"] for r in payments).items() if n > 1]
        ask = [f"payments uses the payment_id {p} more than once. Each payment needs its own." for p in twice[:5]]
        known = {r["invoice_id"] for r in invoices}
        strays = sorted({r["invoice_id"] for r in [*lines, *receipts]} - known)
        ask += [f"lines or receipts mention invoice {i}, which invoices does not list." for i in strays[:5]]
        papers, unread = [], []
        if "documents" in files:
            folder = Path(files["documents"])
            if not folder.is_dir():
                ask.append("documents must be a folder.")
            else:
                kept = [p for p in sorted(folder.iterdir()) if p.is_file() and not p.name.startswith(".")]
                papers = [documents.invoice(p) for p in kept if p.suffix.lower() in documents.READABLE]
                unread = [p.name for p in kept if p.suffix.lower() not in documents.READABLE]
        if ask:
            raise NeedsInput(ask)
        grouped = defaultdict(list)
        for r in lines:
            grouped[r["invoice_id"]].append(r)
        bills = [Bill(r["invoice_id"], r["vendor"], r["date"], r["due_date"] or r["date"] + dt.timedelta(params.payment_terms_days), r["total"], (r["currency"] or "").upper(), r.line) for r in invoices]
        as_of = params.as_of or max(r["date"] for r in payments)
        return Data(params, {role: Path(p).name for role, p in files.items()}, bills, payments, grouped, contracts, receipts, papers, unread, as_of)

    def baseline(self, data: Data) -> Candidate:
        """What a spreadsheet lookup finds: the same reference, the same amount."""
        bills = {}
        for b in data.bills:
            bills.setdefault(b.id, b)
        matched, used, found = Decimal(0), Counter(), []
        for p in data.payments:
            bill = bills.get(p["reference"] or "")
            if bill and bill.total == p["amount"]:
                matched += p["amount"]
                used[bill.id] += 1
                if used[bill.id] > 1:
                    found.append({"type": "duplicate_payment", "subject": p["payment_id"]})
            else:
                found.append({"type": "payment_without_invoice", "subject": p["payment_id"]})
        found += [{"type": "duplicate_invoice", "subject": i} for i, n in Counter(b.id for b in data.bills).items() if n > 1]
        found += [{"type": "unpaid_invoice", "subject": b.id} for b in data.bills if not used[b.id] and b.due < data.as_of]
        total = sum((abs(p["amount"]) for p in data.payments), Decimal(0))
        return Candidate(name="exact lookup by reference and amount", solution={"findings": found}, metrics={"findings": len(found), "payments_matched_value": _share(matched, total)})

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        found: list[dict[str, Any]] = []
        copies = self._duplicate_invoices(data, found)
        splits = self._match(data, copies, found)
        self._paid(data, copies, splits, found)
        self._inside(data, found)
        self._papers(data, found)
        order = {"certain": 0, "uncertain": 1}
        found.sort(key=lambda f: (order[f["confidence"]], -abs(Decimal(f["amount"])), f["type"], f["subject"]))
        bills = [{"invoice_id": b.id, "line": b.line, "paid": money(b.paid), "open": money(b.open), "copy_of_line": copies.get(b.line)} for b in data.bills]
        total = sum((abs(p["amount"]) for p in data.payments), Decimal(0))
        matched = sum((abs(Decimal(s["amount"])) for s in splits), Decimal(0))
        solution = {"as_of": data.as_of.isoformat(), "findings": found, "allocations": splits, "invoices": bills}
        metrics = {"findings": len(found), "certain": sum(f["confidence"] == "certain" for f in found), "payments_matched_value": _share(matched, total), "invoices": len(data.bills), "payments": len(data.payments)}
        return [Candidate(name="full reconciliation", solution=solution, metrics=metrics)]

    def _duplicate_invoices(self, data: Data, found: list) -> dict[int, int]:
        """Rows that repeat an earlier invoice: row line -> the earlier line."""
        copies: dict[int, int] = {}
        file = data.names["invoices"]
        ordered = [group for bills in by_company(data.bills).values() for group in [sorted(bills, key=lambda b: (b.date, b.line))]]
        for bills, n, late in ((bills, n, late) for bills in ordered for n, late in enumerate(bills)):
            for early in bills[:n]:
                if early.line in copies or not same_company(early.vendor, late.vendor):
                    continue
                proof = [evidence(file, b.line, c, v) for b in (early, late) for c, v in (("invoice_id", b.id), ("total", money(b.total)))]
                if squash(early.id) == squash(late.id):
                    certain = early.total == late.total
                    copies[late.line] = early.line
                    text = f"{late.id} from {late.vendor} is entered twice" + ("" if certain else f", for {money(early.total)} and {money(late.total)}")
                    found.append(_finding("duplicate_invoice", late.id, late.total, "certain" if certain else "uncertain", text, proof, other=early.id, line=late.line))
                    break
                near = (late.date - early.date).days <= data.params.duplicate_window_days
                # The next number for the same sum is an ordinary repeat order. A
                # number with one character added or two swapped is a typing slip.
                if near and early.total == late.total and _slip(squash(early.id), squash(late.id)):
                    text = f"{late.id} and {early.id} from {late.vendor} are for the same sum, {(late.date - early.date).days} days apart, with nearly the same number"
                    found.append(_finding("possible_duplicate_invoice", late.id, late.total, "uncertain", text, proof, other=early.id, line=late.line))
                    break
        return copies

    def _match(self, data: Data, copies: dict[int, int], found: list) -> list[dict[str, str]]:
        splits: list[dict[str, str]] = []
        real = [b for b in data.bills if b.line not in copies]
        by_number: dict[str, list[Bill]] = defaultdict(list)
        for b in real:
            by_number[squash(b.id)].append(b)

        def give(p: tables.Row, b: Bill, amount: Decimal, basis: str) -> None:
            b.paid += amount
            b.by.append(p["payment_id"])
            splits.append({"payment_id": p["payment_id"], "invoice_id": b.id, "line": str(b.line), "amount": money(amount), "basis": basis})

        of, waiting, unexplained, done = by_company(real), [], [], set()
        for p in sorted(data.payments, key=lambda p: (p["date"], p.line)):
            named = _named(p["reference"] or "", by_number, p["payee"])
            named = [b for b in named if same_company(b.vendor, p["payee"]) or b.open == p["amount"]]
            named = [b for b in named if not (p["currency"] and b.currency and p["currency"].upper() != b.currency)]
            # A mistyped number names the wrong invoice. When the sum does not fit
            # the one named and exactly fits another of that vendor, the sum wins.
            if named and sum((b.open for b in named), Decimal(0)) != p["amount"]:
                fits = [b for b in of.get(company(p["payee"])[:8], []) if same_company(b.vendor, p["payee"]) and b.open == p["amount"] and b.date <= p["date"] and b not in named]
                if fits:
                    first = min(fits, key=lambda b: (b.date, b.line))
                    give(p, first, p["amount"], "amount")
                    text = f"Payment {p['payment_id']} names {' and '.join(b.id for b in named)}, but its sum is exactly that of {first.id}, so it was matched there"
                    found.append(_finding("reference_mismatch", p["payment_id"], p["amount"], "uncertain", text, [evidence(data.names["payments"], p.line, "reference", p["reference"]), evidence(data.names["invoices"], first.line, "total", money(first.total))]))
                    continue
                # One number of several was mistyped: the rest of the sum is exactly one other open invoice.
                rest = p["amount"] - sum((b.open for b in named), Decimal(0))
                others = [b for b in of.get(company(p["payee"])[:8], []) if same_company(b.vendor, p["payee"]) and b.open == rest and b.date <= p["date"] and b not in named]
                if rest > 0 and len(others) == 1 and all(b.open > 0 for b in named):
                    for b in [*named, others[0]]:
                        give(p, b, b.open, "combination")
                    text = f"Payment {p['payment_id']} names {' and '.join(b.id for b in named)}, and the rest of its sum is exactly that of {others[0].id}, so it was matched to both"
                    found.append(_finding("reference_mismatch", p["payment_id"], p["amount"], "uncertain", text, [evidence(data.names["payments"], p.line, "reference", p["reference"]), evidence(data.names["invoices"], others[0].line, "total", money(others[0].total))]))
                    continue
            if not named:
                waiting.append(p)
            elif len(named) == 1:
                give(p, named[0], p["amount"], "reference")
            else:
                left = p["amount"]
                for b in named[:-1]:
                    part = max(Decimal(0), min(left, b.open))
                    left -= part
                    if part:
                        give(p, b, part, "reference")
                if left:
                    give(p, named[-1], left, "reference")

        for p in waiting:
            money_type = (p["currency"] or "").upper()
            theirs = of.get(company(p["payee"])[:8], [])
            mine = [b for b in theirs if same_company(b.vendor, p["payee"]) and b.open > 0 and b.date <= p["date"] and not (money_type and b.currency and money_type != b.currency)]
            mine.sort(key=lambda b: (b.date, b.line))
            exact = [b for b in mine if b.open == p["amount"]]
            quoted = [evidence(data.names["payments"], p.line, c, p.raw[c]) for c in ("payee", "amount")]
            if exact:
                # Equal sums to one vendor are settled oldest first.
                give(p, exact[0], p["amount"], "amount")
                continue
            sums = _combinations(mine, p["amount"])
            if len(sums) == 1:
                for b in sums[0]:
                    give(p, b, b.open, "combination")
                continue
            if len(sums) > 1:
                text = f"Payment {p['payment_id']} to {p['payee']} fits {len(sums)} different sets of open invoices"
                found.append(_finding("ambiguous_payment", p["payment_id"], p["amount"], "uncertain", text, quoted))
                continue
            other = [b for b in theirs if same_company(b.vendor, p["payee"]) and b.open == p["amount"] and money_type and b.currency and money_type != b.currency]
            if other:
                text = f"Payment {p['payment_id']} is in {money_type}, and invoice {other[0].id} for the same number is in {other[0].currency}"
                found.append(_finding("currency_mismatch", p["payment_id"], p["amount"], "certain", text, [*quoted, evidence(data.names["payments"], p.line, "currency", p.raw["currency"]), evidence(data.names["invoices"], other[0].line, "currency", other[0].currency)], other=other[0].id))
                continue
            unexplained.append(p)

        # Two payments that together settle one invoice, when only one invoice fits.
        for n, p in enumerate(unexplained):
            for q in unexplained[n + 1 :]:
                if p["payment_id"] in done or q["payment_id"] in done or not same_company(p["payee"], q["payee"]) or (q["date"] - p["date"]).days > 60:
                    continue
                fits = [b for b in of.get(company(p["payee"])[:8], []) if same_company(b.vendor, p["payee"]) and b.date <= p["date"] and b.open == p["amount"] + q["amount"]]
                if len(fits) == 1:
                    give(p, fits[0], p["amount"], "instalments")
                    give(q, fits[0], q["amount"], "instalments")
                    done |= {p["payment_id"], q["payment_id"]}

        for p in unexplained:
            if p["payment_id"] in done:
                continue
            theirs = of.get(company(p["payee"])[:8], [])
            quoted = [evidence(data.names["payments"], p.line, c, p.raw[c]) for c in ("payee", "amount")]
            repeat = next((b for b in reversed(theirs) if same_company(b.vendor, p["payee"]) and b.total == p["amount"] and b.by and 0 <= (p["date"] - b.date).days <= 120), None)
            if repeat and p["amount"] > 0:
                give(p, repeat, p["amount"], "amount")
                repeat.guessed = True
                continue
            short = [b for b in theirs if same_company(b.vendor, p["payee"]) and not b.paid and b.date <= p["date"] and b.total * Decimal("0.8") <= p["amount"] < b.total]
            if len(short) == 1 and short[0].due < data.as_of:
                short[0].guessed = True
                give(p, short[0], p["amount"], "part")
                continue
            if len(short) == 1:
                text = f"Payment {p['payment_id']} to {p['payee']} may be for invoice {short[0].id}, {money(short[0].total - p['amount'])} short"
                found.append(_finding("possible_short_payment", p["payment_id"], p["amount"], "uncertain", text, [*quoted, evidence(data.names["invoices"], short[0].line, "total", money(short[0].total))], other=short[0].id))
                continue
            # It may have settled several invoices at once, before someone paid one of them again.
            before = [b for b in theirs if same_company(b.vendor, p["payee"]) and b.total > 0 and 0 <= (p["date"] - b.date).days <= 120][-12:]
            sums = [pair for n in (2, 3) for pair in combinations(before, n) if sum(b.total for b in pair) == p["amount"]]
            if len(sums) == 1 and any(b.by for b in sums[0]):
                for b in sums[0]:
                    b.guessed = bool(b.by)
                    give(p, b, b.total, "combination")
                continue
            # A payment processor can hide the payee's name. The sum may still belong to exactly one invoice.
            alike = [b for b in real if b.open == p["amount"] > 0 and 0 <= (p["date"] - b.date).days <= 120 and not (p["currency"] and b.currency and p["currency"].upper() != b.currency)]
            if len(alike) == 1:
                b = alike[0]
                give(p, b, p["amount"], "amount")
                text = f"Payment {p['payment_id']} went to {p['payee']}, and its sum is exactly that of invoice {b.id} from {b.vendor}, so it was matched there. Check that the payee is right"
                found.append(_finding("payee_mismatch", p["payment_id"], p["amount"], "uncertain", text, [*quoted, evidence(data.names["invoices"], b.line, "vendor", b.vendor), evidence(data.names["invoices"], b.line, "total", money(b.total))], other=b.id))
            else:
                found.append(_finding("payment_without_invoice", p["payment_id"], p["amount"], "certain", f"Payment {p['payment_id']} to {p['payee']} matches no invoice", quoted))
        return splits

    def _paid(self, data: Data, copies: dict[int, int], splits: list, found: list) -> None:
        rows = {p["payment_id"]: p for p in data.payments}
        placed = {s["payment_id"] for s in splits}
        loose = [p for p in data.payments if p["payment_id"] not in placed]
        for b in data.bills:
            if b.line in copies:
                continue
            proof = [evidence(data.names["invoices"], b.line, "total", money(b.total))]
            proof += [evidence(data.names["payments"], rows[i].line, "amount", rows[i].raw["amount"]) for i in dict.fromkeys(b.by)]
            if b.open < 0 and b.guessed:
                # Of several payments for one invoice, the latest is the one to question.
                *before, last = sorted(dict.fromkeys(b.by), key=lambda i: (rows[i]["date"], rows[i].line))
                text = f"Payment {last} for invoice {b.id} may be a second one: by its sum, {' and '.join(before)} already covered it"
                found.append(_finding("possible_duplicate_payment", last, -b.open, "uncertain", text, proof, other=b.id))
            elif b.open < 0:
                whole = [i for i in b.by if rows[i]["amount"] == b.total]
                if len(whole) > 1:
                    text = f"Invoice {b.id} was paid in full {len(whole)} times, by {' and '.join(whole)}"
                    found.append(_finding("duplicate_payment", whole[-1], -b.open, "certain", text, proof, other=b.id))
                else:
                    found.append(_finding("overpaid_invoice", b.id, -b.open, "certain", f"Invoice {b.id} is for {money(b.total)} and {money(b.paid)} was paid", proof))
            elif b.open > 0 and b.due < data.as_of:
                late = (data.as_of - b.due).days
                # A payment nobody could place may be the one that settles this.
                stray = next((p for p in loose if p["amount"] == b.open or (same_company(b.vendor, p["payee"]) and p["date"] >= b.date)), None)
                sure, unless = ("uncertain", f", unless payment {stray['payment_id']} is for it") if stray else ("certain", "")
                if stray:
                    proof.append(evidence(data.names["payments"], stray.line, "amount", stray.raw["amount"]))
                if b.guessed:
                    text = f"Invoice {b.id} still has {money(b.open)} open, {late} days after it was due, if payment {b.by[-1]}, which does not name it, was meant for it"
                    found.append(_finding("partly_paid_invoice", b.id, b.open, "uncertain", text, proof))
                elif b.paid:
                    found.append(_finding("partly_paid_invoice", b.id, b.open, sure, f"Invoice {b.id} still has {money(b.open)} open, {late} days after it was due{unless}", proof))
                else:
                    found.append(_finding("unpaid_invoice", b.id, b.open, sure, f"Invoice {b.id} from {b.vendor} is unpaid {late} days after it was due{unless}", proof))

    def _inside(self, data: Data, found: list) -> None:
        """Each invoice against its own lines, the contract and the deliveries."""
        got: dict[tuple[str, str], tuple[Decimal, list]] = {}
        for r in data.receipts:
            key = (r["invoice_id"], r["item"].lower())
            sofar, proof = got.get(key, (Decimal(0), []))
            got[key] = (sofar + r["quantity"], [*proof, evidence(data.names["receipts"], r.line, "quantity", r.raw["quantity"])])
        received = {r["invoice_id"] for r in data.receipts}
        seen = set()
        for b in data.bills:
            rows = data.lines.get(b.id, [])
            if not rows or b.id in seen:
                continue
            seen.add(b.id)
            file = data.names["lines"]
            total = sum((r["amount"] for r in rows), Decimal(0))
            if total != b.total:
                text = f"The lines of invoice {b.id} add up to {money(total)}, and it charges {money(b.total)}"
                found.append(_finding("total_error", b.id, b.total - total, "certain", text, [evidence(data.names["invoices"], b.line, "total", money(b.total)), *(evidence(file, r.line, "amount", r.raw["amount"]) for r in rows)]))
            for r in rows:
                quantity, price = r["quantity"], r["unit_price"]
                quoted = [evidence(file, r.line, c, r.raw[c]) for c in ("quantity", "unit_price", "amount") if r.raw.get(c)]
                if quantity is not None and price is not None:
                    right = (quantity * price).quantize(CENT, ROUND_HALF_UP)
                    if right != r["amount"]:
                        text = f"On invoice {b.id}, {quantity} × {price} of {r['item']} is {money(right)}, and the line says {money(r['amount'])}"
                        found.append(_finding("line_error", b.id, r["amount"] - right, "certain", text, quoted, item=r["item"]))
                if quantity is None or EXTRAS.match(r["item"]):
                    continue
                if price is not None:
                    agreed = [c for c in data.contracts if same_company(c["vendor"], b.vendor) and c["item"].lower() == r["item"].lower()]
                    valid = [c for c in agreed if (not c["valid_from"] or c["valid_from"] <= b.date) and (not c["valid_to"] or b.date <= c["valid_to"])]
                    if valid and price > min(c["unit_price"] for c in valid):
                        best = min(valid, key=lambda c: c["unit_price"])
                        text = f"Invoice {b.id} charges {price} for {r['item']}, and the contract says {best['unit_price']}"
                        found.append(_finding("price_above_contract", b.id, ((price - best["unit_price"]) * quantity).quantize(CENT, ROUND_HALF_UP), "certain", text, [*quoted, evidence(data.names["contracts"], best.line, "unit_price", best.raw["unit_price"])], item=r["item"]))
                    elif agreed and not valid:
                        text = f"Invoice {b.id} is dated {b.date}, outside the contract for {r['item']}"
                        found.append(_finding("outside_contract", b.id, r["amount"], "uncertain", text, [*quoted, evidence(data.names["contracts"], agreed[0].line, "unit_price", agreed[0].raw["unit_price"])], item=r["item"]))
                if b.id in received:
                    count, proof = got.get((b.id, r["item"].lower()), (Decimal(0), []))
                    if count < quantity:
                        worth = ((quantity - count) * (price or 0)).quantize(CENT, ROUND_HALF_UP)
                        found.append(_finding("billed_not_received", b.id, worth, "certain", f"Invoice {b.id} bills {quantity} of {r['item']}, and {count} were received", [*quoted, *proof], item=r["item"]))

    def _papers(self, data: Data, found: list) -> None:
        """The invoices themselves against what was entered from them."""
        entered: dict[str, Bill] = {}
        for b in data.bills:
            entered.setdefault(squash(b.id), b)
        for name in data.unread:
            found.append(_finding("unreadable_document", name, Decimal(0), "uncertain", f"{name} is not a kind of file this solver reads", []))
        for d in data.papers:
            # Recognition can misread a digit, so what a scan says is for a person to confirm.
            sure, scan = ("uncertain", ", read from a scan") if d.scanned else ("certain", "")
            number, total = d.fields.get("invoice_id"), d.fields.get("total")
            if not number or not total:
                absent = " or ".join(n for n, f in (("invoice number", number), ("total", total)) if not f)
                found.append(_finding("unreadable_document", d.file, Decimal(0), "uncertain", f"No {absent} could be read in {d.file}", []))
                continue
            quoted = [evidence(d.file, f.line, n, f.quote) for n, f in (("invoice_id", number), ("total", total))]
            try:
                amount = tables.decimal(total.value.split()[-1] if " " in total.value else total.value)
            except ValueError:
                found.append(_finding("unreadable_document", d.file, Decimal(0), "uncertain", f"The total in {d.file} is not a number", quoted))
                continue
            b = entered.get(squash(number.value))
            if b is None:
                found.append(_finding("document_not_entered", d.file, amount, sure, f"{d.file}{scan}, is invoice {number.value}, which is not in the register" if scan else f"{d.file} is invoice {number.value}, which is not in the register", quoted, other=number.value))
            elif b.total != amount:
                text = f"{d.file}{scan}{',' if scan else ''} says {money(amount)}, and invoice {b.id} was entered as {money(b.total)}"
                found.append(_finding("entered_wrong", b.id, b.total - amount, sure, text, [*quoted, evidence(data.names["invoices"], b.line, "total", money(b.total))], other=d.file))

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution, params.payment_terms_days)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        found, m = best.solution["findings"], best.metrics
        kinds = Counter(f["type"].replace("_", " ") for f in found)
        most = ", ".join(f"{n} {k}" for k, n in kinds.most_common(6)) or "none"
        summary = f"{len(data.bills)} invoices and {len(data.payments)} payments up to {data.as_of}. {m['payments_matched_value']:.1%} of the money paid is matched to invoices; an exact lookup matches {baseline.metrics['payments_matched_value']:.1%}. {len(found)} findings{', among them' if len(kinds) > 6 else ''}: {most}."
        out = [Finding(status="verified" if f["confidence"] == "certain" else "uncertain", text=f["text"] + ".") for f in found]
        if data.params.as_of is None:
            out.append(Finding(status="assumption", text=f"Overdue is judged on {data.as_of}, the date of the last payment."))
        guessed = sum(1 for s in best.solution["allocations"] if s["basis"] != "reference")
        if guessed:
            out.append(Finding(status="uncertain", text=f"{guessed} allocations rest on the payee and the amount, because the payment named no invoice."))
        return summary, out


def _share(part: Decimal, whole: Decimal) -> float:
    return round(float(part / whole), 4) if whole else 1.0


def _finding(kind: str, subject: str, amount: Decimal, confidence: str, text: str, proof: list, **more: Any) -> dict[str, Any]:
    return {"type": kind, "subject": subject, "amount": money(amount), "confidence": confidence, "text": text, "evidence": proof, **more}


def _slip(one: str, two: str) -> bool:
    """One is the other with a character added or two neighbours swapped."""
    if abs(len(one) - len(two)) == 1:
        long, short = sorted((one, two), key=len, reverse=True)
        return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))
    if len(one) == len(two):
        apart = [i for i in range(len(one)) if one[i] != two[i]]
        return len(apart) == 2 and apart[1] == apart[0] + 1 and one[apart[0]] == two[apart[1]] and one[apart[1]] == two[apart[0]]
    return False


def _named(reference: str, by_number: dict[str, list[Bill]], payee: str) -> list[Bill]:
    """The invoices a payment reference names. The number may be split by
    spaces or dashes, so neighbouring words are tried together too."""
    words = [w for w in re.split(r"[\s,;/+&]+", reference) if w]
    out: list[Bill] = []
    at = 0
    while at < len(words):
        for size in (3, 2, 1):
            key = squash("".join(words[at : at + size]))
            # A bare short number is too likely to be something else.
            hits = by_number.get(key, []) if len(key) >= 4 else []
            hits = [b for b in hits if same_company(b.vendor, payee)] or (hits if len(hits) == 1 else [])
            if hits and len(words[at : at + size]) == size:
                out += [hits[0]] if hits[0] not in out else []
                at += size - 1
                break
        at += 1
    return out


def _combinations(bills: list[Bill], amount: Decimal) -> list[list[Bill]]:
    """Sets of two or more open invoices that add up to `amount` exactly. Stops at two."""
    if amount <= 0 or len(bills) > MAX_OPEN:
        return []
    out: list[list[Bill]] = []
    rest = [sum((b.open for b in bills[i:]), Decimal(0)) for i in range(len(bills) + 1)]

    def search(at: int, left: Decimal, taken: list[Bill]) -> None:
        if left == 0 and len(taken) > 1:
            out.append(taken)
        if len(out) > 1 or left <= 0 or at == len(bills) or len(taken) == MAX_COMBINED or rest[at] < left:
            return
        search(at + 1, left - bills[at].open, [*taken, bills[at]])
        search(at + 1, left, taken)

    search(0, amount, [])
    return out
