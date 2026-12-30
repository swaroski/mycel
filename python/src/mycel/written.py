"""Solvers written in the web app, as one JSON object: the manifest, and the text
of each file. They become ordinary solver folders, whose code runs like any other."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError

from .core import Manifest, Strict, _explain, described, raw_manifest, solver_folders

FILES = re.compile(r"(solver|check|model)\.py|example/(problem\.yaml|[A-Za-z0-9][\w-]{0,60}\.csv)")
MAX_BYTES = 1 << 20


class Written(Strict):
    manifest: Manifest
    files: dict[str, str] = Field(description="`solver.py`, and if used `check.py`, `model.py`, `example/problem.yaml` and its CSV files")


def free(name: str, beside: Path, steps: bool) -> None:
    """Whether a flow, or a solver with code, may be saved under this name in `beside`."""
    for other in solver_folders():
        raw = raw_manifest(other)
        # The sandbox shows one folder under two paths, so the folders are compared and not their names.
        if raw.get("name") == name and not (other.name == name and other.parent.samefile(beside) and ("steps" in raw and bool(raw["steps"])) == steps):
            raise ValueError(f"{name} is the name of another solver")


def write(raw: dict[str, Any], into: Path, beside: Path | None = None) -> Path:
    """Writes the folder and loads the solver once, which runs its code. `beside`
    is where the folder will end up, if that is not `into`."""
    try:
        w = Written(**raw)
    except (ValidationError, TypeError) as e:
        raise ValueError("; ".join(_explain(e)) if isinstance(e, ValidationError) else str(e)) from e
    m = w.manifest
    if m.steps or not m.entry.startswith("solver:"):
        raise ValueError("the entry has to name a class in solver.py, as in solver:Mine")
    if wrong := [n for n in w.files if not FILES.fullmatch(n)]:
        raise ValueError(f"{wrong[0]!r} is not a file a solver written here can have")
    if sum(len(t.encode()) for t in w.files.values()) > MAX_BYTES:
        raise ValueError("the files are larger than 1 MB together")
    for name, text in w.files.items():
        if name.endswith(".py"):
            try:
                tree = ast.parse(text)
            except SyntaxError as e:
                raise ValueError(f"{name}, line {e.lineno}: {e.msg}") from e
            if name == "solver.py" and m.entry.split(":")[1] not in {n.name for n in tree.body if isinstance(n, ast.ClassDef)}:
                raise ValueError(f"solver.py has no class called {m.entry.split(':')[1]}")
    if "solver.py" not in w.files:
        raise ValueError("there is no solver.py")
    into.mkdir(parents=True, exist_ok=True)
    free(m.name, beside or into, False)
    folder = into / m.name
    if folder.exists():
        raise ValueError(f"{folder} exists already")
    (folder / "example").mkdir(parents=True)
    for name, text in {"solver.yaml": json.dumps(m.model_dump(exclude={"steps"}), indent=2) + "\n", **w.files}.items():
        (folder / name).write_text(text, "utf-8")
    if why := described(folder, m)["missing"]:
        raise ValueError(f"it does not load: {why}")
    return folder
