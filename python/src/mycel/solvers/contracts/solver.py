from __future__ import annotations

import calendar
import datetime as dt
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MAX_ROWS = 100_000


class Params(Strict):
    today: dt.date | None = Field(None, description="The day to look from. The real one when it is not given")
    days_ahead: int = Field(60, ge=1, le=730, description="How many days ahead a date is reported")
    grace_days: int = Field(45, ge=0, le=365, description="Payments up to this many days after the end still belong to the contract")


def months_on(day: dt.date, months: int) -> dt.date:
    """The same day some months later, or the last day of a shorter month."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return dt.date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def term(raw: str) -> int:
    value = tables.whole(raw)
    if not 0 <= value <= 600:
        raise ValueError("has to be from 0 to 600")
    return value


def days(raw: str) -> int:
    value = tables.whole(raw)
    if not 0 <= value <= 1095:
        raise ValueError("has to be from 0 to 1095")
    return value


class Data:
    def __init__(self, problem: Problem, params: Params):
        text, date, files = tables.text, tables.date, problem.datasets
        self.params, self.on = params, params.today or dt.date.today()
        self.contracts = tables.read(files["contracts"], {"contract": text, "party": text, "end": date}, {"start": date, "renews_months": term, "notice_days": days, "value": tables.decimal, "covers": text, "document": text})
        self.has_documents = "document" in self.contracts[0].raw
        self.payments = tables.read(files["payments"], {"date": date, "party": text, "amount": tables.decimal}, {"contract": text}) if "payments" in files else []
        if (n := len(self.contracts) + len(self.payments)) > MAX_ROWS:
            raise TooLarge(f"There are {n:,} rows, and this solver takes {MAX_ROWS:,}.")
        ask, seen = [], set()
        for c in self.contracts:
            if c["contract"] in seen:
                ask.append(f"contracts line {c.line}: {c['contract']} is there twice. Keep the row that is in force.")
            seen.add(c["contract"])
            if c["start"] and c["start"] > c["end"]:
                ask.append(f"contracts line {c.line}: {c['contract']} ends before it starts.")
            if c["renews_months"] and c["notice_days"] is None:
                ask.append(f"contracts line {c.line}: {c['contract']} renews. How many days before its end does notice have to arrive?")
            if c["value"] is not None and c["value"] < 0:
                ask.append(f"contracts line {c.line}: the value of {c['contract']} is negative.")
        ask += [f"payments line {p.line}: no contract is called {p['contract']}." for p in self.payments if p["contract"] and p["contract"] not in seen]
        if ask:
            raise NeedsInput(ask[:5])


class ContractCalendar(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, notices: bool) -> Candidate:
        on, ahead = data.on, data.on + dt.timedelta(data.params.days_ahead)
        out: dict[str, Any] = {k: [] for k in ("notice", "missed", "ending", "paid_after", "doubled", "no_document")}
        running, ended = [], {}
        for c in data.contracts:
            who, step, end = {"contract": c["contract"], "party": c["party"]}, c["renews_months"] or 0, c["end"]
            k = 0
            while step and end < on:
                k += 1
                end = months_on(c["end"], k * step)
            if end < on:
                ended[c["contract"]] = end
                continue
            if c["start"] is None or c["start"] <= on:
                running.append(c)
            if step and notices:
                by, until = end - dt.timedelta(c["notice_days"]), months_on(c["end"], (k + 1) * step)
                row = {**who, "notice_by": str(by), "renews_on": str(end), "renews_until": str(until), "cost": round(float(c["value"] * step / 12), 2) if c["value"] is not None else None}
                if on <= by <= ahead:
                    out["notice"].append({**row, "days_left": (by - on).days})
                elif by < on:
                    out["missed"].append({**row, "next_notice_by": str(until - dt.timedelta(c["notice_days"]))})
            elif end <= ahead:
                out["ending"].append({**who, "ends": str(end), "days_left": (end - on).days, "value": float(c["value"]) if c["value"] is not None else None})
        # A payment without a contract belongs to its party's contract that ended last, unless one of them still ran.
        of, last_end = defaultdict(list), {}
        for c in data.contracts:
            of[c["party"].casefold()].append(c["contract"])
        for party, names in of.items():
            if all(n in ended for n in names):
                last_end[party] = max(names, key=lambda n: (ended[n], n))
        after: dict[str, list[Any]] = defaultdict(list)
        for p in data.payments:
            n = p["contract"] or last_end.get(p["party"].casefold())
            if n in ended and p["date"] > ended[n] + dt.timedelta(data.params.grace_days):
                after[n].append(p)
        party = {c["contract"]: c["party"] for c in data.contracts}
        for n, paid in after.items():
            total = sum((p["amount"] for p in paid), Decimal(0))
            if total > 0:
                out["paid_after"].append({"contract": n, "party": party[n], "ended": str(ended[n]), "payments": len(paid), "amount": float(total), "last": str(max(p["date"] for p in paid))})
        for a, b in combinations(sorted((c for c in running if c["covers"]), key=lambda c: (c["covers"].casefold(), -(c["value"] or 0), c["contract"])), 2):
            if a["covers"].casefold() == b["covers"].casefold() and a["party"].casefold() != b["party"].casefold():
                values = [x["value"] for x in (a, b) if x["value"] is not None]
                out["doubled"].append({"covers": a["covers"], "contract": a["contract"], "party": a["party"], "other": b["contract"], "other_party": b["party"], "cheaper": float(min(values)) if len(values) == 2 else None})
        if data.has_documents:
            out["no_document"] = [{"contract": c["contract"], "party": c["party"]} for c in running if not c["document"]]
        for key, by in (("notice", "notice_by"), ("missed", "renews_on"), ("ending", "ends")):
            out[key].sort(key=lambda r: (r[by], r["contract"]))
        out["paid_after"].sort(key=lambda r: (-r["amount"], r["contract"]))
        metrics = {"notice_due": len(out["notice"]), "notice_missed": len(out["missed"]), "ending": len(out["ending"]), "paid_after": round(sum(p["amount"] for p in out["paid_after"]), 2), "doubled": len(out["doubled"]), "no_document": len(out["no_document"]), "contracts": len(data.contracts)}
        return Candidate(name=name, solution={"on": str(on), **out}, metrics=metrics)

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "the end dates", False)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "notice dates of the running term", True)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(mode="json"), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, out = best.solution, best.metrics, []
        for r in s["notice"][:6]:
            cost = f", and the next term costs {r['cost']:,.2f}" if r["cost"] else ""
            out.append(Finding(status="verified", text=f"{r['contract']} with {r['party']}: notice has to arrive by {r['notice_by']}, in {r['days_left']} days. Otherwise it goes on until {r['renews_until']}{cost}."))
        for r in s["paid_after"][:3]:
            out.append(Finding(status="verified", text=f"{r['contract']} ended on {r['ended']}, and {r['amount']:,.2f} was paid to {r['party']} after that."))
        for r in s["doubled"][:3]:
            out.append(Finding(status="uncertain", text=f"{r['covers']} is covered by {r['party']} and by {r['other_party']}. Ask whether both are needed."))
        if s["missed"]:
            out.append(Finding(status="verified", text=f"The last day to give notice has passed for {', '.join(r['contract'] for r in s['missed'][:5])}{' and others' if len(s['missed']) > 5 else ''}."))
        out.append(Finding(status="uncertain", text="The dates follow from your table. What the contract text means is for a lawyer to say."))
        return f"{m['notice_due']} of {m['contracts']} contracts {'needs' if m['notice_due'] == 1 else 'need'} a decision on notice by {data.on + dt.timedelta(data.params.days_ahead)}, seen from {data.on}. {m['ending']} {'ends' if m['ending'] == 1 else 'end'} without renewing.", out
