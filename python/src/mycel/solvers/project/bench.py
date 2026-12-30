from __future__ import annotations

import hashlib
import os
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "public PSPLIB project scheduling instances with 90 tasks and four shared resources (Kolisch and Sprecher, 1997), against the best finishes published with them. Lower is better."
SOURCE = "https://raw.githubusercontent.com/ScheduleOpt/benchmarks/792c35e928e7c5a5a81cc15c6621d17507565fdd/rcpsp/instances/j90/{}.rcp"
# The first instance of every third group: best known finish, SHA-256 of the file.
KNOWN = {
    "j90_1_1": (73, "c17fb88fe53f407fa8f4d74ce6659598435353f2c0f01b2a081bc4f85cec21a7"),
    "j90_4_1": (93, "a49f0a32bd88aca97d039999f909bbe82e8a4259860845a70efac7cbb8848399"),
    "j90_7_1": (88, "e3523c2bc4a6879a95e25bbff6ba0ec9146b68aba924ba47340502913a61cc0d"),
    "j90_10_1": (77, "60cd6a8497655c8acf2768fad6d959235b52d498c3ac625fa06ae96a85a41ba2"),
    "j90_13_1": (138, "08a0836c97f0ce58fabd2c568fdea71b910d6974196bcb7d33da087bee82985f"),
    "j90_16_1": (85, "91a276a6bce67ab3136507bdf9b1c00e0a673494e1d1ab6e2f9f6886a5ae1d25"),
    "j90_19_1": (98, "8ff093dc03ff40a76fd22646db57645d127844568b672af5b1cc8cbdfd1c5ca6"),
    "j90_22_1": (108, "e52e01d223af64771b7a90fb2ab5dd5bd1f342bed25e409400956200caf9c8aa"),
    "j90_25_1": (124, "8c45ebbc976a9e1ba969ebfae44f8296514cc250ac1bab27b8699f3d2688b35f"),
    "j90_28_1": (80, "5f31f0ca6508f325816d93fab4761f446e424785f1026fc7a75d0f6cb619196f"),
    "j90_31_1": (79, "2a81129d6d36da427c5856164ad84d72f26e3f03cb439c68dd41ccf0ecae5c75"),
    "j90_34_1": (83, "a17a5b82743231264bbb7c42e285ef9b0cd03c680cb7e310db37f34f0f7cbe83"),
    "j90_37_1": (110, "45541e231c0bf1770fecc0961e2d772b7a519d2414c832c2d485fc12726c49e5"),
    "j90_40_1": (95, "8b7e856171a42d5af830c8c352633cfe66a4e7f4a5245e3261a38e2527bf6dbe"),
    "j90_43_1": (99, "607ccac56e5251cf596981b12c994dffbeae4815b9e598661bc068bd14c1ed76"),
    "j90_46_1": (104, "dc33034f0158aeeb898046f9b3e52f1ae85cb52dcf2731f31aee2ca99292fd92"),
}
AT_ONCE = 1  # each search uses eight threads
SECONDS = 20


def cases(quick: bool) -> list[str]:
    return list(KNOWN)[: 3 if quick else None]


def instance(name: str) -> Path:
    """Downloaded once. The collection is CC BY-SA 4.0, so it is not shipped."""
    folder = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "psplib"
    path = folder / f"{name}.rcp"
    if not path.exists():
        with urllib.request.urlopen(SOURCE.format(name), timeout=30) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != KNOWN[name][1]:
            raise ValueError(f"{SOURCE.format(name)} is not the file this benchmark was written for")
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path


def run(case: str) -> dict:
    began = time.perf_counter()
    result = Solver.load("project-planner").solve(Problem(datasets={"rcp": str(instance(case))}), time_limit=SECONDS)
    best, got, rule = KNOWN[case][0], result.metrics.get("finish_days"), result.baseline["finish_days"]
    return {
        "status": result.status, "finish": got, "best_known": best, "above_best": None if got is None else round(got / best - 1, 4),
        "proven_here": result.metrics.get("proven_optimal"), "rule_finish": rule, "rule_above_best": round(rule / best - 1, 4), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    above = [r["above_best"] for r in rows if r["status"] == "solved"]
    return {
        "plans_that_pass_every_check": f"{len(above)} of {len(rows)}",
        "best_known_finish_reached": f"{sum(a == 0 for a in above)} of {len(rows)}",
        "proven_best_here": f"{sum(bool(r['proven_here']) for r in rows)} of {len(rows)}",
        "mean_above_best": round(sum(above) / max(1, len(above)), 4),
        "worst_above_best": max(above, default=None),
        "rule_mean_above_best": round(sum(r["rule_above_best"] for r in rows) / len(rows), 4),
        "better_than_best_known": sum(a < 0 for a in above),
    }
