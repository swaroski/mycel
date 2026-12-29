from __future__ import annotations

import csv
import datetime as dt
import os
import random
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "22,640 contracts that the City of Chicago approved from 2015 to 2019, as published on data.cityofchicago.org, with splits and repeats added to them. Higher is better for what was added and found."
SOURCE = "https://data.cityofchicago.org/resource/rsxa-ify5.csv"
COLUMNS = "purchase_order_contract_number,revision_number,vendor_name,department,approval_date,award_amount,purchase_order_description"
# Chosen for the test. It is not a rule of the city.
LIMIT = 100_000
PLANTED = 40


def cases(quick: bool) -> list[str]:
    return ["2019"] if quick else ["2015", "2016", "2017", "2018", "2019"]


def fetched(year: str) -> list[dict[str, str]]:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "chicago-contracts" / f"{year}.csv"
    if not path.exists():
        query = {"$select": COLUMNS, "$where": f"approval_date between '{year}-01-01' and '{year}-12-31T23:59:59'", "$order": "purchase_order_contract_number,revision_number", "$limit": "50000"}
        request = urllib.request.Request(f"{SOURCE}?{urllib.parse.urlencode(query)}", headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=120) as reply:
            content = reply.read(1 << 26)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def run(case: str) -> dict:
    began, r, solver = time.perf_counter(), random.Random(int(case)), Solver.load("spending-review")
    rows = [(f"{x['purchase_order_contract_number']}/{x['revision_number']}", x["vendor_name"], x["department"], x["approval_date"][:10], x["award_amount"], x["purchase_order_description"]) for x in fetched(case) if x["vendor_name"] and x["award_amount"]]
    suppliers = sorted({x[1] for x in rows})
    buyers = sorted({x[2] for x in rows if x[2]})
    known: dict[str, list[set[str]]] = {"split": [], "repeated": []}
    added = []
    for i in range(PLANTED):
        # Two to four purchases that pass the limit together, up to 30 days apart.
        n, first = r.choice((2, 3, 4)), dt.date(int(case), 1, 1) + dt.timedelta(days=r.randrange(330))
        who, by, names = r.choice(suppliers), r.choice(buyers), {f"split-{i}-{k}" for k in range(n)}
        for name in sorted(names):
            added.append((name, who, by, (first + dt.timedelta(days=r.randrange(31))).isoformat(), str(round(LIMIT * r.uniform(1 / n + 0.02, 0.99), 2)), "added"))
        known["split"].append(names)
        # The same contract entered again, with the supplier typed another way.
        old = r.choice([x for x in rows if float(x[4]) > 0 and x[2]])
        added.append((f"repeat-{i}", old[1].lower().replace(",", " "), *old[2:]))
        known["repeated"].append({old[0], f"repeat-{i}"})

    def questions(table: list) -> tuple[str, list[dict], dict[int, str]]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "contracts.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows([("contract", "supplier", "buyer", "date", "amount", "description"), *table])
            problem = Problem(datasets={"contracts": str(path)}, parameters={"tender_limit": LIMIT})
            result = solver.solve(problem)
            names = {row.line: row["contract"] for row in solver.prepare(problem, solver.params(problem)).rows}
        return result.status, result.solution["questions"], names

    status, before, _ = questions(rows)
    mixed = rows + added
    r.shuffle(mixed)
    also, after, names = questions(mixed)
    named = {kind: [{names[n] for n in q["contract_lines"]} for q in after if q["kind"] == kind] for kind in known}
    found = {kind: sum(any(group <= q for q in named[kind]) for group in groups) for kind, groups in known.items()}
    count = lambda kind: sum(q["kind"] == kind for q in before)  # noqa: E731
    return {
        "contracts": len(rows), "checked": status == also == "solved", "splits_found": found["split"], "repeats_found": found["repeated"], "of_each": PLANTED,
        "splits_untouched": count("split"), "repeats_untouched": count("repeated"), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    of = sum(r["of_each"] for r in rows)
    return {
        "reviews_that_pass_every_check": f"{sum(r['checked'] for r in rows)} of {len(rows)}", "added_splits_found": f"{sum(r['splits_found'] for r in rows)} of {of}", "added_repeats_found": f"{sum(r['repeats_found'] for r in rows)} of {of}",
        "questions_in_the_untouched_register": sum(r["splits_untouched"] + r["repeats_untouched"] for r in rows),
    }
