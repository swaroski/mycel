from __future__ import annotations

import csv
import datetime as dt
import hashlib
import os
import random
import tempfile
import time
import urllib.request
from collections import defaultdict
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

from mycel.core import Problem, Solver

ABOUT = "a year of hourly readings from 20 real buildings of the Building Data Genome Project (Miller and Meggers, 2017). None of them was used to adjust the method. Errors are on weeks left out: lower is better."
SOURCE = "https://raw.githubusercontent.com/buds-lab/the-building-data-genome-project/521a6c0f0efe760a96dac656191ed7f4067c4b4d/"
FILES = {
    "data/processed/temp_open_utc_complete.csv": "39881f4253367b59db9c94b7a88defa0c165c373c54193771807e8ed50c2aece",
    "data/external/weather/weather0.csv": "cd587cf5696944ed860423e6b38becba2ea55b2ac478ddca917fdcf937365f21",
    "data/external/weather/weather1.csv": "c4cac61d029466273d48d2699de055704ec4d566a3c23d6b2b65b85dcad43f84",
    "data/external/weather/weather11.csv": "62b9963114550a358e9c5e461e8d43f4b50fa08db667b78b2f6cea5297920517",
    "data/external/weather/weather2.csv": "8324564ea93cfbc0a9057605ccd5a0fe421751d4b2a0b821a2ad294423d48a7e",
    "data/external/weather/weather22.csv": "b0f4ff586787686e1805fc0d0fead5d5e33f5c07015a520775c22eed11aabe81",
    "data/external/weather/weather25.csv": "c2029dfe10300c84f8785998dd0a39ee47e3db8539e32a839c9b2e434f20ca85",
    "data/external/weather/weather4.csv": "f319d9d80557ba44951e9915eae41b4792558dbc80422e196cf0f710155630b6",
    "data/external/weather/weather5.csv": "7d5d2f0003bef1f2c0c2c7eb275faa6e5dc9ad912510a9dedc9b5edc90c4dd77",
    "data/external/weather/weather6.csv": "8d5418261be3d3ff7f6b28e5277716f62a731931ed7133bbcad5d624632346d8",
    "data/external/weather/weather7.csv": "8fbaf329881464d9c50775f7fd7a6aabd697200f0795b6e15a938bd63e586500",
    "data/external/weather/weather9.csv": "5b0582d999aa6022d615ec9502fa93b2f28bea7cfc76437c746586acbe50834e",
}
# Every 25th building of the collection: its time zone and weather station.
KNOWN = {
    "Office_Elizabeth": ("America/Los_Angeles", "weather22.csv"),
    "PrimClass_Ebony": ("America/Chicago", "weather11.csv"),
    "Office_Ellis": ("America/New_York", "weather25.csv"),
    "PrimClass_Jody": ("Europe/London", "weather1.csv"),
    "PrimClass_Janie": ("Europe/London", "weather1.csv"),
    "UnivDorm_Christi": ("America/New_York", "weather2.csv"),
    "Office_Skyler": ("Europe/London", "weather6.csv"),
    "Office_Allyson": ("America/Phoenix", "weather0.csv"),
    "UnivClass_Andy": ("America/Phoenix", "weather0.csv"),
    "UnivClass_Beatrice": ("America/Los_Angeles", "weather7.csv"),
    "UnivClass_Philip": ("America/New_York", "weather4.csv"),
    "UnivClass_Nathaniel": ("America/Chicago", "weather9.csv"),
    "Office_Phebian": ("America/New_York", "weather4.csv"),
    "Office_Natasha": ("America/Chicago", "weather9.csv"),
    "UnivLab_Ali": ("America/Phoenix", "weather0.csv"),
    "Office_Curt": ("America/New_York", "weather2.csv"),
    "Office_Paula": ("America/New_York", "weather4.csv"),
    "UnivLab_Amaya": ("America/Phoenix", "weather0.csv"),
    "UnivLab_Cristian": ("America/New_York", "weather2.csv"),
    "Office_Lane": ("Europe/London", "weather5.csv"),
}
AT_ONCE = 5
FAULTS = 10


def cases(quick: bool) -> list[str]:
    return list(KNOWN)[: 3 if quick else None]


def fetched(name: str) -> Path:
    """Downloaded once, 55 MB for the readings. MIT licence."""
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "building-genome" / Path(name).name
    if not path.exists():
        with urllib.request.urlopen(SOURCE + name, timeout=120) as reply:
            content = reply.read(1 << 27)
        if hashlib.sha256(content).hexdigest() != FILES[name]:
            raise ValueError(f"{SOURCE + name} is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(f".{os.getpid()}")
        part.write_bytes(content)
        part.replace(path)
    return path


def readings(building: str) -> list[tuple[str, str, str]]:
    zone, station = KNOWN[building]
    warm = {}
    with fetched(f"data/external/weather/{station}").open(newline="", encoding="utf-8") as f:
        lines = csv.reader(f)
        column = next(lines).index("TemperatureC")
        for r in lines:
            if len(r) > column:
                warm[r[0][:13]] = r[column]
    with fetched("data/processed/temp_open_utc_complete.csv").open(newline="", encoding="utf-8") as f:
        lines = csv.reader(f)
        column = next(lines).index(building)
        local = [(dt.datetime.fromisoformat(r[0]).astimezone(ZoneInfo(zone)).replace(tzinfo=None).isoformat(" "), r[column]) for r in lines if r[column]]
    return [(at, kwh, warm.get(at[:13], "")) for at, kwh in local]


def plain_error(hours: list) -> float:
    """The usual rule of thumb on the same left-out weeks: the average of that hour of the week."""
    total = 0.0
    for turn in range(4):
        seen, out = defaultdict(list), []
        for h in hours:
            if (h.at - hours[0].at).days // 7 % 4 == turn:
                out.append(h)
            else:
                seen[h.slot].append(h.kwh)
        total += sum((h.kwh - sum(seen[h.slot]) / len(seen[h.slot])) ** 2 for h in out)
    return (total / len(hours)) ** 0.5 / (sum(h.kwh for h in hours) / len(hours))


def run(case: str) -> dict:
    began, solver = time.perf_counter(), Solver.load("energy-saver")
    with tempfile.TemporaryDirectory() as folder:
        files = {"readings": Path(folder) / "readings.csv", "tariffs": Path(folder) / "tariffs.csv"}
        with files["readings"].open("w", newline="") as f:
            csv.writer(f).writerows([("timestamp", "kwh", "temperature"), *readings(case)])
        files["tariffs"].write_text("tariff,price\nflat,0.2\n")
        problem = Problem(datasets={k: str(v) for k, v in files.items()})
        result = solver.solve(problem)
        hours = solver.prepare(problem, solver.params(problem)).hours
    # Something left on: 30, 50 or 100% of a middling hour, added to the real readings, one at a time.
    from sys import modules

    model = modules[type(solver).__module__].model
    r, usual, found, sizes = random.Random(case), median(h.kwh for h in hours), 0, (0.3, 0.5, 1.0)
    for _ in range(FAULTS):
        first, length, extra = r.randrange(len(hours) - 48), r.choice((6, 12, 24, 48)), r.choice(sizes) * usual
        fault = hours[first : first + length]
        changed = [*hours[:first], *(model.Hour(h.at, h.kwh + extra, h.celsius) for h in fault), *hours[first + length :]]
        events = model.unusual(changed, model.Normal(changed, result.metrics["weather_helps"]))
        found += sum(any(e.first <= h.at <= e.last for e in events) for h in fault) >= length / 2
    return {
        "status": result.status, "pattern_error": round(result.metrics["pattern_error"], 3), "average_error": round(plain_error(hours), 3), "weather_helps": result.metrics["weather_helps"],
        "faults_found": found, "of": FAULTS, "stretches_a_year": result.metrics["unusual_stretches"], "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "plans_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "median_pattern_error": round(median(r["pattern_error"] for r in rows), 3),
        "median_average_error": round(median(r["average_error"] for r in rows), 3),
        "better_than_the_average": f"{sum(r['pattern_error'] < r['average_error'] for r in rows)} of {len(rows)}",
        "planted_faults_found": f"{sum(r['faults_found'] for r in rows)} of {sum(r['of'] for r in rows)}",
        "median_stretches_a_year": median(r["stretches_a_year"] for r in rows),
    }
