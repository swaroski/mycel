"""Mycel Bench: runs a solver on cases with a known answer or a held-out test,
beside a conventional method. A solver's `bench.py` provides `cases(quick)`,
the names, `run(case)`, one case's row, and `ABOUT`, what the cases are."""

from __future__ import annotations

import importlib
import json
import platform
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import __version__
from .core import Problem, Result, Solver


def solve_twice(name: str, problem: Problem, **run) -> tuple[Result, bool]:
    """A result, and whether a second run gave the same solution."""
    one, two = (Solver.load(name).solve(problem, **run) for _ in range(2))
    return one, one.record["solution_sha256"] == two.record["solution_sha256"]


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
