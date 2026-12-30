"""Solvers made of other solvers. A flow is a `solver.yaml` with `steps` in
place of code: each step names a solver and says where its files come from,
which is a file the user gives or a table that an earlier step made. Everything
else about it follows from the solvers it uses, and so do its checks."""

from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, ValidationError, field_validator

from .core import Candidate, Check, Constraint, DatasetSpec, Finding, Infeasible, Manifest, NeedsInput, Problem, Requirement, Solver, Strict, TooLarge, _explain, classify, raw_manifest, read_manifest, solver_folders
from .written import free

NAME = r"^[a-z][a-z0-9]{0,20}$"


class Step(Strict):
    name: str = Field(pattern=NAME)
    solver: str
    datasets: dict[str, str] = Field(description="Each role with a file of the flow, or `step.table` for what an earlier step made")
    columns: dict[str, dict[str, str]] = Field(default_factory=dict, description="For a role that takes a table, the column it needs and the one that holds it")
    constraints: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)


class Definition(Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,60}$")
    version: str = Field("1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    mycel: str = Field(">=0.1.0", pattern=r"^>=\d+\.\d+\.\d+$")
    license: str = "Apache-2.0"
    summary: str = Field(min_length=1, max_length=400)
    requires: dict[str, Requirement] = Field(default_factory=dict, description="The versions its solvers have to have, and where to get those that do not come with mycel")
    steps: list[Step] = Field(min_length=1, max_length=8)

    @field_validator("steps")
    @classmethod
    def _names(cls, steps: list[Step]) -> list[Step]:
        if len({s.name for s in steps}) != len(steps):
            raise ValueError("two steps have the same name")
        return steps


def define(raw: dict[str, Any]) -> Definition:
    try:
        return Definition(**raw)
    except (ValidationError, TypeError) as e:
        raise ValueError("; ".join(_explain(e)) if isinstance(e, ValidationError) else str(e)) from e


def _known(name: str) -> Manifest:
    """The manifest of a solver that can be a step. Flows cannot, so none can contain itself."""
    for folder in solver_folders():
        raw = raw_manifest(folder)
        if raw.get("name") == name:
            if "steps" in raw:
                raise ValueError(f"{name} is a flow itself, and a flow cannot be a step")
            return read_manifest(folder)
    raise ValueError(f"there is no solver called {name!r}")


def manifest(d: Definition) -> Manifest:
    """What the flow takes and promises, worked out from its steps."""
    datasets: dict[str, DatasetSpec] = {}
    limits: dict[str, str] = {}
    made: dict[str, Manifest] = {}
    for s in d.steps:
        m = _known(s.solver)
        for role, source in s.datasets.items():
            if role not in m.datasets:
                raise ValueError(f"step {s.name}: {s.solver} has no use for {role!r}. It takes {', '.join(m.datasets)}")
            spec = m.datasets[role]
            step, _, table = source.partition(".")
            if table:
                if step not in made or table not in made[step].outputs:
                    raise ValueError(f"step {s.name}: no step before it makes {source!r}")
                if spec.folder:
                    raise ValueError(f"step {s.name}: {role} is a folder of files, and {source} is one table")
                continue
            if not source.replace("_", "").isalpha() or source != source.lower() or not source.isascii():
                raise ValueError(f"step {s.name}: name the file {source!r} with small letters and underscores only")
            if role in s.columns:
                raise ValueError(f"step {s.name}: columns can be matched for tables from other steps, and {source} is a file")
            old = datasets.get(source)
            if old and old.folder != spec.folder:
                raise ValueError(f"{source} is one file in one step and a folder in another")
            # A file two steps read has to suit both.
            columns = list(dict.fromkeys([*(old.columns if old else []), *spec.columns]))
            datasets[source] = DatasetSpec(
                required=spec.required or bool(old and old.required), description=old.description if old else spec.description, columns=columns,
                optional_columns=[c for c in dict.fromkeys([*(old.optional_columns if old else []), *spec.optional_columns]) if c not in columns], folder=spec.folder,
            )
        if lacking := [r for r, spec in m.datasets.items() if spec.required and r not in s.datasets]:
            raise ValueError(f"step {s.name}: say where {', '.join(lacking)} comes from")
        if unknown := s.columns.keys() - s.datasets.keys():
            raise ValueError(f"step {s.name}: columns are matched for {', '.join(sorted(unknown))}, which it does not take")
        try:
            fixed = {c.name: str(c) for c in map(Constraint.parse, s.constraints)}
            Solver.load(s.solver).params(Problem(parameters=s.parameters))
        except NeedsInput as e:
            raise ValueError(f"step {s.name}: {e}") from e
        if unknown := fixed.keys() - m.constraints.keys():
            raise ValueError(f"step {s.name}: {s.solver} has no constraint called {', '.join(sorted(unknown))}")
        for name, about in m.constraints.items():
            limits[f"{s.name}_{name}"] = about + (f" This flow has {fixed[name]} unless you change it." if name in fixed else "")
        made[s.name] = m
    each = lambda key: list(dict.fromkeys(x for m in made.values() for x in getattr(m, key)))  # noqa: E731
    return Manifest(
        name=d.name, version=d.version, mycel=d.mycel, summary=d.summary, license=d.license, problem_types=["flow"], keywords=each("keywords"), objective=d.summary, datasets=datasets,
        constraints=limits, resources={"memory_mb": max(m.resources.get("memory_mb", 8192) for m in made.values())}, compute=each("compute"), optional_compute=each("optional_compute"), skills=each("skills"), outputs=made[d.steps[-1].name].outputs,
        verification=[f"{s.name}: {v}" for s in d.steps for v in made[s.name].verification], metrics=["steps", *made[d.steps[-1].name].metrics],
        agent_brief=" ".join(f"Step {s.name}: {made[s.name].agent_brief}" for s in d.steps), limitations=[f"{s.name}: {v}" for s in d.steps for v in made[s.name].limitations],
        steps=[s.model_dump() for s in d.steps],
    )


def save(raw: dict[str, Any], into: Path) -> Path:
    """Writes a flow as a solver folder, after checking that it could run."""
    d = define(raw)
    manifest(d)
    folder = into / d.name
    into.mkdir(parents=True, exist_ok=True)
    free(d.name, into, True)
    folder.mkdir(exist_ok=True)
    part = folder / ".solver.part"
    part.write_text(json.dumps(d.model_dump(), indent=2) + "\n", "utf-8")
    part.replace(folder / "solver.yaml")
    return folder


def joined(problem: Problem) -> dict[str, Any] | None:
    """A flow for a problem whose question suits a solver that lacks a file, when
    another solver can make that file from the ones given. None when one solver will
    do, or nothing fits. Tables fit by their columns, so no model has to guess."""
    known = {}
    for folder in solver_folders():
        raw = raw_manifest(folder)
        if "steps" not in raw and raw.get("name") not in known:
            try:
                known[raw.get("name")] = read_manifest(folder)
            except ValueError:
                continue
    given = problem.datasets.keys()
    needs = lambda m: {r for r, spec in m.datasets.items() if spec.required}  # noqa: E731
    # The files are left out, or the solver that takes them would always win.
    for name, _ in classify(problem.model_copy(update={"datasets": {}}))[:1]:
        last = known.get(name)
        if last is None or not (missing := needs(last) - given):
            return None
        # One shared column is too little to say that two tables mean the same.
        if len(missing) > 1 or len(wanted := set(last.datasets[role := next(iter(missing))].columns)) < 2:
            continue
        for first in known.values():
            tables = [t for t, spec in first.outputs.items() if wanted <= set(spec.columns)]
            if first.name == name or not tables or not needs(first) or not needs(first) <= given:
                continue
            limits = {n: [str(c) for c in problem.limits() if c.name in m.constraints] for n, m in (("last", last), ("first", first))}
            if len(set(limits["last"] + limits["first"])) < len(problem.constraints):
                continue  # a limit that neither knows must not get lost
            use = lambda m: {r: r for r in m.datasets if r in given}  # noqa: E731
            return {
                "name": f"{first.name}-{name}"[:60].rstrip("-"), "summary": f"{first.name} makes {role} for {name}.",
                "steps": [
                    {"name": "first", "solver": first.name, "datasets": use(first), "constraints": limits["first"]},
                    {"name": "last", "solver": name, "datasets": {**use(last), role: f"first.{tables[0]}"}, "constraints": limits["last"], "parameters": problem.parameters},
                ],
            }
    return None


class Flow(Solver):
    def __init__(self, folder: Path):
        self.folder = folder
        self.definition = define(yaml.safe_load((folder / "solver.yaml").read_text("utf-8")))
        self.steps = [(s, Solver.load(s.solver)) for s in self.definition.steps]

    def _limits(self, problem: Problem, step: Step) -> list[str]:
        """The step's own limits, with those given for this run in their place."""
        chosen = {c.name: str(c) for c in map(Constraint.parse, step.constraints)}
        for c in problem.limits():
            owner, _, name = c.name.partition("_")
            if owner == step.name:
                chosen[name] = str(c.model_copy(update={"name": name}))
        return list(chosen.values())

    def _problem(self, problem: Problem, step: Step, done: dict[str, dict[str, Any]], folder: Path) -> Problem:
        """The step's problem, with the tables it takes written out as files."""
        files = {}
        for role, source in step.datasets.items():
            made_by, _, table = source.partition(".")
            if not table:
                if source in problem.datasets:
                    files[role] = problem.datasets[source]
                continue
            rows = done.get(made_by, {}).get(table) or []
            if not rows:
                raise NeedsInput(f"{step.name}: {made_by} made no {table}, so there is nothing to go on with.")
            taken = {given: wanted for wanted, given in step.columns.get(role, {}).items()}
            if absent := [g for g in taken if g not in rows[0]]:
                raise NeedsInput(f"{step.name}: {source} has no column {', '.join(absent)}. It has {', '.join(rows[0])}.")
            # A column renamed to a name that is there already takes its place.
            keep = [c for c in rows[0] if c in taken or c not in taken.values()]
            path = folder / f"{step.name}-{role}.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                out = csv.writer(f)
                out.writerow([taken.get(c, c) for c in keep])
                out.writerows([["" if r.get(c) is None else json.dumps(r[c]) if isinstance(r[c], (dict, list)) else r[c] for c in keep] for r in rows])
            files[role] = str(path)
        return Problem(objective=problem.objective, datasets=files, constraints=self._limits(problem, step), parameters=step.parameters, seed=problem.seed)

    def prepare(self, problem: Problem, params: Strict) -> Problem:
        return problem

    def baseline(self, data: Problem) -> Candidate:
        return Candidate(name="nothing to compare a whole flow with", solution={})

    def propose(self, data: Problem, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        done: dict[str, dict[str, Any]] = {}
        rows, limited, metrics = [], False, {}
        with tempfile.TemporaryDirectory() as folder:
            for step, solver in self.steps:
                r = solver.solve(self._problem(data, step, done, Path(folder)), time_limit=seconds / len(self.steps))
                if r.status == "needs_input":
                    raise NeedsInput([f"{step.name}: {q}" for q in r.questions])
                if r.status == "too_large":
                    raise TooLarge(f"{step.name}: {r.summary}")
                if r.status == "infeasible":
                    raise Infeasible([f"In step {step.name}: {r.summary}"], r.verification)
                rows.append({"name": step.name, "solver": step.solver, "summary": r.summary, "metrics": r.metrics, "findings": [f.model_dump() for f in r.findings], "solution": r.solution})
                done[step.name], metrics, limited = r.solution, r.metrics, limited or bool(r.metrics.get("time_limited"))
                if r.status != "solved":
                    break  # nothing should be built on an answer that did not hold
        metrics = {k: v for k, v in metrics.items() if k not in ("candidate", "time_limited")}
        return [Candidate(name="every step in turn", solution={"steps": rows}, metrics={"steps": len(rows), **metrics}, time_limited=limited)]

    def check(self, problem: Problem, params: Strict, solution: dict[str, Any]) -> list[Check]:
        rows = {r["name"]: r["solution"] for r in solution["steps"]}
        missing = [s.name for s, _ in self.steps if s.name not in rows]
        out = [Check(name="steps", kind="constraint", passed=not missing, detail=f"{', '.join(missing)} did not run" if missing else f"all {len(self.steps)} steps ran, each on the files and tables named for it")]
        with tempfile.TemporaryDirectory() as folder:
            for step, solver in self.steps:
                if step.name in missing:
                    break
                mine = self._problem(problem, step, rows, Path(folder))
                out += [c.model_copy(update={"name": f"{step.name}: {c.name}"}) for c in solver.check(mine, solver.params(mine), rows[step.name])]
        return out

    def describe(self, data: Problem, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        rows = best.solution["steps"]
        return " ".join(r["summary"] for r in rows), [Finding(status=f["status"], text=f"{r['name']}: {f['text']}") for r in rows for f in r["findings"]]
