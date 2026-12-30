from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented bills of 12 services over 120 days, with weekends, noise, monthly fees, credits and slow growth. Each hides four rises whose first day and resource are known. No provider's real bill was used."
SERVICES = ("Compute", "Database", "Object storage", "Data transfer", "Logging", "Queue", "Functions", "Cache", "Search", "Container registry", "Email", "Support plan")
REGIONS, DAYS, START = ("eu-west", "us-east"), 120, dt.date(2025, 1, 1)
KINDS = {"steps": (1.3, 2.0), "small steps": (1.22, 1.35), "spikes": (2.0, 4.0), "price": (1.3, 1.8), "noisy": (1.5, 2.5)}


def bill(kind: str, seed: int, days: int = DAYS, services: tuple[str, ...] = SERVICES) -> tuple[list[tuple], dict[str, tuple[int, str]]]:
    """Rows of a bill, and for each service with a rise its first day and its resource."""
    r, rows = random.Random(f"{kind} {seed}"), []
    risen = r.sample(services[:-1], min(4, len(services) - 1))
    noise, truth = 0.15 if kind == "noisy" else 0.04, {}
    for name in services:
        level, weekend, growth = r.uniform(20, 400), r.choice((1.0, 0.9, 0.5)), r.choice((0, 0, 0.002))
        names = [f"{name.lower().replace(' ', '-')}-{n}" for n in range(1, 4)]
        weights = [r.uniform(0.5, 1.5) for _ in names]
        price = r.uniform(0.02, 0.4)
        first, by, guilty = r.randint(30, days - 15), r.uniform(*KINDS[kind]), r.choice(names)
        length = r.randint(2, 5) if kind == "spikes" else days
        if name in risen:
            truth[name] = first, guilty
        for d in range(days):
            date = START + dt.timedelta(d)
            if name == "Support plan":
                if date.day == 1:
                    rows.append((date, name, 900.0, "", "", 1, "month"))
                continue
            today = level * (1 + growth * d) * (weekend if date.weekday() > 4 else 1)
            late = name in risen and first <= d < first + length
            for n, w in zip(names, weights):
                cost = today * w / sum(weights) * r.gauss(1, noise)
                # The whole rise sits in one resource, except where the price rose for all.
                usage = cost / price
                if late and kind == "price":
                    cost *= by
                elif late and n == guilty:
                    cost += today * (by - 1)
                    usage = cost / price
                rows.append((date, name, round(max(cost, 0), 4), REGIONS[names.index(n) % 2], n, round(max(usage, 0), 3), "units"))
        if r.random() < 0.2:
            rows.append((START + dt.timedelta(r.randrange(days)), name, -round(level / 2, 2), "", "", 0, "units"))
    return rows, truth


def write(path: Path, rows: list[tuple]) -> None:
    with path.open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(("date", "service", "cost", "region", "resource", "usage", "unit"))
        out.writerows(rows)


def cases(quick: bool) -> list[str]:
    return ["steps"] if quick else list(KINDS)


def run(case: str) -> dict:
    began, solver, n = time.perf_counter(), Solver.load("cloud-costs"), 20
    got = {"rises": 0, "found": 0, "first_day_within_2": 0, "right_resource": 0, "false_finds": 0, "week_rule_found": 0, "week_rule_false": 0, "bills_checked": 0}
    for seed in range(n):
        rows, truth = bill(case, seed)
        with tempfile.TemporaryDirectory() as folder:
            write(Path(folder) / "bill.csv", rows)
            problem = Problem(datasets={"bill": str(Path(folder) / "bill.csv")})
            told = solver.solve(problem)
            data = solver.prepare(problem, solver.Params())
            # The usual rule, applied at the end of every week as a person would.
            weekly, cost, days = [], data.charges, data.days
            for end in range(14, days + 1, 7):
                data.charges, data.days = {s: c[:end] for s, c in cost.items()}, end
                weekly += solver.weekly(data)
        got["bills_checked"] += told.status == "solved"
        got["rises"] += len(truth)
        for prefix, found in (("", told.solution["rises"]), ("week_rule_", [{"service": s, "from": data.date(r.first), "to": data.date(r.last)} for s, r in weekly])):
            right = {}
            for x in found:
                first = (dt.date.fromisoformat(x["from"]) - START).days
                last = (dt.date.fromisoformat(x["to"]) - START).days
                if x["service"] in truth and first <= truth[x["service"]][0] + 7 and last >= truth[x["service"]][0]:
                    right.setdefault(x["service"], (first, x))
                else:
                    got[f"{prefix or ''}false" + ("" if prefix else "_finds")] += 1
            got[f"{prefix}found"] += len(right)
            if not prefix:
                got["first_day_within_2"] += sum(abs(first - truth[s][0]) <= 2 for s, (first, _) in right.items())
                got["right_resource"] += sum(any(p["name"] == truth[s][1] for p in x["parts"]) for s, (_, x) in right.items())
    if case == "price":
        got["right_resource"] = None  # the price rose for every resource
    return {"bills": n, **got, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    total = lambda k: sum(r[k] or 0 for r in rows)  # noqa: E731
    return {
        "bills_that_pass_every_check": f"{total('bills_checked')} of {total('bills')}", "rises_found": f"{total('found')} of {total('rises')}", "false_finds": total("false_finds"),
        "first_day_within_2": f"{total('first_day_within_2')} of {total('found')}", "last_week_rule_found": f"{total('week_rule_found')} of {total('rises')}", "last_week_rule_false_finds": total("week_rule_false"),
    }
