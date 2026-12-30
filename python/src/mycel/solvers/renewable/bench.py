from __future__ import annotations

import csv
import hashlib
import io
import os
import tempfile
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "a year of hourly demand and solar production of two homes and two firms in Konstanz (Open Power System Data, household data 2020-04-15, CC BY 4.0), with two invented price lists. A third home was left out because its meter jumps. The plan is compared with a search over 31 x 31 sizes run with a simple battery rule, as sizing tools commonly do. Lower is better."
SOURCE = "https://data.open-power-system-data.org/household_data/2020-04-15/household_data_60min_singleindex.csv"
SHA = "15956440b27465686eae2abf5895cbc3dab80f934a891bcb2f4f944428e97d60"
# What the meters of each site add up to: bought, made by its panels, and sold.
SITES = {
    "residential4": (["grid_import"], ["pv"], ["grid_export"]), "residential6": (["grid_import"], ["pv"], ["grid_export"]),
    "industrial1": (["grid_import"], ["pv_1", "pv_2"], []), "industrial3": (["grid_import"], ["pv_facade", "pv_roof"], []),
}
# Cost of a kW of solar and of a kWh of battery, then the grid price.
PRICES = {"today": (1200, 600, 0.30), "cheap battery": (1000, 200, 0.35)}
FIRST, HOURS = "2016-06-01T00:00:00Z", 8760
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return [f"{s}, {p}" for s in list(SITES)[: 1 if quick else None] for p in PRICES]


def fetched() -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "opsd-household" / "household_60min.csv"
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(SOURCE, headers={"User-Agent": "mycel"}), timeout=120) as reply:
            content = reply.read(20 << 20)
        if hashlib.sha256(content).hexdigest() != SHA:
            raise ValueError(f"{SOURCE} is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_text("utf-8")


def series(site: str) -> tuple[list[float], list[float]]:
    """Demand in kWh and production per kW, in each hour. The meters count up, and over a gap they are taken to count evenly."""
    import numpy as np

    heads, *rows = csv.reader(io.StringIO(fetched()))
    first = next(i for i, r in enumerate(rows) if r[0] == FIRST)
    bought, made, sold = (np.zeros(HOURS) for _ in range(3))
    for total, columns in zip((bought, made, sold), SITES[site]):
        for c in columns:
            j = heads.index(f"DE_KN_{site}_{c}")
            known = [i for i, r in enumerate(rows) if r[j]]
            total += np.diff(np.interp(np.arange(first - 1, first + HOURS), known, [float(rows[i][j]) for i in known]))
    # The size of the panels is not published, so a kW is taken to make 1,000 kWh in the year.
    return np.maximum(0, bought + made - sold).tolist(), (made * 1000 / made.sum()).tolist()


def run(case: str) -> dict:
    import datetime as dt
    import importlib

    import numpy as np

    began, (site, prices) = time.perf_counter(), case.split(", ")
    demand, sun = series(site)
    solar, battery, price = PRICES[prices]
    start = dt.datetime.fromisoformat(FIRST[:-1])
    solver = Solver.load("renewable-planner")
    with tempfile.TemporaryDirectory() as folder:
        hours, equipment = Path(folder) / "hours.csv", Path(folder) / "equipment.csv"
        with hours.open("w", newline="") as f:
            csv.writer(f).writerows([("time", "demand", "solar"), *((start + dt.timedelta(hours=i), round(d, 4), round(min(s, 1.5), 5)) for i, (d, s) in enumerate(zip(demand, sun)))])
        equipment.write_text(f"item,cost,years\nsolar,{solar},25\nbattery,{battery},12\n")
        problem = Problem(datasets={"hours": str(hours), "equipment": str(equipment)}, parameters={"price": price, "feed_in": 0.05, "interest_percent": 3})
        r = solver.solve(problem, time_limit=120)
        data = solver.prepare(problem, solver.params(problem))
    model = importlib.import_module(type(solver).__module__.rsplit(".", 1)[0] + ".model")
    s, need = data.site, float(np.sum(demand))
    cost = lambda sizes: solver._sums(data, sizes, model.run(s, sizes))["yearly_cost"]  # noqa: E731
    searched = min(cost(np.array([need / 1000 * a / 10, need / 365 * b / 15])) for a in range(31) for b in range(31))
    return {
        "status": r.status, "demand_kwh": round(need), "grid_only": round(need * price), "yearly_cost": r.metrics["yearly_cost"], "proven_within": r.metrics["gap"], "same_plan_with_the_simple_rule": round(r.solution["simple_rule"]["yearly_cost"], 2),
        "best_of_961_sizes": round(searched, 2), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    ratio = [r["same_plan_with_the_simple_rule"] / r["best_of_961_sizes"] - 1 for r in rows]
    return {
        "plans_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}", "worst_proven_within": max(r["proven_within"] for r in rows),
        "with_the_same_rule_cheaper_than_the_search": f"{sum(r < 0 for r in ratio)} of {len(rows)}", "mean_difference": round(sum(ratio) / len(ratio), 5), "worst_difference": round(max(ratio), 5),
    }
