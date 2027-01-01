from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented lists of 60 contracts, seen from a known day. The day for notice was fixed first and the contract written around it, so the right answer is known. No real contracts were used."
ON = dt.date(2026, 12, 10)


def back(day: dt.date, months: int) -> dt.date:
    """Some months earlier. Days up to 28 only, so that going back and forth ends on the same day."""
    at = day.year * 12 + day.month - 1 - months
    return dt.date(at // 12, at % 12 + 1, day.day)


def contracts(kind: str, seed: int) -> tuple[list[tuple], dict[str, str]]:
    """Rows, and for each contract whose notice is due within 60 days that day."""
    r, rows, truth = random.Random(f"{kind} {seed}"), [], {}
    for n in range(60):
        name, step = f"K{n}", r.choice((1, 3, 6, 12, 24)) if kind == "mixed" else 12
        notice = r.choice((14, 30, 60, 90)) if step > 3 else 14
        # The end of the running term, always within a term from now.
        end = ON + dt.timedelta(r.randint(0, max(27, step * 30 - 3)))
        while end.day > 28:
            end -= dt.timedelta(1)
        if end < ON:
            end += dt.timedelta(7)
        by = end - dt.timedelta(notice)
        if ON <= by <= ON + dt.timedelta(60):
            truth[name] = str(by)
        passed = r.randint(0, 5) if kind != "first term" else 0
        rows.append((name, f"party {n}", back(end, step * passed), step, notice, r.randint(5, 400) * 100))
    return rows, truth


def cases(quick: bool) -> list[str]:
    return ["yearly"] if quick else ["first term", "yearly", "mixed"]


def run(case: str) -> dict:
    began, solver, lists = time.perf_counter(), Solver.load("contract-calendar"), 100
    got = {"solved": 0, "due": 0, "named_with_the_right_day": 0, "wrongly_named": 0, "end_date_reminders_in_time": 0}
    for seed in range(lists):
        rows, truth = contracts(case, seed)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "contracts.csv"
            with path.open("w", newline="") as f:
                csv.writer(f).writerows([("contract", "party", "end", "renews_months", "notice_days", "value"), *rows])
            told = solver.solve(Problem(datasets={"contracts": str(path)}, parameters={"today": str(ON)}))
        got["solved"] += told.status == "solved"
        found = {x["contract"]: x["notice_by"] for x in told.solution["notice"]}
        got["due"] += len(truth)
        got["named_with_the_right_day"] += sum(found.get(k) == day for k, day in truth.items())
        got["wrongly_named"] += len(set(found) - set(truth))
        # A reminder 30 days before the end date written in the contract, as calendars do.
        got["end_date_reminders_in_time"] += sum(ON <= row[2] - dt.timedelta(30) <= dt.date.fromisoformat(truth[row[0]]) for row in rows if row[0] in truth)
    return {"lists": lists, **got, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    return {
        "lists_that_pass_every_check": f"{total('solved')} of {total('lists')}", "notices_named_with_the_right_day": f"{total('named_with_the_right_day')} of {total('due')}",
        "wrongly_named": total("wrongly_named"), "reminder_30_days_before_the_written_end_in_time": f"{total('end_date_reminders_in_time')} of {total('due')}",
    }
