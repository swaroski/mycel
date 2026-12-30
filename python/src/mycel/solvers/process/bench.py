from __future__ import annotations

import csv
import hashlib
import os
import tempfile
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "a real event log: 23,906 repairs of home appliances with 178,078 events and 2,720 different paths (Stierle and Matzner, sp2020, Zenodo, CC BY 4.0). Compares the share of repairs that a map of 10 to 40 connections follows from start to end with that of a map of the most used connections."
SOURCE = "https://zenodo.org/api/records/3928487/files/sp2020.csv/content"
SHA256 = "57f8ece155bf8e1aba69b442192a3ae2785d3c0ea57ec4953c4eabe605cc5b4e"
CONNECTIONS = {"10 connections": 10, "20 connections": 20, "30 connections": 30, "40 connections": 40}
# "Completed: Repair of the device has been completed and it is ready for shipping", from the description on Zenodo.
RULES = "rule,activity,other,hours\nbefore,DeviceReceived,Completed,\nbefore,Transmission,Approved,\nfollowed_by,DeviceReceived,Completed,120\nonce,Completed,,\n"
AT_ONCE = 1


def cases(quick: bool) -> list[str]:
    return ["30 connections"] if quick else list(CONNECTIONS)


def log() -> Path:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "eventlogs" / "sp2020.csv"
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(SOURCE, headers={"User-Agent": "mycel"}), timeout=60) as reply:
            content = reply.read(20 << 20)
        if hashlib.sha256(content).hexdigest() != SHA256:
            raise ValueError(f"{SOURCE} is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path


def run(case: str) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        events, rules = Path(folder) / "events.csv", Path(folder) / "rules.csv"
        with log().open(newline="", encoding="utf-8") as source, events.open("w", newline="") as out:
            csv.writer(out).writerows([("case", "activity", "time", "resource"), *((r["CASE_ID"], r["ACTIVITY"], r["TIMESTAMP"], r["SERVICEPOINT"]) for r in csv.DictReader(source, delimiter=";"))])
        rules.write_text(RULES)
        began = time.perf_counter()
        r = Solver.load("process-miner").solve(Problem(datasets={"events": str(events), "rules": str(rules)}, constraints=[f"connections <= {CONNECTIONS[case]}"]), time_limit=60)
    return {
        "status": r.status, "followed": r.metrics["followed"], "most_used_follow": r.baseline["followed"], "proven_best": r.metrics["proven_optimal"], "newer_half_followed": r.solution["test"]["newer_followed"],
        "older_half_followed": r.solution["test"]["older_followed"], "breaking_rules": r.metrics["breaking_rules"], "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "all_checks_passed": all(r["status"] == "solved" for r in rows), "proven_best": f"{sum(r['proven_best'] for r in rows)} of {len(rows)}",
        "followed": round(sum(r["followed"] for r in rows) / len(rows), 3), "most_used_follow": round(sum(r["most_used_follow"] for r in rows) / len(rows), 3),
    }
