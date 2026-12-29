from __future__ import annotations

import hashlib
import os
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "public university timetables from track 3 of the 2007 timetabling competition, 45 seconds each, against the best penalties listed on opthub.uniud.it. Lower is better."
SOURCE = "https://raw.githubusercontent.com/iolab-uniud/cb-ctt/9cb3eb63040241fd1954ba49abcaba64461702f6/instances/comp/{}.ectt"
# Every third instance: best known penalty on 2026-12-29, SHA-256 of the file.
KNOWN = {
    "comp01": (5, "fb5101c01bf3d2b0de3ac634cab9c087bd23f43f39f0c543aea94840ba144868"),
    "comp04": (35, "50352e543a840b2a13016f3c7bd94744edc9f54e1ed524ee3a96fc48abb29e12"),
    "comp07": (6, "5d18ef1fede21c259c811d621e972b53ca00aa069b0428b7334dc92b7e8f8894"),
    "comp10": (4, "214f05651960c72925a9aa706faa40aadaeba6fc6f5cfeca6779d258deec0041"),
    "comp13": (59, "02d4db89f312690707dc6b76ed867f321a84990d9b344349a641e199f2d8088a"),
    "comp16": (18, "b7226be0fd86a7a1801b8bd4a5f3c05e07e16a3a00740b31a3590ea9739c41ad"),
    "comp19": (57, "298497da23ae206dfe5ad6ba9590c89683caedcba8893676339cb0f1b0b0c1cf"),
}
AT_ONCE = 1  # each search uses eight threads
SECONDS = 45


def cases(quick: bool) -> list[str]:
    return list(KNOWN)[: 1 if quick else None]


def instance(name: str) -> Path:
    """Downloaded once. Published by Ceschia, Da Ros, Di Gaspero and Schaerf under CC BY 4.0."""
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "cb-ctt" / f"{name}.ectt"
    if not path.exists():
        with urllib.request.urlopen(SOURCE.format(name), timeout=30) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != KNOWN[name][1]:
            raise ValueError(f"{SOURCE.format(name)} is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path


def run(case: str) -> dict:
    began = time.perf_counter()
    result = Solver.load("timetable-planner").solve(Problem(datasets={"ectt": str(instance(case))}), time_limit=SECONDS)
    return {
        "status": result.status, "penalty": result.metrics.get("penalty"), "best_known": KNOWN[case][0], "proven_here": result.metrics.get("proven_optimal"),
        "by_hand_penalty": result.baseline["penalty"], "by_hand_left_out": result.baseline["lessons_left_out"], "lessons": result.metrics.get("lessons"), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    done = [r for r in rows if r["status"] == "solved"]
    return {
        "plans_that_pass_every_check": f"{len(done)} of {len(rows)}",
        "best_known_penalty_reached": f"{sum(r['penalty'] <= r['best_known'] for r in done)} of {len(rows)}",
        "total_penalty": sum(r["penalty"] for r in done),
        "total_best_known": sum(r["best_known"] for r in done),
    }
