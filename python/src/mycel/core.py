"""The contracts every solver is written against, and the lifecycle that runs one.

A solver proposes candidate solutions. A separate `check` step, which sees only
the original input files and the solution as plain JSON, decides whether each
one holds. A result is `solved` only when every required check passed.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
import platform
import re
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from importlib import metadata
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import __version__
from .compute import ENGINES, PROGRAMS, require

BUILTIN = Path(__file__).parent / "solvers"
_CONDITION = re.compile(r"^([a-z_][a-z0-9_]*) (==|!=|>=|<=|>|<|in) (.+)$")
_CONSTRAINT = re.compile(r"^\s*([a-z][a-z0-9_]*)\s*(>=|<=|==)\s*(-?\d+(?:\.\d+)?)\s*(%?)\s*$")


class NeedsInput(Exception):
    """The problem cannot be solved as stated. Says what to add or fix."""

    def __init__(self, questions: str | Iterable[str]):
        self.questions = [questions] if isinstance(questions, str) else list(questions)
        super().__init__("; ".join(self.questions))


class TooLarge(Exception):
    """The problem is bigger than the solver can finish in reasonable time."""


class Infeasible(Exception):
    """No solution meets every hard constraint. `reasons` say which clash."""

    def __init__(self, reasons: list[str], checks: list[Check] | None = None, solution: dict | None = None):
        self.reasons, self.checks, self.solution = reasons, checks or [], solution or {}
        super().__init__("; ".join(reasons))


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Constraint(Strict):
    name: str
    op: Literal[">=", "<=", "=="]
    value: float

    @classmethod
    def parse(cls, text: str) -> Constraint:
        found = _CONSTRAINT.match(text)
        if not found:
            raise NeedsInput(f"Constraint {text!r} is not of the form `name >= number`.")
        name, op, value, percent = found.groups()
        return cls(name=name, op=op, value=float(value) / (100 if percent else 1))

    def holds(self, value: float, tolerance: float = 1e-9) -> bool:
        if self.op == ">=":
            return value >= self.value - tolerance
        if self.op == "<=":
            return value <= self.value + tolerance
        return abs(value - self.value) <= tolerance

    def __str__(self) -> str:
        return f"{self.name} {self.op} {self.value:.15g}"


class Problem(Strict):
    """What to solve. `datasets` maps a role the solver knows to a file. Given
    as a list, each file's name without its extension is its role."""

    objective: str = ""
    datasets: dict[str, str] = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    seed: int = 0
    answer: str = Field("", description="An answer from elsewhere, as a table. The solver then checks it instead of giving its own")

    @field_validator("datasets", mode="before")
    @classmethod
    def _roles(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            roles = {Path(str(p)).stem: str(p) for p in value}
            if len(roles) != len(value):
                raise ValueError("two datasets have the same file name; give them as a mapping of role to file")
            return roles
        return value

    @field_validator("parameters", mode="after")
    @classmethod
    def _plain(cls, value: dict[str, Any]) -> dict[str, Any]:
        # YAML turns 2025-01-31 into a date. Runs are saved as JSON, so keep its text.
        return json.loads(json.dumps(value, default=str))

    @classmethod
    def from_file(cls, path: str | Path) -> Problem:
        """Reads a YAML or JSON problem. Its dataset paths are relative to it."""
        path = Path(path)
        try:
            raw = yaml.safe_load(path.read_text("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as e:
            raise NeedsInput(f"{path} is not valid YAML or JSON: {e}") from e
        if not isinstance(raw, dict):
            raise NeedsInput(f"{path} does not describe a problem.")
        raw.pop("solver", None)
        try:
            return cls(**raw).relative_to(path.parent)
        except ValidationError as e:
            raise NeedsInput(_explain(e)) from e

    def relative_to(self, base: Path) -> Problem:
        return self.model_copy(update={"datasets": {role: str(base / p) for role, p in self.datasets.items()}})

    def limits(self) -> list[Constraint]:
        return [Constraint.parse(c) for c in self.constraints]

    def limit(self, name: str) -> Constraint | None:
        return next((c for c in self.limits() if c.name == name), None)


class Check(Strict):
    """One verification step. `passed` is None when it could not be run, which
    never counts as passing."""

    name: str
    kind: Literal["constraint", "independent", "evidence", "backtest", "simulation", "cross_solver", "optimality", "baseline"]
    passed: bool | None
    detail: str
    required: bool = True


class Finding(Strict):
    """One thing the result says, and how far it can be relied on."""

    status: Literal["verified", "estimate", "assumption", "uncertain", "unverified"]
    text: str


class Candidate(Strict):
    """One way to solve the problem. `score` is comparable between candidates
    of one problem, lower is better."""

    name: str
    solution: dict[str, Any]
    metrics: dict[str, bool | int | float | str | None] = Field(default_factory=dict)
    score: float = 0.0
    checks: list[Check] = Field(default_factory=list)
    # The search ended on its time limit, so another run may differ.
    time_limited: bool = False

    @property
    def verified(self) -> bool:
        required = [c for c in self.checks if c.required]
        return bool(required) and all(c.passed for c in required)


Severity = Literal["low", "medium", "high", "critical"]


class Detected(Strict):
    """Something in a checked answer that somebody has to deal with. `kind` and
    `subject` together say which one it is, so a later run finds the same one again."""

    kind: str
    subject: str
    text: str
    department: str
    certainty: Literal["confirmed", "suspected", "opportunity"]
    severity: Severity = "medium"
    amount: float | None = None
    due: str | None = None
    fix: str | None = None
    # It happened once and stays in the files, so finding it again says nothing about the fix.
    past: bool = False
    entities: list[dict[str, str]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    rows: int = 1


class Related(Strict):
    """Two things that a row of an input file connects, such as an invoice and its supplier."""

    subject: dict[str, str]
    relation: str
    object: dict[str, str]
    table: str
    line: int


Status = Literal["solved", "unverified", "infeasible", "needs_input", "too_large"]


class Result(Strict):
    status: Status
    solver: str
    summary: str
    solution: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    baseline: dict[str, Any] = Field(default_factory=dict)
    verification: list[Check] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    problems: list[Detected] = Field(default_factory=list)
    relations: list[Related] = Field(default_factory=list)
    alternatives: list[Candidate] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    record: dict[str, Any] = Field(default_factory=dict)

    @property
    def verified(self) -> bool:
        return self.status == "solved"

    def save(self, folder: str | Path) -> Path:
        """Writes the result with copies of its inputs, so `replay` and
        `reverify` need nothing else."""
        folder = Path(folder)
        (folder / "inputs").mkdir(parents=True, exist_ok=True)
        inputs = {}
        for role, item in self.record.get("inputs", {}).items():
            source = Path(item["path"])
            # Under its own name, since an answer can quote a file by it.
            kept = f"inputs/{role}" if source.is_dir() else f"inputs/{role}/{source.name}"
            (folder / "inputs" / role).mkdir(exist_ok=True)
            if source.is_dir():
                for file in sorted(p for p in source.iterdir() if p.is_file()):
                    (folder / kept / file.name).write_bytes(file.read_bytes())
            else:
                (folder / kept).write_bytes(source.read_bytes())
            inputs[role] = kept
        problem = {**self.record.get("problem", {}), "datasets": inputs, "solver": self.solver}
        (folder / "problem.json").write_text(json.dumps(problem, indent=2) + "\n", "utf-8")
        (folder / "result.json").write_text(self.model_dump_json(indent=2) + "\n", "utf-8")
        from .skills.reports import page

        (folder / "report.html").write_text(page(self), "utf-8")
        return folder


class DatasetSpec(Strict):
    required: bool = True
    description: str
    columns: list[str] = Field(default_factory=list)
    optional_columns: list[str] = Field(default_factory=list)
    folder: bool = Field(False, description="Takes a folder of files instead of one file")


class OutputSpec(Strict):
    """A table in the solution that another solver can take as a file."""

    description: str
    columns: list[str] = Field(default_factory=list, description="Left out when they are those of the file it came from")


class Detects(Strict):
    """Which rows of an output table are problems for somebody to deal with. Texts can
    name columns, as in `{service} costs more`. A condition is `column == value`, with
    `==`, `!=`, `<`, `>`, `<=`, `>=` or `in`, and the value can be a field of the answer."""

    department: str = Field(min_length=1, max_length=40)
    kind: str
    subject: str = Field(description="What it is about, the same in every run")
    text: str
    only: list[str] = Field(default_factory=list, description="Every one has to hold, or the row is no problem")
    certain: bool | list[str] = Field(True, description="The conditions under which a problem is confirmed and no mere suspicion, or true or false for all")
    opportunity: bool = Field(False, description="Something to gain, and nothing that went wrong")
    past: bool = Field(False, description="It happened once and stays in the files, such as a step that was skipped. Finding it again then does not mean that the fix failed")
    severity: dict[Severity, list[str]] = Field(default_factory=dict, description="When a problem is not of medium severity. The worst that holds counts")
    amount: str | None = Field(None, description="The column with the money at stake")
    due: str | None = Field(None, description="The column with the day by which it has to be dealt with")
    entities: dict[str, str] = Field(default_factory=dict, description="What is affected, as its type and column")
    fix: dict[str, str] = Field(default_factory=dict, description="What usually solves it, by kind, or under `any`")

    @field_validator("only", "certain", "severity")
    @classmethod
    def _readable(cls, given: Any) -> Any:
        for text in [c for group in given.values() for c in group] if isinstance(given, dict) else given if isinstance(given, list) else []:
            if not _CONDITION.match(text):
                raise ValueError(f"{text!r} is not a condition such as `amount > 100`")
        return given


class Relation(Strict):
    """What a row of an input table connects: `{invoice: invoice_id}` is an invoice
    whose name is in the column invoice_id."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    table: str
    from_: dict[str, str] = Field(alias="from", min_length=1, max_length=1)
    is_: str = Field(alias="is", pattern=r"^[A-Z][A-Z_]{1,30}$")
    to: dict[str, str] = Field(min_length=1, max_length=1)


MOST_RELATIONS = 5000


def relate(manifest: Manifest, problem: Problem) -> list[Related]:
    """What the input tables say about what belongs together, each pair once with the
    line that says so first."""
    found: dict[tuple[str, ...], Related] = {}
    for table in dict.fromkeys(r.table for r in manifest.relations):
        path = problem.datasets.get(table)
        if not path or not Path(path).is_file():
            continue
        with open(path, newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file)
            reader.fieldnames = [h.strip().lower() for h in reader.fieldnames or []]
            for row in reader:
                for r in manifest.relations:
                    (a, this), (b, that) = next(iter(r.from_.items())), next(iter(r.to.items()))
                    one, other = (row.get(this) or "").strip(), (row.get(that) or "").strip()
                    if r.table == table and one and other and (key := (a, one, r.is_, b, other)) not in found and len(found) < MOST_RELATIONS:
                        found[key] = Related(subject={"type": a, "name": one}, relation=r.is_, object={"type": b, "name": other}, table=table, line=reader.line_num)
    return list(found.values())


class _Row(dict):  # type: ignore[type-arg]
    def __missing__(self, column: str) -> str:
        return ""


def _holds(conditions: list[str], row: dict[str, Any], solution: dict[str, Any]) -> bool:
    for text in conditions:
        column, op, wanted = _CONDITION.match(text).groups()  # type: ignore[union-attr]
        value: Any = row.get(column)
        if value is None:
            return False
        if op == "in":
            if str(value) not in [w.strip() for w in wanted.split(",")]:
                return False
            continue
        other: Any = solution[wanted] if isinstance(solution.get(wanted), (str, int, float)) else wanted
        try:
            value, other = float(value), float(other)
        except ValueError:
            value, other = str(value), str(other)
        if not {"==": value == other, "!=": value != other, ">=": value >= other, "<=": value <= other, ">": value > other, "<": value < other}[op]:
            return False
    return True


def detect(manifest: Manifest, solution: dict[str, Any]) -> list[Detected]:
    """The problems in a checked answer, as the manifest says under `detects`. Rows
    of one kind about one subject are one problem."""
    found: dict[tuple[str, str], Detected] = {}
    for table, d in manifest.detects.items():
        for row in solution.get(table) or []:
            if not _holds(d.only, row, solution):
                continue
            named = _Row({k: f"{v:,.2f}" if isinstance(v, float) else v for k, v in row.items()})
            kind, subject = d.kind.format_map(named).strip(), d.subject.format_map(named).strip()
            amount = abs(float(row[d.amount])) if d.amount and row.get(d.amount) not in (None, "") else None
            if same := found.get((kind, subject)):
                same.rows += 1
                same.amount = round((same.amount or 0) + amount, 2) if amount is not None else same.amount
                if len(same.evidence) < 50:
                    same.evidence.append({"table": table, "row": row})
                continue
            certainty = "opportunity" if d.opportunity else "confirmed" if d.certain is True or (d.certain and _holds(d.certain, row, solution)) else "suspected"
            severity = next((s for s in ("critical", "high", "medium", "low") if s in d.severity and _holds(d.severity[s], row, solution)), "medium")
            fix = d.fix.get(kind, d.fix.get("any"))
            found[kind, subject] = Detected(
                kind=kind, subject=subject, text=" ".join(d.text.format_map(named).split()), department=d.department, certainty=certainty, severity=severity, past=d.past,
                amount=None if amount is None else round(amount, 2), due=str(row[d.due]) if d.due and row.get(d.due) else None, fix=fix and fix.format_map(named),
                entities=[{"type": t, "name": str(row[c])} for t, c in d.entities.items() if row.get(c) not in (None, "")], evidence=[{"table": table, "row": row}],
            )
    return sorted(found.values(), key=lambda p: -(p.amount or 0))


class Requirement(Strict):
    """Another solver that this one uses, and where to get it if it is not there."""

    version: str = Field(description="The versions that suit, as `>=1.2.0` or `>=1.2.0, <2.0.0`", pattern=r"^(>=|<=|==|<|>)\d+\.\d+\.\d+(, ?(>=|<=|==|<|>)\d+\.\d+\.\d+)*$")
    source: str = Field("", description="As `mycel install` takes it, `github:owner/repository/folder@version`")

    def suits(self, version: str) -> bool:
        mine = _version(version)
        test = {">=": mine.__ge__, "<=": mine.__le__, "==": mine.__eq__, "<": mine.__lt__, ">": mine.__gt__}
        return all(test[re.match(r"[<>=]+", part)[0]](_version(part)) for part in self.version.replace(" ", "").split(","))  # type: ignore[index]


class Manifest(Strict):
    """`solver.yaml`, the package specification."""

    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,60}$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    mycel: str = Field(description="Lowest mycel version it works with, as `>=x.y.z`", pattern=r"^>=\d+\.\d+\.\d+$")
    summary: str
    area: str = Field("Other", min_length=1, max_length=40, description="The heading it is listed under, such as Money or Transport and places")
    entry: str = Field("", pattern=r"^([a-z_][a-z0-9_]*:[A-Za-z_][A-Za-z0-9_]*)?$")
    steps: list[dict[str, Any]] = Field(default_factory=list, description="In a flow, the solvers it runs in turn, in place of an entry")
    license: str = "Apache-2.0"
    requires: dict[str, Requirement] = Field(default_factory=dict, description="Other solvers it uses, by name")
    problem_types: list[str]
    keywords: list[str] = Field(default_factory=list)
    objective: str
    datasets: dict[str, DatasetSpec]
    constraints: dict[str, str] = Field(default_factory=dict, description="Limits that no answer may break")
    preferences: dict[str, str] = Field(default_factory=dict, description="What it tries for and gives up where it has to")
    outputs: dict[str, OutputSpec] = Field(default_factory=dict)
    detects: dict[str, Detects] = Field(default_factory=dict, description="The output tables whose rows are problems to deal with")
    relations: list[Relation] = Field(default_factory=list, description="What the input tables say about what belongs together")
    answer: DatasetSpec | None = Field(None, description="The table of an answer from elsewhere, for a solver that can check one")
    compute: list[str] = Field(default_factory=list)
    optional_compute: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    strategies: dict[str, str] = Field(default_factory=dict, description="The ways it tries, by the names its answers give them. The first is the simple one that the others are compared with")
    verification: list[str]
    metrics: list[str]
    resources: dict[str, Annotated[int, Field(gt=0)]] = Field(default_factory=dict, description="The most it gets on a server: `memory_mb`, `seconds` and `processors`")
    permissions: dict[str, bool] = Field(default_factory=lambda: {"network": False, "write_files": False})
    agent_brief: str = Field(description="What an AI agent should know before it calls this solver")
    limitations: list[str]

    @field_validator("compute", "optional_compute")
    @classmethod
    def _known(cls, engines: list[str]) -> list[str]:
        if unknown := [e for e in engines if e not in ENGINES and e not in PROGRAMS]:
            raise ValueError(f"mycel does not know {', '.join(unknown)}. It knows {', '.join([*ENGINES, *PROGRAMS])}")
        return engines


def _explain(e: ValidationError) -> list[str]:
    return [f"{'.'.join(str(p) for p in err['loc']) or 'problem'}: {err['msg']}" for err in e.errors()]


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def raw_manifest(folder: Path) -> dict[str, Any]:
    """The file as it is, or nothing where it cannot be read."""
    try:
        raw = yaml.safe_load((folder / "solver.yaml").read_text("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def read_manifest(folder: Path) -> Manifest:
    try:
        raw = yaml.safe_load((folder / "solver.yaml").read_text("utf-8"))
        if "steps" in raw:
            from . import flow

            return flow.manifest(flow.define(raw))
        found = Manifest(**raw)
        if not found.entry:
            raise ValueError("it needs an entry or steps")
        return found
    except (ValueError, yaml.YAMLError, TypeError) as e:
        raise ValueError(f"{folder / 'solver.yaml'} is not a valid solver manifest: {e}") from e


def installed_root() -> Path:
    """Where `mycel install` keeps solvers."""
    return Path(os.environ.get("MYCEL_HOME") or Path.home() / ".local" / "share" / "mycel") / "solvers"


def solver_roots() -> list[Path]:
    """Folders of solver folders: the installed ones, then `MYCEL_SOLVERS`."""
    extra = [Path(p).resolve() for p in os.environ.get("MYCEL_SOLVERS", "").split(os.pathsep) if p]
    return [r for r in dict.fromkeys([installed_root(), *extra]) if r.is_dir()]


def lacking(raw: dict[str, Any]) -> list[tuple[str, Requirement, str | None]]:
    """What a manifest asks for that is not here, with the version that is, if another one is."""
    if not isinstance(asked := raw.get("requires") or {}, dict):
        raise ValueError("requires maps the names of solvers to a version and a source")
    here = {r["name"]: str(r.get("version")) for r in map(raw_manifest, reversed(solver_folders())) if "name" in r} if asked else {}
    needs = {str(name): Requirement(**r) if isinstance(r, dict) else Requirement(version=r) for name, r in asked.items()}
    return [(name, r, here.get(name)) for name, r in needs.items() if name not in here or not r.suits(here[name])]


def solver_folders() -> list[Path]:
    """Built-in solvers first, so nothing installed later can take their names."""
    roots = [BUILTIN, *solver_roots()]
    return [f.parent for root in roots for f in sorted(root.glob("*/solver.yaml"))]


def _read() -> list[tuple[Path, Manifest, str | None]]:
    """Every solver with its manifest, and what is wrong with it. One that was
    added and cannot be read must not hide the others."""
    out = []
    for folder in solver_folders():
        try:
            out.append((folder, read_manifest(folder), None))
        except ValueError as e:
            if folder.parent == BUILTIN:
                raise
            blank = Manifest(name="unreadable", version="0.0.0", mycel=">=0.0.0", summary="It cannot be read.", datasets={}, problem_types=[], objective="", verification=[], metrics=[], agent_brief="", limitations=[])
            out.append((folder, blank.model_copy(update={"name": folder.name}), str(e)))
    return out


def _package(name: str) -> tuple[Path, Manifest, str]:
    """Finds a solver, makes sure that it may be used, and gives the name its
    folder is imported under. Runs none of its code."""
    folder = Path(name) if (Path(name) / "solver.yaml").is_file() else None
    if folder is None:
        # By the raw name: to read a flow is to load its steps, which leads back here.
        folder = next((f for f in solver_folders() if raw_manifest(f).get("name") == name), None)
    if folder is None:
        raise LookupError(f"no solver is called {name!r}; there are: {', '.join(m.name for m in catalogue())}")
    manifest = read_manifest(folder)
    if _version(manifest.mycel) > _version(__version__):
        raise LookupError(f"{manifest.name} needs mycel {manifest.mycel}, and this is {__version__}")
    origin = folder.parent / f"{folder.name}.json"
    if folder.parent == installed_root() and json.loads(origin.read_text("utf-8"))["sha256"] != tree_digest(folder):
        raise LookupError(f"{manifest.name} was changed since it was installed. Install it again")
    # Each solver folder is imported as a package, so its files can import each other.
    package = "mycel_solver_" + manifest.name.replace("-", "_") + "_" + digest(str(folder.resolve()))[:8]
    if package not in sys.modules:
        spec = importlib.util.spec_from_loader(package, loader=None, is_package=True)
        assert spec is not None
        root = importlib.util.module_from_spec(spec)
        root.__path__ = [str(folder)]
        sys.modules[package] = root
    return folder, manifest, package


def skill_packages() -> list[str]:
    """The solvers that were added and bring skills of their own, in `skills.py`."""
    return [str(raw_manifest(f)["name"]) for f in solver_folders() if f.parent != BUILTIN and (f / "skills.py").is_file() and "name" in raw_manifest(f)]


def catalogue() -> list[Manifest]:
    return [manifest for _, manifest, wrong in _read() if not wrong]


def measured(folder: Path) -> dict[str, Any] | None:
    """What the author's benchmark came to: `benchmark.json` beside the solver, as
    `mycel benchmark --out` writes it."""
    try:
        raw = json.loads((folder / "benchmark.json").read_text("utf-8"))
        return {"version": str(raw["version"]), "about": str(raw["about"])[:600], "summary": {str(k): v for k, v in list(raw["summary"].items())[:12] if isinstance(v, (int, float, str)) or v is None}}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def described(folder: Path, manifest: Manifest, wrong: str | None = None) -> dict[str, Any]:
    """A solver as a program needs it: the manifest, the parameters as JSON schema, the
    example problem, and what is missing if it cannot run here. Runs the solver's code."""
    row = {**manifest.model_dump(), "parameters": {}, "missing": wrong, "example": None, "benchmark": measured(folder), "compared_with": next(iter(manifest.strategies), None)}
    if wrong:
        return row
    try:
        for engine in manifest.compute:
            require(engine)
        row["parameters"] = Solver.load(str(folder)).Params.model_json_schema().get("properties", {})
        example = folder / "example" / "problem.yaml"
        if example.is_file():
            problem = Problem.from_file(example)
            files = {r: str(Path(p).resolve().relative_to(example.parent.resolve())) for r, p in problem.datasets.items()}
            row["example"] = {"folder": str(example.parent.resolve()), "problem": {**problem.model_dump(), "datasets": files}}
    except (Exception, SystemExit) as e:  # noqa: BLE001  one broken solver must not hide the others
        row["missing"] = str(e) or type(e).__name__
    return row


def listing() -> list[dict[str, Any]]:
    """Every solver, as `described` tells it."""
    return [described(*row) for row in _read()]


class Look(Strict):
    """One question a pack asks of the files."""

    solver: str
    asks: str


class Pack(Strict):
    """What a department looks at, in `packs/<name>.yaml`: which solvers find its
    problems, how to look into each kind, and which solver works out what to do."""

    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,60}$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    title: str
    about: str
    checks: list[Look] = Field(min_length=1)
    playbooks: dict[str, list[str]] = Field(default_factory=dict, description="Steps for each kind of problem, and under `any` for all others")
    then: dict[str, str] = Field(default_factory=dict, description="For a kind of problem, the solver that compares ways out")


def read_pack(file: Path) -> Pack:
    try:
        return Pack(**yaml.safe_load(file.read_text("utf-8")))
    except (UnicodeDecodeError, ValueError, TypeError, yaml.YAMLError) as e:
        raise ValueError(f"{file} is not a valid pack: {e}") from None


def packs() -> list[Pack]:
    """The packs that come with mycel, then those in the `packs` folder of each
    place solvers are kept. A name that is taken is left out, like one that
    cannot be read, so that an added pack never changes or hides the others."""
    found: dict[str, Pack] = {}
    for folder in [BUILTIN.parent, *solver_roots()]:
        for file in sorted((folder / "packs").glob("*.yaml")):
            try:
                pack = read_pack(file)
            except (OSError, ValueError) as e:
                if folder == BUILTIN.parent:
                    raise
                print(f"{e}. It was left out", file=sys.stderr)
                continue
            found.setdefault(pack.name, pack)
    return list(found.values())


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_digest(path: Path) -> str:
    """Of a file, or of a folder's files by name."""
    if path.is_dir():
        return digest({p.name: file_digest(p) for p in sorted(path.iterdir()) if p.is_file()})
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_digest(folder: Path) -> str:
    """Of everything in a folder, except what Python leaves there."""
    return digest({str(p.relative_to(folder)): file_digest(p) for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts})


def _made(got: Any, kind: type, name: str, wanted: str) -> list[Any]:
    """What a solver's function returned, or a plain word about why it cannot be used."""
    if not isinstance(got, (list, tuple)) or not all(isinstance(g, kind) for g in got):
        inside = got[0] if isinstance(got, list) and len(got) == 1 else got
        raise TypeError(f"{name} has to return {wanted}, and it returned a {type(inside).__name__}")
    return list(got)


class Solver(ABC):
    manifest: Manifest
    folder: Path
    Params: ClassVar[type[Strict]] = Strict

    @staticmethod
    def load(name: str) -> Solver:
        """A solver by name, or by the path of a folder holding its `solver.yaml`.
        Loading a solver from a path runs its code, so only load ones you trust."""
        folder, manifest, package = _package(name)
        if manifest.steps:
            from .flow import Flow

            whole = Flow(folder)
            whole.manifest = manifest
            return whole
        module, cls = manifest.entry.split(":")
        solver: Solver = getattr(importlib.import_module(f"{package}.{module}"), cls)()
        solver.manifest, solver.folder = manifest, folder
        return solver

    def __init_subclass__(cls, **rest: Any):
        super().__init_subclass__(**rest)
        # A helper with one of these names would quietly take the place of Mycel's own.
        ours = {"solve", "load", "params", "_given", "_better", "_accept", "_record"} & cls.__dict__.keys()
        if ours:
            raise TypeError(f"{cls.__name__} defines {', '.join(sorted(ours))}, which Mycel has already. Give it another name.")

    # What a solver implements.

    @abstractmethod
    def prepare(self, problem: Problem, params: Any) -> Any:
        """Reads and validates the inputs. Raises NeedsInput or TooLarge."""

    @abstractmethod
    def baseline(self, data: Any) -> Candidate:
        """The simple conventional method to beat."""

    @abstractmethod
    def propose(self, data: Any, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        """Candidates for this round. After the first, `failed` holds the last
        round's, with the checks they failed. Return none to give up."""

    @abstractmethod
    def check(self, problem: Problem, params: Any, solution: dict[str, Any]) -> list[Check]:
        """Judges a solution from the input files alone. Must not use anything
        `prepare` or `propose` computed."""

    @abstractmethod
    def describe(self, data: Any, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        """The summary and the findings of a finished run."""

    # The columns an answer from elsewhere needs and may have, for a solver that
    # can check one, each with the function that reads a cell.
    answer: ClassVar[tuple[dict[str, Callable[[str], Any]], dict[str, Callable[[str], Any]]] | None] = None

    def outside(self, data: Any, rows: list[Any]) -> tuple[Candidate, list[Check]]:
        """Turns the rows of such an answer into a candidate, with a check of
        what it names. No metrics means there is nothing to compare."""
        raise NotImplementedError

    # The lifecycle.

    def _given(self, problem: Problem, params: Any, data: Any) -> tuple[Candidate, list[Check]]:
        """The answer in the problem, judged by the rules a solution of this
        solver has to pass."""
        from . import answer

        assert self.answer is not None  # `_accept` made sure
        given, checks = self.outside(data, answer.read(problem.answer, *self.answer))
        if given.solution:
            checks += self.check(problem, params, json.loads(json.dumps(given.solution)))
        if any(c.passed is False and c.required and c.kind == "constraint" for c in checks):
            # The rest judges numbers worked out here, which the answer never gave.
            checks = [c for c in checks if c.kind == "constraint"]
        return given, checks

    def _better(self, problem: Problem, params: Any, data: Any, given: Candidate, right: bool, seconds: float) -> tuple[Candidate | None, list[Finding]]:
        """What this solver would have answered, and how the two compare."""
        try:
            own = self.propose(data, 0, [], seconds)
        except Infeasible as e:
            return None, [Finding(status="uncertain", text="Mycel found no answer that passes either. " + " ".join(e.reasons))]
        for c in own:
            c.checks = self.check(problem, params, json.loads(json.dumps(c.solution)))
        best = min((c for c in own if c.verified), key=lambda c: c.score, default=None)
        if best is None:
            return None, []
        if not right:
            return best, [Finding(status="verified", text="Mycel found an answer that passes every check.")]
        if best.score < given.score - 1e-6 * max(1.0, abs(given.score)):
            return best, [Finding(status="verified", text="Mycel found a better answer that also passes every check.")]
        return best, [Finding(status="uncertain", text="Mycel looked for a better answer and found none.")]

    def params(self, problem: Problem) -> Any:
        try:
            return self.Params(**problem.parameters)
        except ValidationError as e:
            raise NeedsInput(_explain(e)) from e

    def _accept(self, problem: Problem) -> Any:
        """Everything that can be said about the problem before reading data."""
        ask = []
        for limit in problem.limits():
            if limit.name not in self.manifest.constraints:
                known = ", ".join(self.manifest.constraints) or "none"
                ask.append(f"This solver has no constraint called {limit.name}. It knows: {known}.")
        for role, spec in self.manifest.datasets.items():
            if role in problem.datasets:
                if not Path(problem.datasets[role]).exists():
                    ask.append(f"The file for {role}, {problem.datasets[role]}, does not exist.")
            elif spec.required:
                ask.append(f"Add a {role} dataset: {spec.description}")
        for role in problem.datasets.keys() - self.manifest.datasets.keys():
            ask.append(f"This solver has no use for a dataset called {role}. It knows: {', '.join(self.manifest.datasets)}.")
        if problem.answer and self.manifest.answer is None:
            ask.append(f"This solver cannot check an answer from elsewhere. These can: {', '.join(m.name for m in catalogue() if m.answer)}.")
        if ask:
            raise NeedsInput(ask)
        return self.params(problem)

    def solve(self, problem: Problem, verify: bool = True, max_iterations: int = 5, time_limit: float = 60.0, on_step: Callable[[dict[str, Any]], None] | None = None) -> Result:
        """Runs the whole lifecycle. `time_limit` is what one round of proposing may
        take, and `on_step` hears of each step as it is finished."""
        started, trace = time.perf_counter(), []

        def note(step: str, detail: str) -> None:
            trace.append({"step": step, "at_seconds": round(time.perf_counter() - started, 3), "detail": detail})
            if on_step:
                on_step(trace[-1])

        def finish(status: Status, summary: str, **rest: Any) -> Result:
            result = Result(status=status, solver=self.manifest.name, summary=summary, **rest)
            result.record = self._record(problem, result, trace, time.perf_counter() - started, max_iterations, time_limit)
            return result

        try:
            params = self._accept(problem)
            note("understand", f"datasets: {len(problem.datasets)}, constraints: {len(problem.constraints)}")
            data = self.prepare(problem, params)
            note("inspect", "inputs read and validated")
            if problem.answer:
                given, checks = self._given(problem, params, data)
                wrong = [c for c in checks if c.required and not c.passed]
                note("verify", f"the answer passed {sum(bool(c.passed) for c in checks)} of {len(checks)} checks")
                best, findings = self._better(problem, params, data, given, not wrong, time_limit) if given.metrics else (None, [])
                if given.metrics:
                    note("compare", "looked for a better answer")
                return finish(
                    "unverified" if wrong else "solved", f"The answer is wrong. It fails {len(wrong)} of {len(checks)} checks." if wrong else "The answer passes every check.",
                    solution=given.solution, metrics=given.metrics, baseline={"name": "Mycel's own answer", **best.metrics} if best else {}, verification=checks, findings=findings,
                )
            baseline = _made([self.baseline(data)], Candidate, "baseline", "a Candidate")[0]
            note("baseline", baseline.name)
            tried: list[Candidate] = []
            failed: list[Candidate] = []
            for attempt in range(max(1, max_iterations)):
                proposed = _made(self.propose(data, attempt, failed, time_limit), Candidate, "propose", "a list of Candidate")
                if not proposed:
                    note("revise", "nothing further to try")
                    break
                note("propose", ", ".join(c.name for c in proposed))
                if not verify:
                    tried += proposed
                    break
                for c in proposed:
                    # Through JSON and back: the check sees exactly what is delivered.
                    c.checks = _made(self.check(problem, params, json.loads(json.dumps(c.solution))), Check, "check", "a list of Check")
                tried += proposed
                failed = [c for c in proposed if not c.verified]
                note("verify", f"{len(proposed) - len(failed)} of {len(proposed)} candidates passed every required check")
                if len(failed) < len(proposed):
                    break
        except NeedsInput as e:
            return finish("needs_input", "The problem needs more information before it can be solved.", questions=e.questions)
        except TooLarge as e:
            return finish("too_large", str(e))
        except Infeasible as e:
            text = "No solution meets every hard constraint. " + " ".join(e.reasons)
            return finish("infeasible", text, verification=e.checks, solution=e.solution)

        if not tried:
            return finish("unverified", f"The solver found no answer. It had {time_limit:g} seconds, and more time may help.")
        good = [c for c in tried if c.verified]
        best = min(good or tried[-1:], key=lambda c: c.score)
        note("select", best.name)
        told = self.describe(data, best, baseline)
        if not (isinstance(told, tuple) and len(told) == 2 and isinstance(told[0], str)):
            raise TypeError("describe has to return a text and a list of Finding")
        summary, findings = told[0], _made(told[1], Finding, "describe", "a text and a list of Finding")
        if not verify:
            summary = "Not verified: checking was switched off. " + summary
        elif not good:
            missed = "; ".join(f"{c.name}: {c.detail}" for c in best.checks if c.required and not c.passed)
            summary = f"No candidate passed every check, so treat this as a draft. {missed}. {summary}"
        findings = findings + [Finding(status="uncertain", text=f"An extra check, {c.name}, did not pass: {c.detail}.") for c in best.checks if not c.required and c.passed is False]
        if not good:
            findings = [f.model_copy(update={"status": "unverified"}) if f.status == "verified" else f for f in findings]
        result = finish(
            "solved" if good else "unverified",
            summary,
            solution=best.solution,
            metrics={**best.metrics, "candidate": best.name, "time_limited": best.time_limited},
            baseline={"name": baseline.name, **baseline.metrics},
            verification=best.checks,
            findings=findings,
            problems=detect(self.manifest, best.solution) if good else [],
            relations=relate(self.manifest, problem) if good else [],
            alternatives=[c for c in tried if c is not best],
        )
        result.record["score"] = best.score
        return result

    def _record(self, problem: Problem, result: Result, trace: list, seconds: float, iterations: int, time_limit: float) -> dict[str, Any]:
        versions = {}
        for package in ("numpy", "scipy", "ortools", "pyvrp", "pydantic", "pypdf"):
            try:
                versions[package] = metadata.version(package)
            except metadata.PackageNotFoundError:
                continue
        inputs = {}
        for role, path in problem.datasets.items():
            if Path(path).exists():
                inputs[role] = {"path": str(path), "sha256": file_digest(Path(path))}
        return {
            "solver_version": self.manifest.version,
            "mycel_version": __version__,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "libraries": versions,
            "problem": problem.model_dump(exclude={"datasets"}),
            "run": {"max_iterations": iterations, "time_limit": time_limit},
            "inputs": inputs,
            "solution_sha256": digest(result.solution),
            "trace": trace,
            "seconds": round(seconds, 3),
            "model_tokens": 0,
        }


def _saved(folder: str | Path) -> tuple[Path, Problem, Result, Solver]:
    folder = Path(folder)
    result = Result.model_validate_json((folder / "result.json").read_text("utf-8"))
    return folder, Problem.from_file(folder / "problem.json"), result, Solver.load(result.solver)


def _inputs_unchanged(problem: Problem, result: Result) -> Check:
    changed = [r for r, i in result.record["inputs"].items() if file_digest(Path(problem.datasets[r])) != i["sha256"]]
    detail = f"changed since the run: {', '.join(changed)}" if changed else "every input matches its recorded SHA-256"
    return Check(name="inputs", kind="evidence", passed=not changed, detail=detail)


def reverify(folder: str | Path) -> list[Check]:
    """Checks a saved solution again without solving anything."""
    _, problem, result, solver = _saved(folder)
    same = digest(result.solution) == result.record["solution_sha256"]
    seal = Check(name="solution", kind="evidence", passed=same, detail="matches its recorded SHA-256" if same else "was edited after the run")
    if not result.solution:
        return [_inputs_unchanged(problem, result), Check(name="solution", kind="evidence", passed=None, detail="the run ended without a solution to check")]
    if problem.answer:
        params = solver.params(problem)
        return [_inputs_unchanged(problem, result), seal, *solver._given(problem, params, solver.prepare(problem, params))[1]]
    return [_inputs_unchanged(problem, result), seal, *solver.check(problem, solver.params(problem), result.solution)]


def replay(folder: str | Path) -> list[Check]:
    """Solves a saved problem again and compares the solutions."""
    _, problem, old, solver = _saved(folder)
    new = solver.solve(problem, **old.record["run"])
    same = new.record["solution_sha256"] == old.record["solution_sha256"]
    limited = bool(old.metrics.get("time_limited") or new.metrics.get("time_limited"))
    detail = "the second run produced the same solution, byte for byte" if same else "the second run produced a different solution"
    if not same and limited:
        detail += " (a search stopped on its time limit, so this can happen)"
    return [_inputs_unchanged(problem, old), Check(name="replay", kind="independent", passed=same, detail=detail)]


def classify(problem: Problem, leaning: dict[str, float] | None = None) -> list[tuple[str, float]]:
    """Solvers that suit the problem, best first, scored by plain matching of
    words and dataset roles. No model is involved. `leaning` adds a little for
    solvers that did well before (see `mycel.lessons`)."""
    # Without a plural s, so that clinics find a solver for a clinic.
    plain = lambda text: {re.sub(r"(?<=[^s]{3})s$", "", w) for w in re.findall(r"[a-z0-9]{3,}", text.lower())}  # noqa: E731
    words = plain(problem.objective)
    names = {c.name for c in problem.limits()}
    scored, known = [], [(m, plain(" ".join(m.keywords)), plain(m.summary)) for m in catalogue()]
    # A word that few solvers use says more about which one is meant.
    rare = {w: sum(w in about or w in told for _, about, told in known) ** -0.5 for w in words if any(w in about or w in told for _, about, told in known)}
    for m, about, told in known:
        required = {r for r, s in m.datasets.items() if s.required}
        fit = 2.0 * len(problem.datasets.keys() & required) / max(1, len(required))
        # A file that the solver has no use for speaks against it.
        fit += 0.5 * len(problem.datasets.keys() & m.datasets.keys()) / max(1, len(problem.datasets))
        fit += 0.5 * len(names & m.constraints.keys())
        # A summary holds common words too, so alone it is no reason to suggest a solver.
        if words & about or fit:
            fit += sum(rare[w] * (1 if w in about else 0.4) for w in words & (about | told)) / max(3, len(words))
        if fit > 0:
            scored.append((m.name, round(fit + (leaning or {}).get(m.name, 0.0), 3)))
    return sorted(scored, key=lambda s: (-s[1], s[0]))
