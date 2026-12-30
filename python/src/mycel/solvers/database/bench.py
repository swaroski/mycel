from __future__ import annotations

import csv
import hashlib
import io
import os
import random
import sqlite3
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "all 336,776 flights that left New York in 2013 with their planes, airports and weather (nycflights13, public domain), and 14 invented queries. SQLite runs them on the real rows without indexes, with one index for each filter, and with the indexes chosen here for the same megabytes. Lower is better."
SOURCE = "https://files.pythonhosted.org/packages/a1/6a/ce6fe2de399a54e1fc4c4b60c61987854974b936bab6d0f6444bc76939db/nycflights13-0.0.3.tar.gz"
SHA256 = "d9ef2f5cf1bebca7e30b4daf69dcd7a8fd71f25b7196f5dc489879ad7e3e8a37"
TABLES = ("flights", "planes", "airports", "weather")
# Name, SQL, runs, the share that its ranges keep, and where its values come from.
QUERIES = [
    ("plane log", "select time_hour, origin, dest, dep_delay from flights where tailnum = ? order by time_hour desc limit 20", 5000, None, "flights.tailnum"),
    ("flight history", "select time_hour, dep_delay, arr_delay from flights where carrier = ? and flight = ?", 3000, None, "flights.carrier flights.flight"),
    ("departures of a day", "select sched_dep_time, carrier, flight, dest from flights where month = ? and day = ? and origin = ? order by sched_dep_time", 2000, None, "flights.month flights.day flights.origin"),
    ("to an airport", "select carrier, count(*) from flights where dest = ? group by carrier", 300, None, "flights.dest"),
    ("late to an airport", "select tailnum, arr_delay from flights where dest = ? and arr_delay > 120 order by arr_delay desc limit 10", 400, 0.03, "flights.dest"),
    ("plane by number", "select manufacturer, model, seats from planes where tailnum = ?", 8000, None, "planes.tailnum"),
    ("planes of a model", "select tailnum, year from planes where model = ?", 100, None, "planes.model"),
    ("flights by model", "select p.model, count(*) from planes p join flights f on f.tailnum = p.tailnum where p.manufacturer = ? group by p.model", 20, None, "planes.manufacturer"),
    ("airport by code", "select name, lat, lon from airports where faa = ?", 9000, None, "airports.faa"),
    ("weather then", "select temp, wind_speed, visib from weather where origin = ? and time_hour = ?", 4000, None, "weather.origin weather.time_hour"),
    ("windy hours", "select origin, time_hour from weather where wind_speed > 30", 50, 0.005, ""),
    ("long flights of a carrier", "select dest, distance from flights where carrier = ? and distance > 2500", 60, 0.05, "flights.carrier"),
    ("airport names for a plane", "select a.name, f.time_hour from flights f join airports a on a.faa = f.dest where f.tailnum = ?", 500, None, "flights.tailnum"),
    ("correct a delay", "update flights set arr_delay = ? where carrier = ? and flight = ? and month = ? and day = ?", 200, None, "flights.arr_delay flights.carrier flights.flight flights.month flights.day"),
]
DRAWS, AT_ONCE = 10, 2


def cases(quick: bool) -> list[str]:
    return ["25 MB"] if quick else ["12 MB", "25 MB", "50 MB", "100 MB"]


def fetched() -> dict[str, tuple[list[str], list[list[str]]]]:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "nycflights13" / "nycflights13.tar.gz"
    if not path.exists():
        request = urllib.request.Request(SOURCE, headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(1 << 24)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written aside first, since two cases may start at once.
        aside = path.with_suffix(f".{os.getpid()}")
        aside.write_bytes(content)
        aside.replace(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"{path} is not the file this benchmark was written for")
    out = {}
    with tarfile.open(path) as pack:
        for t in TABLES:
            raw = pack.extractfile(f"nycflights13-0.0.3/nycflights13/data/{t}.csv" + (".zip" if t == "flights" else "")).read()
            if t == "flights":
                with zipfile.ZipFile(io.BytesIO(raw)) as inner:
                    raw = inner.read(next(n for n in inner.namelist() if n.endswith(".csv")))
            heads, *rows = csv.reader(io.StringIO(raw.decode("utf-8")))
            keep = [i for i, h in enumerate(heads) if h.isidentifier()]
            out[t] = [heads[i] for i in keep], [[row[i] for i in keep] for row in rows]
    return out


def measured(base: sqlite3.Connection, asked: list[tuple[str, int, list[list]]]) -> tuple[float, float]:
    """Steps of SQLite and seconds, both for all runs of all queries."""
    steps = seconds = 0.0
    for sql, runs, values in asked:
        for v in values:
            count = [0]
            base.set_progress_handler(lambda: count.__setitem__(0, count[0] + 1), 10)
            base.execute(sql, v).fetchall()
            base.set_progress_handler(None, 0)
            base.rollback()
            began = time.perf_counter()
            base.execute(sql, v).fetchall()
            seconds += (time.perf_counter() - began) * runs / len(values)
            base.rollback()
            steps += 10 * count[0] * runs / len(values)
    return steps, seconds


def run(case: str) -> dict:
    began, luck, data = time.perf_counter(), random.Random(5), fetched()
    base = sqlite3.connect(":memory:")
    stats = [("table", "column", "rows", "distinct", "bytes")]
    for t, (heads, rows) in data.items():
        base.execute(f"create table {t} ({', '.join(h + ' numeric' for h in heads)})")
        base.executemany(f"insert into {t} values ({', '.join('?' * len(heads))})", rows)
        for h in heads:
            distinct, width = base.execute(f"select count(distinct {h}), avg(length({h})) from {t}").fetchone()
            stats.append((t, h, len(rows), max(1, distinct), round(min(width or 1, 8) if h not in ("time_hour", "name", "model", "manufacturer") else width, 1)))
    base.commit()
    asked = []
    for _, sql, runs, _, places in QUERIES:
        draws = []
        for _ in range(DRAWS):
            row = {t: base.execute(f"select * from {t} where rowid = ?", [luck.randint(1, len(rows))]).fetchone() for t, (_, rows) in data.items()}
            draws.append([row[t][data[t][0].index(c)] for t, c in (p.split(".") for p in places.split())])
        asked.append((sql, runs, draws))
    with tempfile.TemporaryDirectory() as folder:
        files = {"queries": f"{folder}/queries.csv", "columns": f"{folder}/columns.csv"}
        for role, rows in (("queries", [("query", "sql", "runs", "keeps"), *((n, s, r, k or "") for n, s, r, k, _ in QUERIES)]), ("columns", stats)):
            with open(files[role], "w", newline="") as f:
                csv.writer(f).writerows(rows)
        solver, problem = Solver.load("database-optimizer"), Problem(datasets=files, constraints=[f"size <= {case.split()[0]}"])
        r = solver.solve(problem)
        simple = solver.baseline(solver.prepare(problem, solver.params(problem)))
    found = {}
    for name, solution in (("none", None), ("simple", simple.solution), ("chosen", r.solution)):
        made = [i["statement"] for i in solution["indexes"]] if solution else []
        for s in made:
            base.execute(s)
        base.execute("analyze")
        base.commit()
        found[name] = measured(base, asked)
        for s in made:
            base.execute(f"drop index {s.split()[2]}")
    steps, seconds = {k: v[0] for k, v in found.items()}, {k: v[1] for k, v in found.items()}
    return {
        "status": r.status, "new_indexes": r.metrics["new_indexes"], "megabytes": r.metrics["megabytes"], "work_saved_by_the_model": r.metrics["work_saved"],
        "steps_saved": round(1 - steps["chosen"] / steps["none"], 4), "steps_saved_simple": round(1 - steps["simple"] / steps["none"], 4),
        "seconds_none": round(seconds["none"], 1), "seconds_simple": round(seconds["simple"], 1), "seconds_chosen": round(seconds["chosen"], 1), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "choices_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "fewer_steps_than_an_index_for_each_filter": f"{sum(r['steps_saved'] > r['steps_saved_simple'] for r in rows)} of {len(rows)}",
        "largest_gap_between_model_and_sqlite": max(round(abs(r["work_saved_by_the_model"] - r["steps_saved"]), 4) for r in rows),
        "times_faster_than_none": round(sum(r["seconds_none"] for r in rows) / sum(r["seconds_chosen"] for r in rows), 1),
        "times_faster_than_an_index_for_each_filter": round(sum(r["seconds_simple"] for r in rows) / sum(r["seconds_chosen"] for r in rows), 2),
    }
