from __future__ import annotations

import csv
import hashlib
import math
import os
import re
import tempfile
import urllib.request
from pathlib import Path

import numpy as np

from mycel.core import Problem, Solver

ABOUT = "five measured data sets of the American standards institute NIST, whose best constants and their errors are certified to ten digits, each written as a model of change. Then invented machines with known constants, half of which change during the last quarter."
SOURCE = "https://www.itl.nist.gov/div898/strd/nls/data/LINKS/DATA/"
FILES = {
    "Misra1a": "9d3194d537d9a6bbf92eb819504070923a1885d0191f40b6b3aaeedd130b98e2",
    "Misra1b": "dd27e310f787dcbc2addc50b9f8e5e3b82155f732926898b1858e4d08eead6a8",
    "Rat43": "36f08908d0f09b1d075e3701ca567701535c58ac0d795ff68fb3c04e172c2c5d",
    "MGH17": "75edb5522ee639794ae1f0d0f4a1e3638e963c6854888b853e1f45cea3c2f4d7",
    "Lanczos3": "bc998624541c49fedee08346ee2c1d495741c4ea1dd15c052d7c743ab3cf0efe",
}
# start and rate of each quantity, `y` is what was read, and the bounds of the constants.
MODELS = {
    "Misra1a": ({"y": ("b1 * (1 - exp(-b2 * first))", "b2 * (b1 - y)")}, {"b1": (50, 600), "b2": (1e-4, 2e-3)}),
    "Misra1b": ({"y": ("b1 * (1 - (1 + b2 * first / 2)^-2)", "b1 * b2 * (1 + b2 * time / 2)^-3")}, {"b1": (50, 900), "b2": (1e-4, 2e-3)}),
    "Rat43": ({"y": ("b1 / (1 + exp(b2 - b3 * first))^(1 / b4)", "b3 / b4 * y * (1 - (y / b1)^b4)")}, {"b1": (300, 1500), "b2": (0.5, 15), "b3": (0.1, 2), "b4": (0.2, 4)}),
    "MGH17": ({"slow": ("b2", "-b4 * slow"), "fast": ("b3", "-b5 * fast"), "y": ("b1 + b2 + b3", "-b4 * slow - b5 * fast")}, {"b1": (0, 1), "b2": (0.1, 4), "b3": (-4, -0.1), "b4": (0.002, 0.018), "b5": (0.018, 0.1)}),
    "Lanczos3": ({"a": ("b1", "-b2 * a"), "b": ("b3", "-b4 * b"), "c": ("b5", "-b6 * c"), "y": ("b1 + b3 + b5", "-b2 * a - b4 * b - b6 * c")}, {"b1": (0.01, 0.4), "b2": (0.1, 2), "b3": (0.2, 3), "b4": (2, 4), "b5": (0.5, 4), "b6": (4, 8)}),
}
DRAWS = 24


def cases(quick: bool) -> list[str]:
    return [*MODELS][:1] if quick else [*MODELS, *(f"machines {i}" for i in range(4))]


def fetched(name: str) -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "nist-nls" / f"{name}.dat"
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(f"{SOURCE}{name}.dat", headers={"User-Agent": "mycel"}), timeout=60) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != FILES[name]:
            raise ValueError(f"{SOURCE}{name}.dat is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_text("ascii")


def write(folder: Path, name: str, head: list[str], rows) -> str:
    with (folder / f"{name}.csv").open("w", newline="") as out:
        csv.writer(out).writerows([head, *rows])
    return str(folder / f"{name}.csv")


def solved(equations, constants, readings, head, inputs=None, **parameters):
    with tempfile.TemporaryDirectory() as folder:
        at = Path(folder)
        files = {"equations": write(at, "equations", ["quantity", "start", "rate"], equations), "constants": write(at, "constants", ["constant", "value", "low", "high"], constants), "readings": write(at, "readings", head, readings)}
        if inputs:
            files["inputs"] = write(at, "inputs", *inputs)
        return Solver.load("digital-twin").solve(Problem(datasets=files, parameters=parameters))


def certified(name: str) -> dict:
    lines = fetched(name).splitlines()
    known = {m[1]: (float(m[2]), float(m[3])) for line in lines if (m := re.match(r"\s*(b\d)\s*=\s*\S+\s+\S+\s+(\S+)\s+(\S+)\s*$", line))}
    start = max(i for i, line in enumerate(lines) if line.startswith("Data:"))
    points = sorted((float(x), float(y)) for y, x in (line.split()[:2] for line in lines[start + 1:] if line.strip()))
    equations, bounds = MODELS[name]
    r = solved([(q, *f) for q, f in equations.items()], [("first", points[0][0], "", ""), *((c, "", *b) for c, b in bounds.items())], points, ["time", "y"])
    if not r.solution:
        return {"status": r.status, "off": None, "why": r.summary}
    got = {c["constant"]: c for c in r.solution["constants"]}
    z = 1.959964
    # In errors of the certified values, so that constants of any size compare. 1 would be as far off as the data allow anyway.
    return {"status": r.status, "off": max(abs(got[c]["value"] - v) / e for c, (v, e) in known.items()), "range_ratio": [round((got[c]["high"] - got[c]["low"]) / (2 * z * e), 3) for c, (_, e) in known.items()], "constants": {c: got[c]["value"] for c in known}}


def machines(block: int) -> dict:
    held = asked = told = false = inside = 0
    better = []
    for k in range(DRAWS // 4):
        rng = np.random.default_rng([block, k])
        t = np.arange(0, 80.1, 1.0)
        power = np.clip(np.interp(t, np.arange(0, 81, 8), rng.uniform(0, 1, 11)), 0, 1).round(3)
        heat, loss, slow = rng.uniform(4, 12), rng.uniform(0.1, 0.4), rng.uniform(0.05, 0.3)
        changes = k % 2 == 1
        x, y, rows = 20.0, 20.0, []
        for i, at in enumerate(t):
            rows.append((at, round(x + rng.normal(0, 0.4), 2), round(y + rng.normal(0, 0.4), 2)))
            now = loss * (0.5 if changes and at >= 61 else 1)
            for s in range(50):
                p = np.interp(at + s / 50, t, power)
                x, y = x + (heat * p - now * (x - 20)) / 50, y + slow * (x - y) / 50
        r = solved([("core", "20", "heat * power - loss * (core - 20)"), ("shell", "20", "slow * (core - shell)")], [("heat", "", 1, 20), ("loss", "", 0.02, 1), ("slow", "", 0.01, 1)], rows, ["time", "core", "shell"], (["time", "power"], list(zip(t, power))))
        if r.status != "solved":
            return {"status": r.status, "off": None, "why": r.summary}
        if changes:
            told += r.metrics["drift"]
        else:
            false += r.metrics["drift"]
            got = {c["constant"]: c for c in r.solution["constants"]}
            held += sum(got[c]["low"] <= v <= got[c]["high"] for c, v in (("heat", heat), ("loss", loss), ("slow", slow)))
            asked += 3
            inside += r.metrics["inside_range"]
            better.append(r.metrics["test_error"] / r.metrics["no_change_error"])
    return {"status": "solved", "held": held, "asked": asked, "changed_noticed": told, "false_alarms": false, "inside_range": inside / len(better), "error_against_no_change": float(np.mean(better))}


def run(case: str) -> dict:
    row = machines(int(case.split()[1])) if case.startswith("machines") else certified(case)
    return {"case": case, **{k: round(v, 5) if isinstance(v, float) and math.isfinite(v) else v for k, v in row.items()}}


def summary(rows: list[dict]) -> dict:
    nist, drawn = [r for r in rows if "off" in r], [r for r in rows if "held" in r]
    out = {"certified_sets_solved": f"{sum(r['status'] == 'solved' for r in nist)} of {len(nist)}", "furthest_from_a_certified_value_in_its_errors": max((r["off"] for r in nist if r["off"] is not None), default=None)}
    if drawn:
        each = sum(r["asked"] for r in drawn) // 3
        out |= {"true_constant_in_the_95_range": f"{sum(r['held'] for r in drawn)} of {sum(r['asked'] for r in drawn)}", "changed_machines_noticed": f"{sum(r['changed_noticed'] for r in drawn)} of {each}", "false_alarms": f"{sum(r['false_alarms'] for r in drawn)} of {each}", "miss_against_saying_nothing_changes": round(sum(r["error_against_no_change"] for r in drawn) / len(drawn), 3)}
    return out
