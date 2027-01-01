from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented books of 400 payments with known gaps: lost receipts, wrong sales tax and returns that differ. Equal amounts on near days are common on purpose. No company's real books were used."
PAYEES = ("Blue Cafe", "Print Works", "City Taxi", "Cloud Nine Hosting", "Paper Shop", "Rail Tickets", "Desk Rental", "Phone Line", "Parcel Post", "Stock Photos")
KINDS = {"tidy": 0.03, "untidy": 0.2, "subscriptions": 0.1}


def books(kind: str, seed: int, n: int = 400) -> tuple[dict[str, list[tuple]], dict[str, set[str]]]:
    r, lost = random.Random(f"{kind} {seed}"), KINDS[kind]
    start, truth = dt.date(2026, 1, 1), {"missing": set(), "tax_errors": set(), "periods": set()}
    paid, slips = [("transaction_id", "date", "payee", "amount")], [("receipt_id", "date", "payee", "total", "tax")]
    for i in range(n):
        payee, day = r.choice(PAYEES), start + dt.timedelta(r.randrange(180))
        # Subscriptions cost the same each time, so that many receipts fit many payments.
        amount = r.choice((4.5, 9.0, 12.0, 29.0)) if kind == "subscriptions" or r.random() < 0.2 else round(r.uniform(5, 900), 2)
        paid.append((f"T{i:04}", day, f"{payee.upper()} {r.randrange(100, 999)}", f"{amount:.2f}"))
        if r.random() < lost:
            truth["missing"].add(f"T{i:04}")
        else:
            slips.append((f"R{i:04}", day - dt.timedelta(r.randrange(6)), payee, f"{amount:.2f}", f"{amount / 6:.2f}"))
    sales = [("sale_id", "date", "net", "tax", "rate")]
    due = [0.0, 0.0]
    for i in range(300):
        day, net = start + dt.timedelta(r.randrange(181)), round(r.uniform(20, 2000), 2)
        tax = round(net * 0.2 + 1e-9, 2)
        if r.random() < 0.03:
            tax = round(net * r.choice((0.05, 0.175, 0)), 2)
            truth["tax_errors"].add(f"S{i:04}")
        due[day.month > 3] += tax
        sales.append((f"S{i:04}", day, f"{net:.2f}", f"{tax:.2f}", 20))
    filed = [("from", "to", "tax_due")]
    for q, (a, b) in enumerate((("2026-01-01", "2026-03-31"), ("2026-04-01", "2026-06-30"))):
        off = r.choice((0, 0, r.uniform(20, 400)))
        if off:
            truth["periods"].add(a)
        filed.append((a, b, f"{due[q] - off:.2f}"))
    r.shuffle(body := slips[1:])
    return {"transactions": paid, "receipts": [slips[0], *body], "sales": sales, "returns": filed}, truth


def write(folder: Path, files: dict[str, list[tuple]]) -> dict[str, str]:
    for name, rows in files.items():
        with (folder / f"{name}.csv").open("w", newline="") as f:
            csv.writer(f).writerows(rows)
    return {name: str(folder / f"{name}.csv") for name in files}


def cases(quick: bool) -> list[str]:
    return ["tidy"] if quick else list(KINDS)


def run(case: str) -> dict:
    began, solver, n = time.perf_counter(), Solver.load("tax-records"), 20
    got = {"books": n, "pass_every_check": 0, "receipts_lost": 0, "called_missing": 0, "first_fit_called_missing": 0, "tax_errors": 0, "tax_errors_found": 0, "returns_wrong": 0, "returns_found": 0, "false_finds": 0}
    for seed in range(n):
        files, truth = books(case, seed)
        with tempfile.TemporaryDirectory() as folder:
            told = solver.solve(Problem(datasets=write(Path(folder), files)))
        s = told.solution
        found, periods = {e["sale"] for e in s["tax_errors"]}, {p["from"] for p in s["periods"]}
        got["pass_every_check"] += told.status == "solved"
        got["receipts_lost"] += len(truth["missing"])
        got["called_missing"] += len(s["missing"])
        got["first_fit_called_missing"] += told.baseline["missing"]
        got["tax_errors"] += len(truth["tax_errors"])
        got["tax_errors_found"] += len(found & truth["tax_errors"])
        got["returns_wrong"] += len(truth["periods"])
        got["returns_found"] += len(periods & truth["periods"])
        got["false_finds"] += len(found - truth["tax_errors"]) + len(periods - truth["periods"])
    return {**got, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    return {
        "books_that_pass_every_check": f"{total('pass_every_check')} of {total('books')}", "receipts_really_lost": total("receipts_lost"), "payments_called_missing": total("called_missing"), "first_fit_calls_missing": total("first_fit_called_missing"),
        "tax_errors_found": f"{total('tax_errors_found')} of {total('tax_errors')}", "wrong_returns_found": f"{total('returns_found')} of {total('returns_wrong')}", "false_finds": total("false_finds"),
    }
