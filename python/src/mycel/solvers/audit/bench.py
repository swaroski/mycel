from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.bench import solve_twice
from mycel.core import Problem

ABOUT = "invented ledgers of 400 invoices with planted errors, some of a kind the solver has no rule for. They measure matching and arithmetic, not how messy real books are."
VENDORS = ["Northwind Paper Ltd", "Halden Logistics GmbH", "Brightwater Cleaning Inc", "Castor & Vale LLP", "Ostrava Metals Co", "Pinecrest Catering", "Quill Office Supply Inc", "Redfern Electrical Ltd", "Solano Packaging", "Tamarind Software Inc", "Umber Print House", "Verity Legal Services", "Westgate Facilities Ltd", "Yarrow Medical Supply", "Zephyr Couriers"]
ITEMS = ["paper A4", "pallet", "cleaning hour", "steel bracket", "lunch tray", "toner", "cable drum", "carton", "licence seat", "brochure"]
# One question to a person covers the certain and the uncertain form of the same thing.
SAME = {"possible_duplicate_invoice": "duplicate_invoice", "possible_duplicate_payment": "duplicate_payment", "overpaid_invoice": "duplicate_payment", "possible_short_payment": "partly_paid_invoice"}


def cases(quick: bool) -> list[str]:
    # 1 to 10 were looked at while the matching rules were written, these were not.
    return [f"ledger-{n}" for n in range(101, 104 if quick else 121)]


def ledger(folder: Path, seed: int, size: int = 400) -> set[tuple[str, str]]:
    """Writes the files and returns the planted errors as (type, subject)."""
    r = random.Random(seed)
    truth: set[tuple[str, str]] = set()
    bills, lines, payments, receipts = [], [], [], []
    prices = {(v, i): r.randint(150, 9000) for v in VENDORS for i in ITEMS}
    start, number, end = dt.date(2025, 1, 6), 1000, dt.date(2025, 12, 31)
    cents = lambda c: f"{c / 100:.2f}"  # noqa: E731

    def pay(bill_ids: list[str], vendor: str, amount: int, day: dt.date) -> str:
        pid = f"P{len(payments) + 1:05d}"
        style, joined = r.random(), " ".join(bill_ids)
        if style < 0.6:
            reference = joined
        elif style < 0.75:
            reference = joined.replace("INV-0", "INV ").lower()
        elif style < 0.78:  # a mistyped digit: it names nothing, or the wrong invoice
            at = r.randrange(len(joined) - 3, len(joined))
            reference = joined[:at] + str(r.randrange(10)) + joined[at + 1 :]
        else:
            reference = r.choice(["", "payment", "thank you", "monthly"])
        payee = vendor.upper()[:18] if r.random() < 0.5 else vendor
        if r.random() < 0.01:
            payee = f"PAYFLOW {r.randint(100, 999)}"  # paid through a processor that hides the name
        payments.append([pid, day, payee, cents(amount), reference])
        return pid

    waiting: dict[str, tuple[str, int, dt.date]] = {}
    for _ in range(size):
        number += r.randint(1, 3)
        i, vendor = f"INV-0{number}", r.choice(VENDORS)
        day = start + dt.timedelta(r.randrange(330))
        rows, total = [], 0
        for item in r.sample(ITEMS, r.randint(1, 4)):
            quantity, price = r.randint(1, 40), prices[vendor, item]
            if r.random() < 0.012:
                price += max(1, price // r.randint(5, 20))
                truth.add(("price_above_contract", i))
            amount = quantity * price
            if r.random() < 0.01:
                amount += r.choice([-900, 900, 1800])
                truth.add(("line_error", i))
            total += amount
            rows.append([i, item, quantity, cents(price), cents(amount)])
            got = quantity
            if r.random() < 0.012:
                got -= r.randint(1, quantity)
                truth.add(("billed_not_received", i))
            receipts.append([i, item, got])
        if r.random() < 0.015:
            total += r.choice([-1000, 1000, 9000])
            truth.add(("total_error", i))
        if total <= 0:
            total = 100
        lines += rows
        due = day + dt.timedelta(30)
        bills.append([i, vendor, day, due, cents(total)])
        fate, on = r.random(), day + dt.timedelta(r.randint(10, 29))
        if fate < 0.03:
            if due < end:
                truth.add(("unpaid_invoice", i))
        elif fate < 0.05:
            pay([i], vendor, total - max(1, total // 10), on)
            if due < end:
                truth.add(("partly_paid_invoice", i))
        elif fate < 0.08:
            pay([i], vendor, total // 2, on)
            pay([i], vendor, total - total // 2, on + dt.timedelta(9))
        elif fate < 0.16 and vendor in waiting:  # two invoices settled together
            other, amount, their_day = waiting.pop(vendor)
            pay([other, i], vendor, amount + total, max(on, their_day))
        elif fate < 0.22 and vendor not in waiting:
            waiting[vendor] = (i, total, on)
        else:
            pay([i], vendor, total, on)
            if r.random() < 0.02:
                truth.add(("duplicate_payment", pay([i], vendor, total, on + dt.timedelta(r.randint(1, 20)))))
        if r.random() < 0.015:  # entered again, the number written differently
            again = r.choice([i, i.replace("-", ""), i.replace("INV-0", "INV ")])
            bills.append([again, vendor, day + dt.timedelta(r.randint(0, 5)), due, cents(total)])
            truth.add(("duplicate_invoice", again))
    for vendor, (i, amount, on) in waiting.items():
        pay([i], vendor, amount, on)
    for _ in range(4):
        truth.add(("payment_without_invoice", pay(["REF"], r.choice(["Calder Holdings", "J Marlow", "Sunrise Travel"]), r.randint(5000, 90000), start + dt.timedelta(r.randrange(340)))))
    payments.append(["P99999", end, "City Water", "12.00", "meter"])
    truth.add(("payment_without_invoice", "P99999"))
    contracts = [[v, i, cents(p)] for (v, i), p in prices.items()]
    for name, head, rows in (
        ("invoices", "invoice_id,vendor,date,due_date,total", bills), ("payments", "payment_id,date,payee,amount,reference", payments),
        ("lines", "invoice_id,item,quantity,unit_price,amount", lines), ("receipts", "invoice_id,item,quantity", receipts), ("contracts", "vendor,item,unit_price", contracts),
    ):
        with (folder / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([head.split(","), *rows])
    return truth


def score(found: list[dict], truth: set[tuple[str, str]]) -> tuple[float, float]:
    """Precision and recall. An overpayment may be named by its payment or its invoice."""
    named = [{(SAME.get(f["type"], f["type"]), s) for s in (f["subject"], f.get("other")) if s} for f in found]
    right = sum(bool(n & truth) for n in named)
    seen = set().union(*named) if named else set()
    return right / max(1, len(named)), len(truth & seen) / max(1, len(truth))


def run(case: str) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        truth = ledger(Path(folder), int(case.split("-")[1]))
        problem = Problem(datasets={n: f"{folder}/{n}.csv" for n in ("invoices", "payments", "lines", "receipts", "contracts")}, parameters={"as_of": "2025-12-31"})
        began = time.perf_counter()
        result, same = solve_twice("document-audit", problem)
        seconds = (time.perf_counter() - began) / 2
        from mycel.core import Solver

        solver = Solver.load("document-audit")
        simple = solver.baseline(solver.prepare(problem, solver.params(problem)))
    precision, recall = score(result.solution["findings"], truth)
    b_precision, b_recall = score(simple.solution["findings"], truth)
    return {
        "status": result.status, "planted": len(truth), "precision": round(precision, 3), "recall": round(recall, 3),
        "lookup_precision": round(b_precision, 3), "lookup_recall": round(b_recall, 3),
        "matched_value": result.metrics["payments_matched_value"], "reproduced": same, "seconds": round(seconds, 2),
    }


def summary(rows: list[dict]) -> dict:
    mean = lambda key: round(sum(r[key] for r in rows) / len(rows), 3)  # noqa: E731
    return {**{k: mean(k) for k in ("precision", "recall", "lookup_precision", "lookup_recall")}, "passed_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}", "reproduced": all(r["reproduced"] for r in rows)}
