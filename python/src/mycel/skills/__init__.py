"""Skills: small, versioned capabilities that solvers and agents share. A
skill is a plain function; `@skill` gives it a name others can find it by."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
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
        _SKILLS[name] = Skill(name, version, (inspect.getdoc(run) or "").split("\n\n")[0].replace("\n", " "), run)
        return run

    return register


def skills() -> dict[str, Skill]:
    """Every skill by name. Loads the modules here; each brings in a heavy
    library only when one of its skills runs."""
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
    return dict(sorted(_SKILLS.items()))
