"""Skills: small, versioned capabilities that solvers and agents share. A
skill is a plain function; `@skill` gives it a name others can find it by. A
solver that someone publishes can bring skills for others in its `skills.py`,
named after it, as in `route-cleaner.distance`."""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import pkgutil
import sys
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Skill:
    name: str
    version: str
    about: str
    run: Callable


_SKILLS: dict[str, Skill] = {}


def skill(name: str, version: str) -> Callable[[Callable], Callable]:
    def register(run: Callable) -> Callable:
        # A package can only add names of its own, so it cannot stand in for another's skill.
        root = run.__module__.partition(".")[0]
        if root.startswith("mycel_solver_") and not root.startswith("mycel_solver_" + name.partition(".")[0].replace("-", "_") + "_"):
            raise ValueError(f"the skill {name} has to be named after the solver it comes with")
        _SKILLS[name] = Skill(name, version, (inspect.getdoc(run) or "").split("\n\n")[0].replace("\n", " "), run)
        return run

    return register


def load(name: str) -> Callable:
    """The function behind a name such as `graphs.circles`. Brings in only its module."""
    module = name.partition(".")[0]
    if name not in _SKILLS and module.isidentifier() and not module.startswith("_") and importlib.util.find_spec(f"{__name__}.{module}"):
        importlib.import_module(f"{__name__}.{module}")
    if name not in _SKILLS and "-" in module:
        _bring(module)
    if name not in _SKILLS:
        raise KeyError(f"there is no skill called {name!r}. `mycel skills` lists them")
    return _SKILLS[name].run


def _bring(solver: str) -> None:
    """Loads the skills that come with a solver someone added. Runs its code."""
    from mycel.core import _package, skill_packages

    if solver in skill_packages():
        importlib.import_module(f"{_package(solver)[2]}.skills")


def skills() -> dict[str, Skill]:
    """Every skill by name. Loads the modules here; each brings in a heavy
    library only when one of its skills runs."""
    for module in pkgutil.iter_modules(__path__):
        if not module.name.startswith("_"):
            importlib.import_module(f"{__name__}.{module.name}")
    from mycel.core import skill_packages

    for solver in skill_packages():
        try:
            _bring(solver)
        except Exception as e:  # noqa: BLE001 - one that is broken must not hide the others
            print(f"the skills of {solver} do not load: {e}", file=sys.stderr)
    return dict(sorted(_SKILLS.items()))
