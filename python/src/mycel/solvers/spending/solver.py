from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from decimal import Decimal
from math import comb
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from . import model
from .check import check

MAX_ROWS, SHOWN = 500_000, 2000
WORDS = {
    "over_cost": "Projects over their planned cost", "late": "Projects that are late", "contracts_over_project": "Projects with contracts for more than they say they cost",
    "split": "Groups of purchases that stay under the tender limit one by one and pass it together", "repeated": "Contracts that look like repeats", "one_bid": "Contracts with a single bid", "one_supplier": "Buyers that spend most of their money with one supplier",
}


class Params(Strict):
    tender_limit: float | None = Field(None, gt=0, description="The amount from which a public tender is required")
    split_days: int = Field(30, ge=0, le=366, description="Purchases this many days apart are looked at together")
    over_percent: float = Field(10, ge=0, le=1000, description="How far over plan a cost has to be")
    late_days: int = Field(30, ge=0, le=3660, description="How late a project has to be")
    supplier_share: float = Field(50, gt=0, le=100, description="The percentage of a buyer's money with one supplier that is worth a question")
    today: str = Field("", description="The date the files are from, like 2025-03-31. Left out, the latest date in them")


class Data:
    def __init__(self, problem: Problem, params: Params):
        files = problem.datasets
        self.rows = tables.read(files["contracts"], {"contract": tables.text, "supplier": tables.text, "amount": tables.decimal}, {"buyer": tables.text, "date": tables.date, "project": tables.text, "bids": tables.whole, "description": tables.text})
        self.plans = tables.read(files["projects"], {"project": tables.text, "planned_cost": tables.decimal}, {"owner": tables.text, "actual_cost": tables.decimal, "planned_end": tables.date, "actual_end": tables.date}) if "projects" in files else []
        if len(self.rows) + len(self.plans) > MAX_ROWS:
            raise TooLarge(f"There are {len(self.rows) + len(self.plans):,} rows, and this solver takes {MAX_ROWS:,}. Send a year at a time.")
        if len({model.same(p["project"]) for p in self.plans}) != len(self.plans):
            raise NeedsInput("A project is listed twice in projects. Each needs one row and its own name.")
        dates = [r["date"] for r in self.rows if r["date"]] + [d for p in self.plans for d in (p["actual_end"],) if d]
        try:
            today = dt.date.fromisoformat(params.today) if params.today else max(dates, default=None)
        except ValueError:
            raise NeedsInput(f"today: {params.today!r} is not a date like 2025-03-31.") from None
        if today is None and any(p["planned_end"] for p in self.plans):
            raise NeedsInput("Give `today`, the date the files are from, to tell which projects are late.")
        self.guessed = not params.today
        self.rules = model.Rules(
            Decimal(str(params.tender_limit)) if params.tender_limit else None, params.split_days, Decimal(str(params.over_percent)) / 100, params.late_days, Decimal(str(params.supplier_share)) / 100, today or dt.date.min,
        )


class SpendingReview(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, found: list[model.Question]) -> Candidate:
        kinds, total = Counter(q.kind for q in found), sum((r["amount"] for r in data.rows), Decimal(0))
        buyers: dict[str, list[Any]] = defaultdict(lambda: ["", 0, Decimal(0)])
        for r in data.rows:
            b = buyers[model.same(r["buyer"])]
            b[0], b[1], b[2] = b[0] or r["buyer"] or "", b[1] + 1, b[2] + r["amount"]
        # A contract named by several findings counts once.
        asked = {line for q in found for line in q.contracts}
        amount = sum((r["amount"] for r in data.rows if r.line in asked), Decimal(0))
        planned, spent = sum((p["planned_cost"] for p in data.plans if p["actual_cost"] is not None), Decimal(0)), sum((p["actual_cost"] or Decimal(0) for p in data.plans), Decimal(0))
        solution = {
            "questions": [{"kind": q.kind, "who": q.who, "amount": float(q.amount), "detail": q.detail, "contract_lines": q.contracts, "project_lines": q.projects} for q in found[:SHOWN]],
            "counts": dict(kinds), "around_limit": model.around(data.rows, data.rules.tender_limit), "today": data.rules.today.isoformat(),
            "buyers": [{"buyer": n, "contracts": c, "amount": float(a)} for n, c, a in sorted(buyers.values(), key=lambda b: -b[2])[:50] if n],
            "totals": {"amount": float(total), "in_question": float(amount), "planned": float(planned), "actual": float(spent)},
        }
        metrics = {"questions": len(found), "amount_in_question": float(amount), "contracts": len(data.rows), "projects": len(data.plans), "total_amount": float(total)}
        return Candidate(name=name, solution=solution, metrics=metrics)

    def baseline(self, data: Data) -> Candidate:
        """The usual look: which projects cost more than planned."""
        return self._candidate(data, "projects over budget only", [q for q in model.projects(data.plans, [], data.rules) if q.kind == "over_cost"])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "every rule", model.review(data.rows, data.plans, data.rules))]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, findings = best.solution, best.metrics, []
        for kind, words in WORDS.items():
            if n := s["counts"].get(kind):
                first = next((q for q in s["questions"] if q["kind"] == kind), None)
                findings.append(Finding(status="verified", text=f"{words}: {n}." + (f" The largest: {first['who']}, {first['detail']}." if first else "")))
        t = s["totals"]
        if t["planned"]:
            findings.append(Finding(status="verified", text=f"Projects with a known cost took {t['actual']:,.0f}, and {t['planned']:,.0f} was planned."))
        if s["around_limit"]:
            below, above = s["around_limit"]
            n = below + above
            chance = sum(comb(n, k) for k in range(below, n + 1)) / 2**n if 0 < n <= 1000 else 1.0
            if chance < 0.01:
                findings.append(Finding(status="estimate", text=f"{below} purchases lie just below the tender limit and {above} just above. If the limit made no difference, a gap like that would come up in {'fewer than 0.1%' if chance < 0.001 else format(chance, '.1%')} of cases."))
        if data.guessed and data.plans:
            findings.append(Finding(status="assumption", text=f"The files are from {s['today']}, the latest date in them."))
        findings.append(Finding(status="uncertain", text="Each of these is a question to ask. Ordinary reasons can explain all of them, and none shows that anyone did something wrong."))
        if not m["questions"]:
            return f"None of the rules found anything to ask about in {m['contracts']:,} contracts.", findings
        return f"{m['questions']} things deserve a question, and they touch {m['amount_in_question']:,.0f} of {m['total_amount']:,.0f} in contracts.", findings
