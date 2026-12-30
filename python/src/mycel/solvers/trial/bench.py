from __future__ import annotations

import csv
import hashlib
import itertools
import os
import re
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np

from mycel.core import Problem, Solver

ABOUT = "28 two-level designs from the handbook of NIST (after Box, Hunter and Hunter), compared by the number of effects of low order that coincide, and orthogonal designs for factors with three levels."
SOURCE = "https://www.itl.nist.gov/div898/handbook/pri/section3/eqns/"
FILES = {
    "2to3m1": "042787fc55e6b559ba6ec5d895a8fb41517f103b3c31de850524ceffbb0bda6d",
    "2to4m1": "5e420d4737dfceb6351ad108e1b57aec6a0df50d04856b36d9633ca5111b7266",
    "2to5m1": "39d3bb41a497d41b44bc75f9a34f0c3b8d2f13d7bdf2206311ae38777a1d5e80",
    "2to5m2": "8955946a5c5f07fb0d55d42483016f2c55ac3a4f8fcdc8c6ece50515883226f3",
    "2to6m1": "8d67614598ecea9e886ef79a01db50df6b47dcadf3c5117046390cbf35192f47",
    "2to6m2": "677b1e94566d25c57f53a05de4aa2eba35a4aa5dd02b62275266b178908beb4d",
    "2to6m3": "d354434bae2f08abcf0fa3d66aa4d083db64449627633e0748cb70247050d0bc",
    "2to7m1": "9bb0882b13a9c4e3832b6defbd5424bbca367ae0424e2617e94d1586720462a0",
    "2to7m2": "1912c7a6d1478e60efe70242c269168f21ae05d368e07a4683277ded7294bf51",
    "2to7m3": "23d7885c349d22e15ee240b075bd1985ccba67621f606ebe0081cc578c8839e8",
    "2to7m4": "0a0b525888c53587abda309ae0bc02dbe0455db77d4f1cd40031a31777c8c15a",
    "2to8m1": "124ee80aefa49098801deae1ee835e437cd029d0e47c5d1b28cd66ac9ccb7cf0",
    "2to8m2": "d06ec8b31f65308bd44856fd0eb368aba6ade378c99a83b36a6ad1df6955b448",
    "2to8m3": "6798ecac6d8c1f2d29ad17301907a2736f1ebebd339efe5f847d626b446e38ca",
    "2to8m4": "e71c5bbea4f062268bb7fa4a33f5710634aef28fc1e946a70cb408784ca68b91",
    "2to9m2": "34fa68df88c215dc2a6080835c34bc223a3b9d5307cc3327ab35b8ba337c38cf",
    "2to9m3": "a4249afc0f166d81f0a18edf2989ae184699d37a44617a50843a46948613636d",
    "2to9m4": "43ac9172771b5a45d2ddc4a6ee0effafe6337586640e4ee9d79fdb413f59e042",
    "2to9m5": "f4104bdbe8325ed91ec6044b5df3dc5ef097bd100841681f7e180fdc97066ed1",
    "2to10m3": "e5b2f24163f34908d46c7c1bb89c9d1d253278f4beb098c62421311892719513",
    "2to10m4": "acbda077fabaa43a446d7058eaecc099f658cb7767edb8b64157e315f28933d9",
    "2to10m5": "e0d78265904d3f7543bc1a9950a1e370aad91e6630c418d62cabae5afa31e5b3",
    "2to10m6": "5a532f79c0ec3dc1960d963c67556152d1bd62ea4d5c49c580ecae373c2bb26f",
    "2to11m4": "c0dbee1298a8e29d4c1023794ba5bc6828e93ed059b5a69358799d5d26e85693",
    "2to11m5": "bcb714d8aeba254ce2f586951234d16216164d0062b4d39a2de6f5ee7f1f6159",
    "2to11m6": "0b27dc302ef95eb8f2d7903bc113cb133b7d0e9beaf05514a53cf4de7968b9b4",
    "2to11m7": "e6077a9e4f189d5a490bef003b0d830c3f10e6b4083990244139aea8c13b3351",
    "2to15m11": "14c4df7dbc8ed924c697571ddd058833247a689cdc1289ac5511e97db4accdd8",
}
# Taguchi's L9 and L18, and the 12 runs of Plackett and Burman, measure every effect as well as any design can.
BALANCED = {"four factors with three levels in 9 runs": ([3] * 4, 9), "one with two and seven with three levels in 18 runs": ([2] + [3] * 7, 18), "eleven factors with two levels in 12 runs": ([2] * 11, 12)}
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return ["2to7m4", "2to9m4"] if quick else [*FILES, *BALANCED]


def fetched(name: str) -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "nist-designs" / f"{name}.txt"
    if not path.exists():
        request = urllib.request.Request(f"{SOURCE}{name}.txt", headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != FILES[name]:
            raise ValueError(f"{SOURCE}{name}.txt is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_text("latin-1")


def published(name: str) -> np.ndarray:
    k = int(re.match(r"2to(\d+)m", name)[1])
    rows = [line.split() for line in fetched(name).splitlines()]
    return np.array([[int(v) for v in r] for r in rows if len(r) == k and all(re.fullmatch(r"[+-]1", v) for v in r)])


def words(x: np.ndarray) -> list[int]:
    """How many groups of 3, 4 and 5 factors always multiply to the same sign."""
    return [sum(abs(int(np.prod(x[:, list(g)], axis=1).sum())) == len(x) for g in itertools.combinations(range(x.shape[1]), n)) for n in (3, 4, 5)]


def run(case: str) -> dict:
    began, known = time.perf_counter(), published(case) if case in FILES else None
    levels, runs = BALANCED[case] if known is None else ([2] * known.shape[1], len(known))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "factors.csv"
        with path.open("w", newline="") as out:
            csv.writer(out).writerows([("factor", "levels", "kind"), *((f"f{i}", ";".join("abc"[:n]), "category") for i, n in enumerate(levels))])
        result = Solver.load("experiment-designer").solve(Problem(datasets={"factors": str(path)}, constraints=[f"runs <= {runs}"]))
    row = {"status": result.status, "runs": result.metrics.get("runs"), "design": result.metrics.get("candidate"), "efficiency": result.metrics.get("efficiency")}
    if known is not None and result.status == "solved":
        mine = words(np.array([[1 if r[f"f{i}"] == "b" else -1 for i in range(len(levels))] for r in result.solution["runs"]]))
        row |= {"coincide": str(mine), "published": str(words(known)), "verdict": "same" if mine == words(known) else "better" if mine < words(known) else "worse"}
    return {**row, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    known, balanced = [r for r in rows if "verdict" in r], [r for r in rows if r["case"] in BALANCED]
    out = {f"{v}_as_published" if v == "same" else f"{v}_than_published": sum(r["verdict"] == v for r in known) for v in ("same", "better", "worse")}
    return out | ({"balanced_designs_found": f"{sum(r['efficiency'] == 1 for r in balanced)} of {len(balanced)}"} if balanced else {}) | {"solved": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}"}
