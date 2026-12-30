from __future__ import annotations

import csv
import tempfile
import time
from pathlib import Path

import numpy as np

from mycel.bench import solve_twice
from mycel.core import Problem

ABOUT = "invented quotes with quantity discounts, least orders, capacities and order costs, with at most 40% of the spending for one supplier. The cost is compared with taking the cheapest offer for each item, which often breaks that limit. No public set of quotes was found that suits."
SIZES = {"20 items, 5 suppliers": (20, 5), "60 items, 6 suppliers": (60, 6), "150 items, 8 suppliers": (150, 8), "300 items, 8 suppliers": (300, 8)}
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return list(SIZES)[: 1 if quick else None]


def run(case: str) -> dict:
    items, suppliers = SIZES[case]
    r, needs, offers = np.random.default_rng(items), [], []
    level = r.uniform(0.88, 1.12, suppliers)
    for i in range(items):
        n, price = int(r.integers(20, 300)), float(r.uniform(0.5, 20))
        needs.append((f"i{i}", n))
        for s in range(suppliers):
            if r.random() < 0.7 or s == i % suppliers:
                own, capacity = price * float(level[s] * r.uniform(0.92, 1.08)), int(n * r.choice([0.6, 1.5, 3]))
                least = int(n * r.choice([0, 0, 0.2]))
                offers += [(f"s{s}", f"i{i}", round(own * (1 - cut), 3), start, least, capacity) for start, cut in ((0, 0.0), (int(n * 0.5) + 1, 0.05), (int(n * 1.1) + 2, 0.12)) if start <= capacity]
    about = [(f"s{s}", int(r.integers(200, 900))) for s in range(suppliers)]
    with tempfile.TemporaryDirectory() as folder:
        files = {}
        for name, head, rows in (("needs", ("item", "quantity"), needs), ("offers", ("supplier", "item", "price", "from_quantity", "min_order", "capacity"), offers), ("suppliers", ("supplier", "order_cost"), about)):
            files[name] = str(Path(folder) / f"{name}.csv")
            with open(files[name], "w", newline="") as out:
                csv.writer(out).writerows([head, *rows])
        began = time.perf_counter()
        result, same = solve_twice("procurement-optimizer", Problem(datasets=files, constraints=["share <= 40%"]), time_limit=30)
    m, b = result.metrics, result.baseline
    return {"status": result.status, "prices": len(offers), "against_cheapest_offers": f"{m['cost'] / b['cost'] - 1:+.2%}", "their_largest_share": b["largest_share"], "gap": m["gap"], "stopped_on_time": m["time_limited"], "reproduced": same, "seconds": round((time.perf_counter() - began) / 2, 1)}


def summary(rows: list[dict]) -> dict:
    return {"solved": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}", "largest_gap": max(r["gap"] for r in rows), "reproduced_where_time_was_enough": all(r["reproduced"] for r in rows if not r["stopped_on_time"])}
