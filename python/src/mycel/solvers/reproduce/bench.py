from __future__ import annotations

import csv
import hashlib
import math
import os
import re
import tempfile
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "numbers whose verdict is known: the table of Student's paper of 1908 with its data, certified values of the Statistical Reference Datasets of NIST (to ten digits, and again with one digit changed), the examples of the R package scrutiny for impossible means and standard deviations, and printed critical values."
SOURCE = "https://www.itl.nist.gov/div898/strd/"
FILES = {
    "univ/data/Lew": "081b231f686d01fa00247b8072909206947c8321bd62e060d9aaae5f4866c44e",
    "univ/data/Lottery": "956cb33392ee28683aa7978326fc356d1461e4a3b0e5a69d317fd481d02d6255",
    "univ/data/Mavro": "6b967538d6a607fdf30df054c6fbf4ca6bfb4fa6dc2ecbe613d4f93237a0b1dd",
    "univ/data/Michelso": "68cad435641539ca020adafb4c9a6b7fcc4fefe1d6ab8f2af8fb858d4f1b12ab",
    "univ/data/NumAcc4": "ca310dc767f5130f980f8280bbe69e26ba414a4d85a89fc11b6c767b828e5fe4",
    "anova/SiRstv": "5a4f02d7f256e18c30dcad1b81e0260bb810b5ac113f6107e06dee168d07663e",
    "anova/AtmWtAg": "5a1083c9062d3966f244bffa376fc9b033244abf86a0d0dd016af39cd71fb8a7",
    "anova/SmLs01": "ad28cac0d4fb79ffea2522b55349083bdea10f12a6f8c46cfbabcccdb4d6b896",
    "lls/data/LINKS/DATA/Norris": "5ab6906c68a9c4b2eb1661c0cd7d2a09f5a469a6d4e05b6b691f190f5f7b944f",
}
FIRST, SECOND = [0.7, -1.6, -0.2, -1.2, -0.1, 3.4, 3.7, 0.8, 0.0, 2.0], [1.9, 0.8, 1.1, 0.1, -0.1, 4.4, 5.5, 1.6, 4.6, 3.4]
# Mean, number of people, and whether whole numbers can give it.
MEANS = [("5.19", 28, 0), ("5.27", 43, 0), *((m, 28, ok) for m, ok in zip("8.97 2.61 7.26 3.64 9.26 10.46 7.39".split(), (0, 1, 0, 1, 0, 1, 1))), *((m, 40, ok) for m, ok in zip("5.90 5.71 3.50 3.82 4.61 5.24".split(), (1, 0, 1, 1, 0, 0)))]
# The spread of 7.13 is so large that every number with two decimals is possible, so there is nothing to test.
SPREADS = [("8.9", "2.81", 1), ("2.6", "2.05", 0), ("7.2", "2.89", 1), ("3.6", "3.11", 1), ("9.2", "7.13", 1), ("10.4", "2.53", 1), ("7.3", "3.14", 1)]
TABLES = [("0.050", "t=2.048; df=28"), ("0.050", "chi2=18.307; df=10"), ("0.050", "z=1.960"), ("0.050", "f=3.10; df1=3; df2=20")]
AT_ONCE = 2
YES, WAY, NO, OPEN = "matches", "matches another way", "differs", "cannot check"


def cases(quick: bool) -> list[str]:
    own = ["Student 1908", "impossible means", "impossible spreads", "critical values"]
    return own if quick else [*own, *(f.split("/")[-1] for f in FILES)]


def fetched(name: str) -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "nist-strd" / f"{name.split('/')[-1]}.dat"
    if not path.exists():
        request = urllib.request.Request(f"{SOURCE}{name}.dat", headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != FILES[name]:
            raise ValueError(f"{SOURCE}{name}.dat is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_text("latin-1")


def nist(name: str) -> tuple[list[dict], list[dict]]:
    text = fetched(name)
    rows = [line.split() for line in text.splitlines()[60:]]
    rows = [r for r in rows if r and all(re.fullmatch(r"[-+]?\d*\.?\d+", v) for v in r)]
    value = lambda pattern: float(re.search(pattern + r"\s+([-+.\dE]+)", text)[1])  # noqa: E731
    if name.startswith("univ"):
        data = [{"y": r[0]} for r in rows]
        known = [{"statistic": "mean", "value": value("ybar:")}, {"statistic": "sd", "value": value(r"n-1\)\s+s:")}]
    elif name.startswith("anova"):
        data = [{"g": r[0], "y": r[1]} for r in rows]
        known = [{"statistic": "f", "by": "g", "value": float(re.search(r"Between.*?(\S+)\s*\n", text)[1])}]
    else:
        data = [{"y": r[0], "x": r[1]} for r in rows]
        known = [{"statistic": "r", "with": "x", "value": math.sqrt(value("R-Squared"))}]
    claims = []
    for k in known:
        exact = k.pop("value")
        places = 9 - math.floor(math.log10(abs(exact)))
        for off, verdict in ((0, YES), (10.0 ** (1 - places), NO)):
            claims.append({**k, "column": "y", "reported": f"{exact + off:.{places}f}", "expected": verdict})
    return data, claims


def run(case: str) -> dict:
    data: list[dict] = []
    if case == "Student 1908":
        data = [{"first": a, "second": b, "gain": round(b - a, 1)} for a, b in zip(FIRST, SECOND)]
        claims = [{"statistic": s, "reported": v, "column": c, "with": w, "expected": e} for s, v, c, w, e in (("mean", "0.75", "first", "", YES), ("mean", "2.33", "second", "", YES), ("difference", "1.58", "second", "first", YES), ("sd", "1.70", "first", "", WAY), ("sd", "1.90", "second", "", WAY), ("sd", "1.17", "gain", "", WAY))]
    elif case == "impossible means":
        claims = [{"statistic": "mean", "reported": m, "given": f"n={n}; items=1", "expected": YES if ok else NO} for m, n, ok in MEANS]
    elif case == "impossible spreads":
        claims = [{"statistic": "sd", "reported": sd, "given": f"n=25; mean={m}; items=1", "expected": OPEN if sd == "7.13" else YES if ok else NO} for m, sd, ok in SPREADS]
    elif case == "critical values":
        claims = [{"statistic": "p", "reported": p, "given": g, "expected": YES} for p, g in TABLES]
    else:
        data, claims = nist(next(f for f in FILES if f.endswith(f"/{case}")))
    began = time.perf_counter()
    with tempfile.TemporaryDirectory() as folder:
        files = {"claims": [{"claim": f"claim {i}", "column": "", "with": "", "by": "", "given": "", **{k: v for k, v in c.items() if k != "expected"}} for i, c in enumerate(claims)], "data": data}
        for name, rows in files.items():
            if rows:
                with (Path(folder) / f"{name}.csv").open("w", newline="") as f:
                    out = csv.DictWriter(f, list(rows[0]), restval="")
                    out.writeheader()
                    out.writerows(rows)
        r = Solver.load("research-reproducer").solve(Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n, rows in files.items() if rows}))
    right = sum(a["verdict"] == b["expected"] for a, b in zip(r.solution.get("claims", []), claims))
    return {"status": r.status, "claims": len(claims), "right": right, "differ": sum(c["expected"] == NO for c in claims), "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    return {"claims": sum(r["claims"] for r in rows), "right_verdicts": sum(r["right"] for r in rows), "slowest_seconds": max(r["seconds"] for r in rows)}
