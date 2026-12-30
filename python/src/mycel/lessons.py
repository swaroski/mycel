"""What saved runs teach: how each solver did, what went wrong more than once,
and whether a change of settings would have done better on the same problems.
It only reads and proposes. Nothing changes a solver or its settings."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any

from pydantic import Field, ValidationError

from .core import Problem, Result, Solver, Strict

# Fewer runs than this say too little to act on.
ENOUGH = 3


class Lesson(Strict):
    """How one solver did in the saved runs."""

    solver: str
    runs: int
    solved: int
    statuses: dict[str, int]
    failed_checks: dict[str, int] = Field(default_factory=dict)
    stopped_on_time: int = 0
    median_seconds: float
    advice: list[str] = Field(default_factory=list)


def saved(folder: str | Path) -> list[tuple[Path, Result]]:
    """The runs below a folder, oldest first. A file that is no result is passed over."""
    found = []
    for path in Path(folder).glob("**/result.json"):
        try:
            found.append((path.parent, Result.model_validate_json(path.read_text("utf-8")), path.stat().st_mtime))
        except (ValidationError, UnicodeDecodeError, OSError):
            continue
    return [(p, r) for p, r, at in sorted(found, key=lambda f: (f[2], str(f[0])))]


def lessons(runs: list[Result]) -> list[Lesson]:
    by = defaultdict(list)
    for r in runs:
        by[r.solver].append(r)
    out = []
    for name, mine in sorted(by.items()):
        failed = Counter(c.name for r in mine for c in r.verification if c.required and c.passed is False)
        late = [r for r in mine if r.metrics.get("time_limited")]
        asked = Counter(q for r in mine for q in r.questions)
        impossible = Counter(tuple(sorted(c.split()[0] for c in r.record.get("problem", {}).get("constraints", []))) for r in mine if r.status == "infeasible")
        advice = []
        if len(mine) >= ENOUGH and 2 * len(late) >= len(mine):
            limit = max(float(r.record.get("run", {}).get("time_limit", 60)) for r in late)
            advice.append(f"{len(late)} of {len(mine)} runs stopped on their time limit, so better answers may exist. Try `--time-limit {2 * limit:g}`.")
        advice += [f"The check {check} failed in {n} of {len(mine)} runs. Look at what those problems have in common before you rely on this solver for them." for check, n in failed.most_common(3) if n >= 2]
        advice += [f"{n} runs were sent back with the same question: {q}" for q, n in asked.most_common(2) if n >= 2]
        advice += [f"{n} problems with the limits {', '.join(names)} had no solution. `mycel sensitivity` shows which limit to loosen." for names, n in impossible.most_common(1) if n >= 2 and names]
        out.append(Lesson(solver=name, runs=len(mine), solved=sum(r.status == "solved" for r in mine), statuses=dict(Counter(r.status for r in mine)), failed_checks=dict(failed), stopped_on_time=len(late), median_seconds=round(median(float(r.record.get("seconds", 0)) for r in mine), 3), advice=advice))
    return out


def leaning(runs: list[Result]) -> dict[str, float]:
    """A small nudge for choosing between solvers that suit a problem about
    equally well: at most 0.2 up or down, by how often each one succeeded."""
    return {e.solver: round(0.4 * (e.solved / e.runs - 0.5), 3) for e in lessons(runs) if e.runs >= ENOUGH}


class Retry(Strict):
    run: str
    before: str
    after: str
    # after minus before, for the numbers both have
    change: dict[str, float]
    same_answer: bool


def trial(solver: Solver, folder: str | Path, parameters: dict[str, Any] | None = None, time_limit: float | None = None, most: int = 10) -> list[Retry]:
    """Solves the latest saved problems of a solver again with other settings, or
    with another version of it, and compares. The saved runs stay as they are."""
    numbers = lambda m: {k: float(v) for k, v in m.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}  # noqa: E731
    mine = [(p, r) for p, r in saved(folder) if r.solver == solver.manifest.name and r.status != "needs_input"][-most:]
    out = []
    for path, old in mine:
        raw = json.loads((path / "problem.json").read_text("utf-8"))
        raw.pop("solver", None)
        problem = Problem(**raw).relative_to(path)
        problem = problem.model_copy(update={"parameters": {**problem.parameters, **(parameters or {})}})
        new = solver.solve(problem, time_limit=time_limit or float(old.record.get("run", {}).get("time_limit", 60)))
        a, b = numbers(old.metrics), numbers(new.metrics)
        out.append(Retry(run=path.name, before=old.status, after=new.status, change={k: round(b[k] - a[k], 9) for k in b if k in a and b[k] != a[k]}, same_answer=new.solution == old.solution))
    return out
