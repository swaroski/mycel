from __future__ import annotations

import csv
import hashlib
import os
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np

from mycel.core import Problem, Solver

ABOUT = "a job training trial of the 1970s (LaLonde, 1986). The trial drew lots, so its answer is known, and the solver has to find it with people from two surveys in place of the trial's own control group. Then invented data in which the effect is known."
SOURCE = "https://users.nber.org/~rdehejia/data/"
FILES = {
    "nswre74_treated": "e7b742fe0ff07a0f45e129b4ff108bb9611cd83d53604732c48a8a0a3e20eda3",
    "nswre74_control": "a1364cea459d953dc691a667d99194b4ad335d6d550354fe23a5d2dc58d729b5",
    "psid_controls": "73ffcdd8feb7f965f8e1de9bfdb80a095542c7a95ce7f56b2e2b2a9716e858cc",
    "cps_controls": "dce640066f8bcdf447864b158b2cb0390bd3f8d6cbe3a27576a06926477d51f8",
}
COLUMNS = ["treated", "age", "education", "black", "hispanic", "married", "no_degree", "earned_1974", "earned_1975", "earned_1978"]
TRIALS = {"trial, its own controls": "nswre74_control", "trial, PSID survey": "psid_controls", "trial, CPS survey": "cps_controls"}
DRAWS = 100


def cases(quick: bool) -> list[str]:
    return [*TRIALS][:2] if quick else [*TRIALS, "drawn, all recorded", "drawn, one cause hidden", "drawn, change against change"]


def fetched(name: str) -> np.ndarray:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "lalonde" / f"{name}.txt"
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(f"{SOURCE}{name}.txt", headers={"User-Agent": "mycel"}), timeout=60) as reply:
            content = reply.read(1 << 23)
        if hashlib.sha256(content).hexdigest() != FILES[name]:
            raise ValueError(f"{SOURCE}{name}.txt is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return np.array([[float(v) for v in line.split()] for line in path.read_text("ascii").splitlines()])


def solved(kind: str, head: list[str], rows, **parameters) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"{kind}.csv"
        with path.open("w", newline="") as out:
            csv.writer(out).writerows([head, *rows])
        r = Solver.load("effect-finder").solve(Problem(datasets={kind: str(path)}, parameters=parameters))
    return {"status": r.status, **({} if not r.solution else {k: r.metrics[k] for k in ("effect", "low", "high", "plain_difference")}), "effects": r.solution.get("effects", [])}


def trial(case: str) -> dict:
    treated, own = fetched("nswre74_treated"), fetched("nswre74_control")
    r = solved("records", COLUMNS, np.vstack([treated, fetched(TRIALS[case])]).tolist(), outcome="earned_1978", placebo="earned_1975")
    warned = any(e["what"].startswith("placebo") and (e["low"] > 0 or e["high"] < 0) for e in r.pop("effects"))
    return {**{k: round(v) if isinstance(v, float) else v for k, v in r.items()}, "trial_says": round(float(treated[:, 9].mean() - own[:, 9].mean())), "placebo_warns": warned}


def drawn(case: str) -> dict:
    rng, inside, off, plain, failed = np.random.default_rng(7), 0, [], [], 0
    for _ in range(DRAWS):
        if "against" in case:
            unit, trend = rng.normal(100, 15, 30), rng.normal(0, 4, 8).cumsum()
            on = unit + rng.normal(0, 8, 30) > 105
            if on.sum() < 3 or (~on).sum() < 3:
                continue
            rows = [[f"u{u}", q, int(on[u] and q >= 5), unit[u] + trend[q] + rng.normal(0, 5) + 6 * (on[u] and q >= 5)] for u in range(30) for q in range(8)]
            r, truth = solved("panel", ["unit", "period", "treated", "outcome"], rows), 6.0
        else:
            x = rng.normal(0, 1, (600, 3))
            t = rng.random(600) < 1 / (1 + np.exp(1.2 - 0.7 * x[:, 0] - 0.5 * x[:, 1] ** 2 * 0.5 - 0.6 * x[:, 2]))
            y = 10 + 2 * x[:, 0] + x[:, 1] ** 2 + 1.5 * x[:, 2] + rng.normal(0, 2, 600) + 3 * t
            seen = x[:, :2] if "hidden" in case else x
            r, truth = solved("records", ["treated", "outcome", *(f"x{j}" for j in range(seen.shape[1]))], np.c_[t, y, seen].tolist()), 3.0
        if r["status"] != "solved":
            failed += 1
            continue
        inside += r["low"] <= truth <= r["high"]
        off.append(abs(r["effect"] - truth))
        plain.append(abs(r["plain_difference"] - truth))
    return {"status": "solved" if not failed else f"{failed} not solved", "drawn": len(off), "ranges_that_hold": f"{inside} of {len(off)}", "off_by": round(float(np.mean(off)), 3), "plain_difference_off_by": round(float(np.mean(plain)), 3)}


def run(case: str) -> dict:
    began = time.perf_counter()
    return {**(trial(case) if case in TRIALS else drawn(case)), "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    surveys = [r for r in rows if "trial_says" in r and "own" not in r["case"]]
    return {
        "surveys_whose_range_holds_the_trials_answer": f"{sum(r['low'] <= r['trial_says'] <= r['high'] for r in surveys)} of {len(surveys)}",
        "off_the_trial_by": [abs(r["effect"] - r["trial_says"]) for r in surveys], "plain_difference_off_by": [abs(r["plain_difference"] - r["trial_says"]) for r in surveys],
        **{r["case"]: r["ranges_that_hold"] for r in rows if "drawn" in r},
    }
