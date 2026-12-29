from __future__ import annotations

import csv
import hashlib
import os
import tempfile
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "public tables with real or planted errors and their corrected versions, from the Raha error detection project (Mahdavi et al., 2019). Higher is better."
SOURCE = "https://raw.githubusercontent.com/BigDaMa/raha/7be1334b8c7bbdac3f47ef514fb3e1e8c5fc181c/datasets/{}/{}.csv"
# SHA-256 of the spoiled and of the corrected table.
KNOWN = {
    "hospital": ("dbc5575b915fe8b5e0ac6dc6172f38ba91e611fdb76d09a8f4a81cb7ea9925ac", "ea3ee44998455c0b491750c348509de176c758a3bbf58e4530c0a136bb248b4b"),
    "flights": ("1b5c1afa10aa0e7c20fd7e14d05c56772715b2771aa0f5fa67ed1709e1eecd46", "0acfcfd8985b06fdd363965c9e8d9522c43e7589a93d79ae7dc311e1c37fdf3b"),
    "beers": ("7110bf4931a9445a1675e544d6c996817c739136239f8a2b02e088c7ec0a1f68", "373227df59ad197e154dd5149125789e415019535c7223355e9486ee1b3b93de"),
    "movies_1": ("bed752115dd0a5925ea36db443ff6835d10a5a8d2f549299535b14f8ac324316", "22a84e70d153d809341c55cf8e8154beebe1836456f617bf8277b953a762bfca"),
    "rayyan": ("7e25e6db262b0c72ca2d9735d5959599cf5a582e1c705459507c7b45d0d1d174", "23159f43c0706782388ed8957ad0c74eb7b88bc98f34d65bd49296e186d4673f"),
    "tax": ("8dd3429ec4791b2ed1a688c308a57a9f3d1a94f77d1f4e98294a67273270b973", "201290927ae92e65b3940d776b3df5b4d953c5dfd9abb231715a2e65ecca87b0"),
}
# The rules were adjusted while looking at mistakes in all of these, so this
# measures the kinds of damage they contain and not tables of another kind.
# Of the 200,000 rows of tax, 20,000 are measured.
PART = {"tax": (100_000, 20_000)}


def cases(quick: bool) -> list[str]:
    return list(KNOWN)[: 3 if quick else None]


def table(name: str, kind: str) -> list[list[str]]:
    """Downloaded once. Raha is Apache 2.0, and the tables come from other public sources, so none is shipped."""
    folder = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "raha"
    path = folder / f"{name}-{kind}.csv"
    if not path.exists():
        with urllib.request.urlopen(SOURCE.format(name, kind), timeout=60) as reply:
            content = reply.read(1 << 25)
        if hashlib.sha256(content).hexdigest() != KNOWN[name][kind == "clean"]:
            raise ValueError(f"{SOURCE.format(name, kind)} is not the file this benchmark was written for")
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.reader(f))


def same(a: str, b: str) -> bool:
    """7.0 and 7 are one number, and so are 07880 and 7880. Some corrected tables only write them differently."""
    try:
        return a == b or float(a) == float(b)
    except ValueError:
        return False


def run(case: str) -> dict:
    dirty, clean = table(case, "dirty"), table(case, "clean")
    if case in PART:
        first, count = PART[case]
        dirty, clean = ([t[0], *t[1 + first : 1 + first + count]] for t in (dirty, clean))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"{case}.csv"
        with path.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(dirty)
        began = time.perf_counter()
        result = Solver.load("data-quality").solve(Problem(datasets={"table": str(path)}))
        took = time.perf_counter() - began
    wrong = {(i, j) for i, (a, b) in enumerate(zip(dirty, clean)) for j, (x, y) in enumerate(zip(a, b)) if i and not same(x, y)}
    at = {c.strip(): j for j, c in enumerate(dirty[0])}
    done = [((r["row"] - 1, at[r["column"]]), r) for r in result.solution["repairs"]]
    good = {cell for cell, r in done if same(r["after"], clean[cell[0]][cell[1]])}
    sure = [cell for cell, r in done if r["confidence"] == "certain"]
    p, q = len(good) / max(1, len(done)), len(good & wrong) / max(1, len(wrong))
    return {
        "status": result.status, "cells": len(dirty[0]) * (len(dirty) - 1), "wrong_cells": len(wrong), "repairs": len(done), "right": len(good),
        "precision": round(p, 3), "recall": round(q, 3), "f1": round(2 * p * q / max(1e-9, p + q), 3),
        "only_format": len(sure), "only_format_right": round(sum(c in good for c in sure) / len(sure), 3) if sure else None, "seconds": round(took, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "plans_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "mean_precision": round(sum(r["precision"] for r in rows) / len(rows), 3),
        "mean_recall": round(sum(r["recall"] for r in rows) / len(rows), 3),
    }
