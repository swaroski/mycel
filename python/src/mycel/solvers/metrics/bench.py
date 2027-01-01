from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented figures of a shop over 120 days, twelve to a set, with weekends, noise and slow growth. Four of each twelve change on a known day. No company's real figures were used."
START, DAYS = dt.date(2026, 1, 1), 120
KINDS = {"large": (0.4, 0.8, 0.06), "small": (0.2, 0.3, 0.04), "noisy": (0.4, 0.8, 0.15), "counts": (0.5, 0.9, 0.0), "short": (0.5, 1.0, 0.06)}


def readings(kind: str, seed: int) -> tuple[list[tuple], dict[str, tuple[int, int, int]]]:
    """Rows, and for each figure that changes its first and last day and its direction."""
    r, rows, truth = random.Random(f"{kind} {seed}"), [], {}
    low, high, noise = KINDS[kind]
    changed = r.sample(range(12), 4)
    for n in range(12):
        name, level, weekend, growth = f"figure {n}", r.uniform(15, 40) if kind == "counts" else r.uniform(50, 900), r.choice((1.0, 0.8, 0.5)), r.choice((0, 0, 0.001))
        first, way, by = r.randint(35, DAYS - 20), r.choice((-1, 1)), r.uniform(low, high)
        last = first + r.randint(3, 6) if kind == "short" else DAYS - 1
        if n in changed:
            truth[name] = first, last, way
        for d in range(DAYS):
            day = START + dt.timedelta(d)
            value = level * (1 + growth * d) * (weekend if day.weekday() > 4 else 1) * (1 + way * by if n in changed and first <= d <= last else 1)
            # Counts of orders scatter by their own size.
            value = sum(r.random() < value / 200 for _ in range(200)) if kind == "counts" else value * r.gauss(1, noise)
            rows.append((day, name, round(value, 2)))
    return rows, truth


def cases(quick: bool) -> list[str]:
    return ["large"] if quick else list(KINDS)


def run(case: str) -> dict:
    began, solver, sets = time.perf_counter(), Solver.load("metric-watch"), 20
    got = {"changes": 0, "sets_checked": 0, "found": 0, "first_day_within_2": 0, "false_finds": 0, "week_rule_found": 0, "week_rule_false": 0}
    # The method was tuned on the sets 0 to 19.
    for seed in range(100, 100 + sets):
        rows, truth = readings(case, seed)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "readings.csv"
            with path.open("w", newline="") as f:
                csv.writer(f).writerows([("date", "metric", "value"), *rows])
            problem = Problem(datasets={"readings": str(path)})
            told = solver.solve(problem)
            data = solver.prepare(problem, solver.Params())
        got["sets_checked"] += told.status == "solved"
        got["changes"] += len(truth)
        found = [(c["metric"], (dt.date.fromisoformat(c["from"]) - START).days, 1 if c["direction"] == "rose" else -1) for c in told.solution["changes"]]
        # The usual rule, applied at the end of every week as a person would.
        weekly, whole = [], data.series
        for end in range(14, DAYS + 1, 7):
            data.series = {k: (start, line[:end]) for k, (start, line) in whole.items()}
            weekly += [(key[0], r.first, 1 if sum(data.series[key][1][-7:]) > sum(data.series[key][1][-14:-7]) else -1) for key, r in solver._weekly(data)]
        for rule, finds in (("", found), ("week_rule_", weekly)):
            right: dict[str, int] = {}
            for name, first, way in finds:
                t = truth.get(name)
                if t and way == t[2] and t[0] - 7 <= first <= t[0] + 7:
                    right.setdefault(name, first)
                else:
                    got["week_rule_false" if rule else "false_finds"] += 1
            got[f"{rule}found"] += len(right)
            if not rule:
                got["first_day_within_2"] += sum(abs(first - truth[n][0]) <= 2 for n, first in right.items())
    return {"sets": sets, **got, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    return {
        "sets_that_pass_every_check": f"{total('sets_checked')} of {total('sets')}", "changes_found": f"{total('found')} of {total('changes')}", "false_finds": total("false_finds"),
        "first_day_within_2": f"{total('first_day_within_2')} of {total('found')}", "last_week_rule_found": f"{total('week_rule_found')} of {total('changes')}", "last_week_rule_false_finds": total("week_rule_false"),
    }
