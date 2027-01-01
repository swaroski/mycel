from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented timesheets of 30 people over 12 weeks that keep every limit, into which a known number of faults was written. No real people's hours were used."
START, WEEKS = dt.date(2026, 1, 5), 12


def sheet(kind: str, seed: int) -> tuple[list[tuple], list[tuple], list[tuple], set[tuple]]:
    """Shifts, staff, absences and the faults, each as (kind, name, day)."""
    r, shifts, staff, away, truth = random.Random(f"{kind} {seed}"), {}, [], [], set()
    for n in range(30):
        name, agreed = f"person {n}", r.choice((20, 30, 40))
        staff.append((name, agreed, r.randint(18, 45)))
        length, more = agreed / 5 * 60, 75 if n % 6 == 0 else 0
        if more:
            truth.add(("steady_overtime", name, ""))
        for w in range(WEEKS):
            # Nights begin at 21:00, and a whole week is one or the other, with the weekend between.
            begin = r.choice((6, 8, 21)) * 60 if kind == "nights" else r.choice((7, 8, 9)) * 60
            for d in range(5):
                shifts[name, START + dt.timedelta(7 * w + d)] = [begin, begin + length + 30 + (more if w >= WEEKS - 5 else 0)]
    days = list(shifts)
    for what in r.sample(("rest_too_short", "day_too_long", "absence", "overlap") * 5, 20):
        for _ in range(200):
            name, day = r.choice(days)
            begin, end = shifts[name, day][:2]
            after = shifts.get((name, day + dt.timedelta(1)))
            # One fault in a week and person at most, so that none hides or makes another.
            if day.weekday() != 1 or end - begin > 9 * 60 or begin > 12 * 60 or any(t[1] == name and t[2] and abs((dt.date.fromisoformat(t[2]) - day).days) < 7 for t in truth):
                continue
            if what == "rest_too_short":
                late = after[0] + 1440 - r.randint(4, 10) * 60
                if late - (end - begin) >= 1440:
                    continue  # it would begin on the next day, and be another day's shift
                shifts[name, day] = [late - (end - begin), late]
                truth.add((what, name, str(day + dt.timedelta(1))))
            elif what == "day_too_long":
                if day >= START + dt.timedelta(7 * (WEEKS - 5)):
                    continue  # it would lift the average of the last weeks as well
                # Early enough to leave eleven hours until the next morning.
                shifts[name, day] = [330, 360 + r.randint(725, 770)]
                truth.add((what, name, str(day)))
            elif what == "absence":
                away.append((name, day, day))
                truth.add(("hours_clash", name, str(day)))
            else:
                shifts[name, day].append("twice")
                truth.add(("hours_clash", name, str(day)))
            break
    clock = lambda m: f"{int(m) // 60 % 24:02d}:{int(m) % 60:02d}"  # noqa: E731
    rows = []
    for (name, day), (begin, end, *twice) in shifts.items():
        rows.append((name, day, clock(begin), clock(end), 30))
        if twice:
            rows.append((name, day, clock(end - 20), clock(end + 40), 0))
    return rows, staff, away, truth


def cases(quick: bool) -> list[str]:
    return ["days"] if quick else ["days", "nights"]


def run(case: str) -> dict:
    began, solver, sheets = time.perf_counter(), Solver.load("hours-review"), 40
    got = {"solved": 0, "faults": 0, "found": 0, "others_reported": 0, "weekly_sum_found": 0}
    for seed in range(sheets):
        rows, staff, away, truth = sheet(case, seed)
        with tempfile.TemporaryDirectory() as folder:
            paths = {n: str(Path(folder) / f"{n}.csv") for n in ("hours", "staff", "absences")}
            for name, head, lines in (("hours", ("name", "date", "start", "end", "break_minutes"), rows), ("staff", ("name", "weekly_hours", "hourly_cost"), staff), ("absences", ("name", "first", "last"), away)):
                with open(paths[name], "w", newline="") as f:
                    csv.writer(f).writerows([head, *lines])
            told = solver.solve(Problem(datasets=paths if away else {k: v for k, v in paths.items() if k != "absences"}))
        s = told.solution
        found = {("steady_overtime", x["name"], "") for x in s["load"] if x["over"]} | {("rest_too_short", x["name"], x["began"][:10]) for x in s["rest"]} | {("day_too_long", x["name"], x["date"]) for x in s["long_days"]} | {("hours_clash", x["name"], x["date"]) for x in s["clashes"]}
        got["solved"] += told.status == "solved"
        got["faults"] += len(truth)
        got["found"] += len(truth & found)
        got["others_reported"] += len(found - truth) + len(s["long_weeks"])
        # A sum per week names a person and a week at best.
        weeks = {(x["name"], x["week"]) for x in s["long_weeks"]}
        got["weekly_sum_found"] += sum((n, str(dt.date.fromisoformat(d) - dt.timedelta(dt.date.fromisoformat(d).weekday()))) in weeks for _, n, d in truth if d)
    return {"sheets": sheets, **got, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    return {"sheets_that_pass_every_check": f"{total('solved')} of {total('sheets')}", "faults_found": f"{total('found')} of {total('faults')}", "others_reported": total("others_reported"), "sum_of_each_week_finds": f"{total('weekly_sum_found')} of {total('faults')}"}
