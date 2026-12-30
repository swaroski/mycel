"""How much the answer depends on each limit: solves the problem again with one
limit at a time a little tighter and a little looser, and compares."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from pydantic import Field

from .core import Constraint, NeedsInput, Problem, Solver, Status, Strict

CHANGES = (-0.2, -0.1, 0.1, 0.2)


class Trial(Strict):
    """One solve with one limit changed."""

    limit: str
    given: float
    tried: float
    status: Status
    # Numbers of the answer, and how far each is from the answer to the problem as given.
    metrics: dict[str, float] = Field(default_factory=dict)
    change: dict[str, float] = Field(default_factory=dict)
    # A search that stopped on its time limit can differ for that reason alone.
    time_limited: bool = False


class Sensitivity(Strict):
    solver: str
    status: Status
    metrics: dict[str, float]
    time_limited: bool
    trials: list[Trial]


def values(limit: Constraint, changes: Iterable[float] = CHANGES) -> list[float]:
    """The values to try. A share close to 1 moves by a part of what is missing
    to 1, since 10% more than 98% means nothing. A whole number stays whole."""
    v, found = limit.value, []
    for c in changes:
        if 0.5 < v < 1:
            new = 1 - (1 - v) * (1 - c)
        elif v == int(v):
            step = round(v * c)
            new = v + (step or (1 if c > 0 else -1))
        else:
            new = v * (1 + c)
        new = round(new, 12)
        if new != v and new >= 0 and new not in found:
            found.append(new)
    return sorted(found)


def _numbers(metrics: dict[str, Any]) -> dict[str, float]:
    return {k: float(v) for k, v in metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


def sensitivity(solver: Solver, problem: Problem, changes: Iterable[float] = CHANGES, time_limit: float = 60.0, on_trial: Callable[[Trial], None] | None = None) -> Sensitivity:
    """Every trial passes through the same checks as an ordinary solve."""
    limits = problem.limits()
    if not limits:
        raise NeedsInput("There is no limit to vary. Give at least one constraint.")
    first = solver.solve(problem, time_limit=time_limit)
    if first.status == "needs_input":
        raise NeedsInput(first.questions)
    base, trials = _numbers(first.metrics), []
    for i, limit in enumerate(limits):
        for value in values(limit, changes):
            moved = [str(limit.model_copy(update={"value": value})) if j == i else c for j, c in enumerate(problem.constraints)]
            r = solver.solve(problem.model_copy(update={"constraints": moved}), time_limit=time_limit)
            found = _numbers(r.metrics)
            trials.append(Trial(limit=f"{limit.name} {limit.op}", given=limit.value, tried=value, status=r.status, metrics=found, change={k: round(found[k] - base[k], 9) for k in found if k in base}, time_limited=bool(r.metrics.get("time_limited"))))
            if on_trial:
                on_trial(trials[-1])
    return Sensitivity(solver=solver.manifest.name, status=first.status, metrics=base, time_limited=bool(first.metrics.get("time_limited")), trials=trials)
