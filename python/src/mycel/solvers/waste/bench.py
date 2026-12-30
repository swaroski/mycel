from __future__ import annotations

import csv
import hashlib
import io
import os
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "real weekly sales of the products that sold at least 5 a week (UCI, Sales Transactions Weekly, 811 products over 52 weeks, CC BY 4.0). Order levels are set from 39 or 26 weeks and played on the 13 weeks after them. The file has no waste in it, so every product is taken to keep for one week and what is not sold counts as thrown away."
SOURCE = "https://archive.ics.uci.edu/static/public/396/sales+transactions+dataset+weekly.zip"
SHA = "dededa20f199af8f2bb96184bb1696befda902849a700bde283fe763afc90ba9"
AHEAD = 13
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return [f"{known} weeks known, {short}% short" for known in ((39,) if quick else (39, 26)) for short in (5, 10, 20)]


def sales() -> dict[str, list[int]]:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "uci-weekly-sales" / "sales.zip"
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(SOURCE, headers={"User-Agent": "mycel"}), timeout=60) as reply:
            content = reply.read(5 << 20)
        if hashlib.sha256(content).hexdigest() != SHA:
            raise ValueError(f"{SOURCE} is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    with zipfile.ZipFile(path) as z:
        rows = csv.DictReader(io.StringIO(z.read("Sales_Transactions_Dataset_Weekly.csv").decode()))
        return {r["Product_Code"]: [int(r[f"W{i}"]) for i in range(52)] for r in rows}


def run(case: str) -> dict:
    known, short = int(case.split()[0]), int(case.split()[3].rstrip("%"))
    chosen = {n: v for n, v in sales().items() if sum(v[:known]) >= 5 * known}
    with tempfile.TemporaryDirectory() as folder:
        weeks, items = Path(folder) / "weeks.csv", Path(folder) / "items.csv"
        weeks.write_text("item,week,bought,used,thrown\n" + "".join(f"{n},{i},{u},{u},0\n" for n, v in chosen.items() for i, u in enumerate(v[:known])))
        items.write_text("item,cost,pack\n" + "".join(f"{n},1,1\n" for n in chosen))
        r = Solver.load("waste-reduction").solve(Problem(datasets={"weeks": str(weeks), "items": str(items)}, constraints=[f"short_weeks <= {short}%"]))
    levels = {o["item"]: o["order_up_to"] for o in r.solution["orders"]}

    def played(level) -> tuple[float, float]:
        pairs = [(level(n, v[:known]), need) for n, v in chosen.items() for need in v[known : known + AHEAD]]
        return round(sum(need > have for have, need in pairs) / len(pairs), 4), round(sum(max(0, have - need) for have, need in pairs) / sum(need for _, need in pairs), 4)

    ours, tenth, busiest = played(lambda n, v: levels[n]), played(lambda n, v: 1.1 * sum(v) / len(v)), played(lambda n, v: max(v))
    return {
        "status": r.status, "products": len(chosen), "limit": short / 100, "short": ours[0], "wasted_per_unit_sold": ours[1],
        "average_and_a_tenth_short": tenth[0], "average_and_a_tenth_wasted": tenth[1], "busiest_week_short": busiest[0], "busiest_week_wasted": busiest[1],
    }


def summary(rows: list[dict]) -> dict:
    return {
        "solved": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "within_the_limit": f"{sum(r['short'] <= r['limit'] for r in rows)} of {len(rows)}",
        "furthest_over_the_limit": max(0.0, round(max(r["short"] - r["limit"] for r in rows), 4)),
        "waste_against_the_busiest_week": round(sum(r["wasted_per_unit_sold"] for r in rows) / sum(r["busiest_week_wasted"] for r in rows) - 1, 4),
    }
