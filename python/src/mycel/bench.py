"""Mycel Bench: runs a solver on cases with a known answer or a held-out test,
beside a conventional method. A solver's `bench.py` provides `cases(quick)`,
the names, `run(case)`, one case's row, and `ABOUT`, what the cases are."""

from __future__ import annotations

import csv
import hashlib
import importlib
import json
import os
import platform
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import __version__
from .core import Problem, Result, Solver


def solve_twice(name: str, problem: Problem, **run) -> tuple[Result, bool]:
    """A result, and whether a second run gave the same solution."""
    one, two = (Solver.load(name).solve(problem, **run) for _ in range(2))
    return one, one.record["solution_sha256"] == two.record["solution_sha256"]


def fetched(folder: str, name: str, url: str, sha: str, part: Callable[[bytes], bytes] = bytes) -> bytes:
    """A public file, or the `part` of it that never changes, downloaded once and kept. `sha` says that it is still the same."""
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / folder / name
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "mycel"}), timeout=60) as reply:
            content = part(reply.read(32 << 20))
        if hashlib.sha256(content).hexdigest() != sha:
            raise ValueError(f"{url} is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_bytes()


def solve_rows(name: str, data: dict[str, list[dict]], constraints: list[str] | None = None, parameters: dict | None = None, seconds: float = 60) -> tuple[Result, float]:
    """The result for rows that are not in files yet, and how long it took."""
    with tempfile.TemporaryDirectory() as folder:
        files = {role: str(Path(folder) / f"{role}.csv") for role in data}
        for role, rows in data.items():
            with open(files[role], "w", newline="", encoding="utf-8") as f:
                out = csv.DictWriter(f, list(rows[0]))
                out.writeheader()
                out.writerows(rows)
        began = time.perf_counter()
        r = Solver.load(name).solve(Problem(datasets=files, constraints=constraints or [], parameters=parameters or {}), time_limit=seconds)
        return r, round(time.perf_counter() - began, 1)


# 0-1 knapsacks from Jooken, Leyman and De Causmaecker (2022), "A new class of hard problem instances
# for the 0-1 knapsack problem", with the best value published beside each and the file's SHA-256.
KNAPSACKS = {
    "n_400_c_1000000_g_6_f_0.3_eps_0.001_s_100": (1002974, "35d6cf6593aec72442d6d478ce9907e0fac47d108eb0bdacab6d5c56ed13887b"),
    "n_400_c_1000000_g_2_f_0.3_eps_0.1_s_100": (606228, "f3f72a1d198d448519df1b263534ad2a84f8f88d2cd4f684fc40131c37a56749"),
    "n_400_c_1000000_g_14_f_0.2_eps_0.001_s_100": (1005209, "dea8ee3e325a4b5e9ecb502b58c181ed406c13fe9c0a5749578e395b4a337864"),
    "n_400_c_1000000_g_10_f_0.1_eps_0_s_100": (1003939, "b9d0e456892432fc976200e24596d91a097c287b7260d5bf5ac2938366d86f8e"),
    "n_400_c_1000000_g_10_f_0.1_eps_0.01_s_100": (1003782, "68c8f16a9e4c16924d70e1a7873f3ddf5e7c068736245d72367843a0c7ab4b0a"),
    "n_400_c_1000000_g_2_f_0.2_eps_0.1_s_100": (604448, "a641be07147d7d663e8050a03399973a53e7fc515c3461aeaa31d39b40bb44ff"),
}


def knapsack(name: str) -> tuple[list[tuple[int, int]], int, int]:
    """The value and weight of every item, the weight allowed and the best value there is."""
    best, sha = KNAPSACKS[name]
    url = f"https://raw.githubusercontent.com/JorikJooken/knapsackProblemInstances/df45dfade087aa3aa4ec8665e157efe362d20df7/problemInstances/{name}/test.in"
    lines = [[int(n) for n in line.split()] for line in fetched("knapsacks", f"{name}.txt", url, sha).decode().splitlines() if line.strip()]
    return [(value, weight) for _, value, weight in lines[1:-1]], lines[-1][0], best


# The capacity, weights, values and best choice of eight small knapsacks, from Burkardt's KNAPSACK_01.
SMALL = {
    "p01c": "167918ace289465acd4dd6ab6587fe10bfe54bc475ad8074b049ac358f98f9e2",
    "p01p": "1f7df0b1adf10c74dde310a90d012677bdfebf4e7a7287e13e01078eafd8d782",
    "p01s": "7a1094d86c3722e27e8e9aa6083b2f3726580a27c52ceaf12ae47cce59e2050e",
    "p01w": "170662d4a04aac573fbce5c581f1316dcd7003aaa6b68deb82bf49eac1579d41",
    "p02c": "20d2add851bf39edcc6b5e830930f962db7e19dffa2cab8610eed551eda6c302",
    "p02p": "7e3e7b597e4201cc1a6a6eeeaad9156660e256c66a9d01925b5cec8154f4d84d",
    "p02s": "9b18d453fdb030e199967de03bb2b446d53f3fa0c6c25a83175d7f66e77ff3c9",
    "p02w": "e51fd4f9375bae5d2681e9beb3de45d81a6dade39d6ba038176b6fe71f3f497b",
    "p03c": "7ef97be1c7cb2d665b8b9f75ee41270f4f8a38a7fc03a50dac4e0b8c75b03dc5",
    "p03p": "25be4fcbc1fc4eb426d9d6756206d56b01ca18ea20ba1ee4e1fafbbd358c49d1",
    "p03s": "9a51782f5426bc3eb5f5dc6f28660c736c21d006db12835dff580427241736c7",
    "p03w": "63955b4dcee94026c3f20101f03d433b05a0c3fee5e2b03e81a95b64a928cefb",
    "p04c": "7ea9844ae84eccbf55e8330640865e36c43521e45a1baec24233327aab7e6595",
    "p04p": "41cd8ad9640a841bad5c4bccdd5ac9e4b6268764bc4e987b448f09245d6fc6ff",
    "p04s": "91ceeb31ffc75257cc282dacf0f6c54d16590998225559b1d7b78d9541e2718e",
    "p04w": "178068280db47229e1cdcdd2076080ac24228aafa2b7bd1cd843340b4f2dfc6d",
    "p05c": "77a60c200656e08ac5403f38b58657ecec155293323bd5313290399b75cf1c3d",
    "p05p": "7e3d558f4f46009df2effe8173a9a9aa80ce8da8bd321c82105353bf7a3969b2",
    "p05s": "e19e05f818e1ec0e38b893e92cfa4c02f344ea7d29f1856e3d1696d8043271ab",
    "p05w": "78d82dee84ec29c68438e63d06d552d1883b94e19eebe6347ca9492dd1863134",
    "p06c": "133688d458bf650fa5dcd7475ec449f4d617bacaa8cd63dfdfa5cf620d698b91",
    "p06p": "7522e41ec6450696d459b92acfde566dfe1b8555c1a73c5aafe65f52ea88ba46",
    "p06s": "024494cad36dcc96cbbde91f2d32be568dc56e03eee0285beed209eaefa185f8",
    "p06w": "0a60479ea53d802177a7908030240173ec6a07dfc88ace92824e05d362a1f6f3",
    "p07c": "925592314026d1ddc2648e08319ba1e90b3b5f7423e337c54b70ff58b3cd033e",
    "p07p": "35a7377462a95a941ab7866bc1585ef2471c4eb76f98a62730221d6b056ed3dd",
    "p07s": "29f6a8e6a387e5efb087a936574a3ee306ae351e8acdccc07a8d5aa36ab11511",
    "p07w": "91f2bb0a147d378303caaf3788817fa4d2c8891d3e0a01bbeff9347f137b6fec",
    "p08c": "5d74b188ded2c150b450d04cdf4ccb4374eb530332cd58d2d9fc446956b1ef7e",
    "p08p": "8b9ecca8ac65871af1174e6e5c012011add571f936a26fc562c0422643002f0a",
    "p08s": "6e11c701a694a56c4d8869152c7b24a5b9eaa9cc0c8d71f4a27f1f8531833655",
    "p08w": "100ccf33182193bc05203726f7dbab4fa7b8f38927f2826c4bd3c26a43bc2efc",
}


def small_knapsack(name: str) -> tuple[list[tuple[int, int]], int, int]:
    """As `knapsack`, for `p01` to `p08`, which have 5 to 24 items."""
    url = "https://people.math.sc.edu/Burkardt/datasets/knapsack_01"
    room, weights, values, taken = ([int(n) for n in fetched("knapsack-01", f"{name}_{k}.txt", f"{url}/{name}_{k}.txt", SMALL[name + k]).split()] for k in "cwps")
    return list(zip(values, weights)), room[0], sum(v for v, t in zip(values, taken) if t)


def near_best(rows: list[dict]) -> dict:
    """For cases whose best answer is known, in `gap` as a share of it."""
    return {
        "solved": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "best_found": f"{sum(r['gap'] == 0 for r in rows)} of {len(rows)}",
        "largest_gap": max(r["gap"] for r in rows),
        "slowest_seconds": max(r["seconds"] for r in rows),
    }


def _module(name: str):
    solver = Solver.load(name)
    return importlib.import_module(type(solver).__module__.rsplit(".", 1)[0] + ".bench")


def _one(name: str, case: str) -> dict:
    return {"case": case, **_module(name).run(case)}


def _cell(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return f"{value:,.4g}" if isinstance(value, float) and abs(value) < 100 else f"{value:,.0f}" if isinstance(value, float) else str(value)


def table(rows: list[dict]) -> str:
    heads = list(dict.fromkeys(k for r in rows for k in r))
    out = ["| " + " | ".join(h.replace("_", " ") for h in heads) + " |", "|" + "---|" * len(heads)]
    return "\n".join(out + ["| " + " | ".join(_cell(r.get(h)) for h in heads) + " |" for r in rows])


def run(name: str, out: str | None = None, quick: bool = False) -> int:
    module = _module(name)
    names = module.cases(quick)
    print(f"{name}: {module.ABOUT}\n", file=sys.stderr)
    # Solvers may use several threads each, so only a few cases run at once.
    with ProcessPoolExecutor(max_workers=getattr(module, "AT_ONCE", 3)) as pool:
        rows = list(pool.map(_one, [name] * len(names), names))
    total = module.summary(rows)
    print(table(rows) + "\n\n" + "\n".join(f"{k.replace('_', ' ')}: {_cell(v)}" for k, v in total.items()))
    if out:
        found = {"solver": name, "version": Solver.load(name).manifest.version, "mycel": __version__, "about": module.ABOUT, "python": platform.python_version(), "platform": platform.platform(), "quick": quick, "model_tokens": 0, "summary": total, "cases": rows}
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(found, indent=2) + "\n", "utf-8")
    return 0
