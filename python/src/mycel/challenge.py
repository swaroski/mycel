"""Challenges: a problem for solvers to compete on, judged on files they never see.

A challenge is a folder with `challenge.json`, the public problem in `public/` and
the hidden ones in `hidden/`. A solver enters by solving all of them. Another
solver, the judge, reads each answer as if it came from elsewhere, so an entry
cannot pass by its own word."""

from __future__ import annotations

import json
import random
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from .core import NeedsInput, Problem, Solver, Strict, digest
from .prove import _where, variations
from .scenarios import anonymous, as_answer

HIDDEN = 5


class Challenge(Strict):
    title: str
    judge: str = Field(description="The solver whose checks decide, one that can check an answer from elsewhere")
    goal: str = Field(description="The number of the judge that ranks the entries")
    better: Literal["lower", "higher"] = "lower"
    seconds: float = Field(20.0, gt=0, le=300, description="For each problem")
    names: str = Field("", description="Which names were replaced, and which text is as it was")
    # What the judge's own solver reached on each hidden problem.
    reference: list[float] = Field(default_factory=list)
    simple: float | None = Field(None, description="How far the judge's simple way is behind that, on average")

    def behind(self, value: float, i: int) -> float:
        gap = (value - self.reference[i]) / max(1e-9, abs(self.reference[i]))
        return gap if self.better == "lower" else -gap


class Entry(Strict):
    solver: str
    version: str
    # Of the hidden problems, how many answers kept every limit.
    passed: int
    problems: int
    # The goal against the judge's own answer, averaged over the problems it passed. 0 is as good, below 0 better.
    behind: float | None
    gaps: list[float | None] = Field(description="The same for each problem")
    seconds: float
    repeatable: bool
    failures: list[str] = Field(default_factory=list)


def _copy(problem: Problem, folder: Path) -> None:
    folder.mkdir(parents=True)
    names = {}
    for role, path in problem.datasets.items():
        names[role] = role + Path(path).suffix.lower()
        shutil.copyfile(path, folder / names[role])
    (folder / "problem.json").write_text(problem.model_copy(update={"datasets": names, "answer": ""}).model_dump_json(), "utf-8")


def create(folder: Path, title: str, judge: Solver, goal: str, better: str, problem: Problem, hidden: list[Problem], secret: int, seconds: float = 20.0, hide_names: bool = False) -> Challenge:
    """Makes the folder. Without hidden problems it draws some from the public one,
    by changing its numbers and rows. `secret` decides how, so it stays with
    whoever sets the challenge."""
    if judge.manifest.answer is None:
        raise NeedsInput(f"{judge.manifest.name} cannot check an answer from elsewhere, so it cannot be the judge.")
    if (folder / "challenge.json").exists():
        raise NeedsInput(f"{folder} is a challenge already.")
    own = judge.solve(problem, time_limit=seconds)
    if not own.verified:
        raise NeedsInput(f"The judge does not solve the problem itself: {own.summary}")
    if not isinstance(own.metrics.get(goal), (int, float)):
        raise NeedsInput(f"{judge.manifest.name} has no number called {goal}. It has {', '.join(k for k, v in own.metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool))}.")
    drawn = folder / "drawn"
    drawn.mkdir(parents=True)
    names = ""
    if hide_names:
        if hidden:
            raise NeedsInput("Names can only be replaced when the hidden problems are drawn from the public one.")
        try:
            problem, changed, stay = anonymous(judge, problem, drawn / "names", seconds)
        except NeedsInput:
            shutil.rmtree(drawn)
            raise
        names = f"Names are made up in {', '.join(changed)}." if changed else "No names could be replaced."
        names += f" Some words stay because the solver reads a meaning in them: {'; '.join(stay)}." if stay else ""
        names += " Numbers, dates and places on a map are real."
    tried = hidden or [p for _, p in variations(problem, drawn, 4 * HIDDEN, random.Random(secret))]
    kept, reference, simple = 0, list[float](), list[Any]()
    for p in tried:
        r = judge.solve(p, time_limit=seconds)
        # A change that moves nothing would only ask the public problem again.
        if r.verified and (hidden or float(r.metrics[goal]) not in (float(own.metrics[goal]), *reference)):
            _copy(p, folder / "hidden" / str(kept))
            reference.append(float(r.metrics[goal]))
            simple.append(r.baseline.get(goal))
            kept += 1
        elif hidden and not r.verified:
            raise NeedsInput(f"The judge does not solve one of the hidden problems: {r.summary}")
        if kept == HIDDEN and not hidden:
            break
    if kept >= 2:
        _copy(problem, folder / "public")
    shutil.rmtree(drawn)
    if kept < 2:
        raise NeedsInput("Too few changed versions of this problem have an answer. Loosen its limits, or give hidden problems of your own.")
    made = Challenge(title=title, judge=judge.manifest.name, goal=goal, better=better, seconds=seconds, names=names, reference=reference)
    if all(isinstance(v, (int, float)) for v in simple):
        made.simple = round(sum(made.behind(float(v), i) for i, v in enumerate(simple)) / kept, 6)
    (folder / "challenge.json").write_text(made.model_dump_json(indent=2), "utf-8")
    return made


def enter(folder: Path, solver: Solver, on_step: Callable[[str], None] | None = None, why: bool = False) -> Entry:
    """Runs a solver on every hidden problem, the first one twice. What it reports
    names no hidden file and quotes no hidden value, unless `why` asks for the
    reasons, which is for practice."""
    with tempfile.TemporaryDirectory() as away:
        return _enter(folder, Path(away), solver, on_step, why)


def _enter(folder: Path, away: Path, solver: Solver, on_step: Callable[[str], None] | None, why: bool) -> Entry:
    c = load(folder)
    judge, failures, spent, same = Solver.load(c.judge), [], 0.0, True
    gaps: list[float | None] = [None] * len(c.reference)

    def fail(i: int, what: str, reason: str) -> None:
        failures.append(f"problem {i + 1}: {what}" + (f" ({reason[:500]})" if why and reason else ""))

    for i in range(len(gaps)):
        if on_step:
            on_step(f"problem {i + 1} of {len(c.reference)}")
        problem = Problem.from_file(folder / "hidden" / str(i) / "problem.json")
        # MINIMAL: the entry sees a copy, away from the challenge, but it runs with your permissions. An entry
        # that means harm needs a separate computer or container.
        shutil.copytree(folder / "hidden" / str(i), away / str(i))
        given = Problem.from_file(away / str(i) / "problem.json")
        # Settings are the judge's own. An entry only gets those that it has too.
        given = given.model_copy(update={"parameters": {k: v for k, v in given.parameters.items() if k in solver.Params.model_fields}})
        began = time.perf_counter()
        try:
            r = solver.solve(given, time_limit=c.seconds)
            spent += time.perf_counter() - began
            if i == 0:
                same = digest(solver.solve(given, time_limit=c.seconds).solution) == digest(r.solution)
        except Exception as e:  # noqa: BLE001  an entry that crashes has failed this problem
            fail(i, f"it crashed with {type(e).__name__}", _where(e, solver.folder))
            continue
        text = as_answer(judge, r.solution) if r.solution else ""
        if not text:
            fail(i, f"it gave no table with {', '.join(judge.manifest.answer.columns)}" if r.solution else f"it ended as {r.status}", "; ".join(r.questions) or r.summary)  # type: ignore[union-attr]
            continue
        verdict = judge.solve(problem.model_copy(update={"answer": text}), time_limit=1)
        if verdict.status != "solved":
            broken = [x for x in verdict.verification if x.required and not x.passed]
            fail(i, f"the answer breaks {', '.join(x.name for x in broken) or 'the form of an answer'}", "; ".join([x.detail for x in broken] or verdict.questions))
            continue
        gaps[i] = round(c.behind(float(verdict.metrics[c.goal]), i), 6)
    m, behind = solver.manifest, [g for g in gaps if g is not None]
    return Entry(solver=m.name, version=m.version, passed=len(behind), problems=len(gaps), gaps=gaps, behind=round(sum(behind) / len(behind), 6) if behind else None, seconds=round(spent, 2), repeatable=same, failures=failures)


def ranked(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Most problems passed first, then the better answers, then a repeatable one, then the faster."""
    return sorted(entries, key=lambda e: (-e["passed"], e["behind"] if e["behind"] is not None else float("inf"), not e["repeatable"], e["seconds"]))


def load(folder: Path) -> Challenge:
    try:
        return Challenge.model_validate_json((folder / "challenge.json").read_text("utf-8"))
    except (FileNotFoundError, NotADirectoryError):
        raise NeedsInput(f"{folder} holds no challenge.json.") from None


def board(folder: Path) -> list[dict[str, Any]]:
    path = folder / "entries.json"
    return ranked(json.loads(path.read_text("utf-8"))) if path.exists() else []


def keep(folder: Path, entry: Entry) -> None:
    """An entry of the same name and version replaces its earlier one."""
    old = [e for e in board(folder) if (e["solver"], e["version"]) != (entry.solver, entry.version)]
    (folder / "entries.json").write_text(json.dumps(ranked([*old, entry.model_dump()]), indent=2), "utf-8")
