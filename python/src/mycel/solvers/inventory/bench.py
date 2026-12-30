from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

from mycel.bench import solve_twice
from mycel.core import Problem

ABOUT = "real weekly sales of 60 products from the public Online Retail II data, replayed as if at the start of each of the last four quarters. Costs and lead times are invented."
END, TARGET = dt.date(2011, 12, 9), 0.95


def cases(quick: bool) -> list[str]:
    ends = [(END - dt.timedelta(weeks=13 * back)).isoformat() for back in (3, 2, 1, 0)]
    return ends[2:] if quick else ends


def run(case: str) -> dict:
    here = Path(__file__).parent / "example"
    problem = Problem(
        datasets={"sales": str(here / "sales.csv"), "inventory": str(here / "inventory.csv")},
        constraints=[f"service_level >= {TARGET}"], parameters={"until": case}, seed=1,
    )
    began = time.perf_counter()
    result, same = solve_twice("inventory-optimizer", problem)
    m, b = result.metrics, result.baseline
    return {
        "status": result.status, "service_level": m["backtest_service_level"], "cost": m["backtest_cost"],
        "textbook_service_level": b["backtest_service_level"], "textbook_cost": b["backtest_cost"],
        "method": m["candidate"], "reproduced": same, "seconds": round((time.perf_counter() - began) / 2, 1),
    }


def summary(rows: list[dict]) -> dict:
    cost, textbook = sum(r["cost"] for r in rows), sum(r["textbook_cost"] for r in rows)
    return {
        "quarters_at_target": f"{sum(r['service_level'] >= TARGET for r in rows)} of {len(rows)}",
        "textbook_quarters_at_target": f"{sum(r['textbook_service_level'] >= TARGET for r in rows)} of {len(rows)}",
        "signed_off_although_the_range_missed_the_target": sum(r["status"] == "solved" and r["service_level"] < TARGET for r in rows),
        "cost_against_textbook": f"{cost / textbook - 1:+.1%}",
        "reproduced": all(r["reproduced"] for r in rows),
    }
