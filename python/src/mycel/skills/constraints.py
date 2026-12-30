from __future__ import annotations

from mycel.core import NeedsInput, Problem

from . import skill


@skill("constraints.at_most", "1.0.0")
def at_most(problem: Problem) -> dict[str, float]:
    """The limits of a problem in which every limit is the most of something.
    Asks again about one that is given the other way round or below zero."""
    if ask := [f"Give {c.name} as `{c.name} <= number`, with a number that is not negative." for c in problem.limits() if c.op != "<=" or c.value < 0]:
        raise NeedsInput(ask)
    return {c.name: c.value for c in problem.limits()}


@skill("constraints.broken", "1.0.0")
def broken(problem: Problem, values: dict[str, float]) -> list[str]:
    """The limits of a problem that the given values do not keep. A limit
    without a value counts as broken, since nobody has checked it."""
    out = []
    for c in problem.limits():
        if c.name not in values:
            out.append(f"{c} was not measured")
        elif not c.holds(values[c.name], 1e-6 * max(1.0, abs(c.value))):
            out.append(f"{c.name} is {values[c.name]:.10g}, and the limit is {c}")
    return out
