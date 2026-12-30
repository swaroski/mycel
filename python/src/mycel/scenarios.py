"""What if: solves a problem again with some of its facts changed, and says what
would have become of the plan you have."""

from __future__ import annotations

import copy
import csv
import io
import json
import random
import re
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import Field

from .core import NeedsInput, Problem, Solver, Status, Strict

NUMBER = re.compile(r"-?\d+(\.\d+)?")
CHANGE = re.compile(r"\s*([a-z_]\w*)\.([\w ]+?)\s*(\*|\+|-|=|~)\s*([^\s].*?)(?:\s+where\s+([\w ]+?)\s*=\s*(.+?))?\s*", re.I)
WITHOUT = re.compile(r"\s*([a-z_]\w*)\s+without\s+([\w ]+?)\s*=\s*(.+?)\s*", re.I)
LIMIT = re.compile(r"\s*([a-z_]\w*)\s*(\*|\+|-|=|~)\s*(\d+(?:\.\d+)?%?)\s*", re.I)


class Change(Strict):
    """One fact that is different. `role.column * 1.2` changes a column, with
    `where column = value` for some rows only. `~ 20%` moves every row at random by
    up to that much. `role without column = value` takes rows away, and
    `budget * 0.8` changes a limit."""

    text: str
    role: str = ""
    column: str = ""
    sign: str
    value: str
    where: tuple[str, str] | None = None

    @classmethod
    def parse(cls, text: str) -> Change:
        if m := WITHOUT.fullmatch(text):
            return cls(text=text, role=m[1], sign="without", value="", where=(m[2].lower(), m[3]))
        if m := CHANGE.fullmatch(text):
            made = cls(text=text, role=m[1], column=m[2].lower(), sign=m[3], value=m[4], where=(m[5].lower(), m[6]) if m[5] else None)
        elif m := LIMIT.fullmatch(text):
            made = cls(text=text, column=m[1], sign=m[2], value=m[3])
        else:
            raise NeedsInput(f"{text!r} is not a change. Write one as `table.column * 1.2`, `table.column = 5 where name = Ann`, `table without name = Ann` or `budget * 0.8`.")
        if made.sign != "=" and not re.fullmatch(r"\d+(\.\d+)?" + ("%" if made.sign == "~" else ""), made.value):
            raise NeedsInput(f"{text!r} needs a number after {made.sign}" + (", in percent as in ~ 20%." if made.sign == "~" else "."))
        return made

    def of(self, old: float, luck: random.Random) -> float:
        if self.sign == "~":
            share = float(self.value[:-1]) / 100
            return old * (1 + luck.uniform(-share, share))
        by = float(self.value.rstrip("%")) / (100 if self.value.endswith("%") else 1)
        return {"*": old * by, "+": old + by, "-": old - by, "=": by}[self.sign]


def _put(old: str, new: float) -> str:
    """Written like the number it replaces: a whole one stays whole."""
    digits = len(old.partition(".")[2])
    return str(round(new)) if not digits else f"{new:.{max(digits, 2)}f}"


def table(path: str | Path) -> tuple[list[str], list[dict[str, str]]]:
    text = Path(path).read_text("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    return list(reader.fieldnames or []), [{k: v or "" for k, v in r.items() if isinstance(k, str) and not isinstance(v, list)} for r in reader]


def save(path: Path, heads: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, heads, restval="")
        out.writeheader()
        out.writerows(rows)


def changed(problem: Problem, changes: list[Change], folder: Path, luck: random.Random) -> Problem:
    """The problem with copies of the files that differ, kept in `folder`."""
    datasets, constraints, open_ = dict(problem.datasets), list(problem.constraints), {}
    for c in changes:
        if not c.role:
            at = next((i for i, text in enumerate(constraints) if (limit := Problem(constraints=[text]).limits()[0]).name == c.column), None)
            if at is None:
                raise NeedsInput(f"{c.text!r}: the problem has no limit called {c.column}.")
            limit = Problem(constraints=[constraints[at]]).limits()[0]
            constraints[at] = f"{limit.name} {limit.op} {c.of(limit.value, luck):.12g}"
            continue
        if c.role not in datasets:
            raise NeedsInput(f"{c.text!r}: there is no table called {c.role}. There are {', '.join(datasets)}.")
        if c.role not in open_:
            if Path(datasets[c.role]).suffix.lower() != ".csv":
                raise NeedsInput(f"{c.text!r}: {c.role} is not a CSV file, and only those can be changed.")
            open_[c.role] = table(datasets[c.role])
        heads, rows = open_[c.role]
        real = {h.strip().lower(): h for h in heads}
        for name in [c.column] * bool(c.column) + ([c.where[0]] if c.where else []):
            if name not in real:
                raise NeedsInput(f"{c.text!r}: {c.role} has no column {name}. It has {', '.join(heads)}.")
        hit = [r for r in rows if c.where is None or r[real[c.where[0]]].strip().lower() == c.where[1].lower()]
        if not hit:
            raise NeedsInput(f"{c.text!r}: no row of {c.role} has that.")
        if c.sign == "without":
            open_[c.role] = heads, [r for r in rows if not any(r is h for h in hit)]
            continue
        head = real[c.column]
        for r in hit:
            old = r[head].strip()
            if c.sign == "=" and not NUMBER.fullmatch(c.value):
                r[head] = c.value
            elif NUMBER.fullmatch(old):
                r[head] = _put(c.value if c.sign == "=" else old, c.of(float(old), luck))
            elif c.sign == "=":
                r[head] = c.value
            elif old:
                raise NeedsInput(f"{c.text!r}: {old!r} is not a plain number.")
    folder.mkdir(parents=True, exist_ok=True)
    for role, (heads, rows) in open_.items():
        path = folder / f"{role}.csv"
        save(path, heads, rows)
        datasets[role] = str(path)
    return problem.model_copy(update={"datasets": datasets, "constraints": constraints})


def anonymous(solver: Solver, problem: Problem, folder: Path, seconds: float = 20.0) -> tuple[Problem, list[str], list[str]]:
    """The problem with made-up names in its CSV files, which columns got them, and
    which words stay. A word can mean something to the solver, such as a weekday or
    `depot`, so a name is only replaced where the solver judges the same answer the same."""
    if odd := [role for role, path in problem.datasets.items() if Path(path).suffix.lower() not in (".csv", ".tsv", ".txt")]:
        raise NeedsInput(f"Only names in tables can be replaced, and {odd[0]} is another kind of file.")
    tables = {role: table(path) for role, path in problem.datasets.items()}
    cut = re.compile(r"(\s*[;|:,=]\s*)")
    # Columns that share a name have to change together, or the tables no longer fit each other.
    groups: list[tuple[set[tuple[str, str]], set[str]]] = []
    for role, (heads, rows) in tables.items():
        for head in heads:
            words = {w for r in rows for w in cut.split(r.get(head, "").strip())[::2] if re.search(r"[^\W\d]", w)}
            if not words:
                continue
            columns = {(role, head)}
            for g in [g for g in groups if g[1] & words]:
                groups.remove(g)
                columns, words = columns | g[0], words | g[1]
            groups.append((columns, words))
    found = solver.solve(problem, time_limit=seconds)
    answer = as_answer(solver, found.solution) if found.status == "solved" else ""
    if not answer:
        raise NeedsInput(f"The problem has no checked answer to compare with: {found.summary}")

    def judged(p: Problem, text: str) -> dict[str, float]:
        r = solver.solve(p.model_copy(update={"answer": text}), time_limit=1)
        return numbers(r.metrics) if r.status == "solved" else {}

    def renamed(new: dict[str, str], columns: set[tuple[str, str]], into: Path) -> tuple[Problem, dict, str]:
        cell = lambda text: "".join(new.get(part, part) for part in cut.split(text.strip()))  # noqa: E731
        made = copy.deepcopy(tables)
        for role, head in columns:
            for r in made[role][1]:
                r[head] = cell(r.get(head, ""))
        into.mkdir(parents=True)
        for role, (heads, rows) in made.items():
            save(into / f"{role}.csv", heads, rows)
        told = io.StringIO(newline="")
        csv.writer(told).writerows([cell(c) if k else c for c in row] for k, row in enumerate(csv.reader(io.StringIO(answer, newline=""))))
        swap = lambda v: new.get(v, v) if isinstance(v, str) else [swap(x) for x in v] if isinstance(v, list) else v  # noqa: E731
        objective = problem.objective
        for w in sorted(new, key=len, reverse=True):
            objective = re.sub(rf"(?<!\w){re.escape(w)}(?!\w)", new[w], objective)
        return problem.model_copy(update={"datasets": {role: str(into / f"{role}.csv") for role in made}, "parameters": {k: swap(v) for k, v in problem.parameters.items()}, "objective": objective}), made, told.getvalue()

    before, hidden, kept, tries = judged(problem, answer), [], [], 0
    for columns, words in sorted(groups, key=lambda g: min(g[0])):
        called = min(columns)[1].strip().replace("_", " ")
        # In a drawn order, so that the numbers do not follow the alphabet.
        new = {w: f"{called} {k + 1}" for k, w in enumerate(random.SystemRandom().sample(sorted(words), len(words)))}
        left, stay, last = [sorted(words)], list[str](), tries + 40
        while left:
            part = left.pop()
            tries += 1
            if tries > last:
                stay += part
                continue
            try:
                tried, made, told = renamed({w: new[w] for w in part}, columns, folder / str(tries))
                after = judged(tried, told)
            except Exception:  # noqa: BLE001  a solver that trips over the new names has said that they matter
                after = {}
            if before and before.keys() == after.keys() and all(abs(after[k] - v) <= 1e-6 * max(abs(v), 1.0) for k, v in before.items()):
                problem, tables, answer = tried, made, told
            elif len(part) == 1:
                stay += part
            else:
                left += [part[: len(part) // 2], part[len(part) // 2 :]]
        names = [f"{role}.{head}" for role, head in sorted(columns)]
        if len(stay) < len(words):
            hidden += names
        if stay:
            kept.append(f"{', '.join(names)} ({', '.join(sorted(stay)[:8])}{' and others' if len(stay) > 8 else ''})")
    return problem, hidden, kept


class Scenario(Strict):
    name: str
    status: Status
    summary: str = ""
    # The numbers of the best answer once the facts are known, and how far each is from today's.
    metrics: dict[str, float] = Field(default_factory=dict)
    # Whether time ran out here or for today's plan. A better one may exist then, and a small change means little.
    time_limited: bool = False
    change: dict[str, float] = Field(default_factory=dict)
    # Whether the plan made for today's facts would still keep every limit, and what it would break.
    holds: bool | None = None
    breaks: list[str] = Field(default_factory=list)
    # What that plan would then come to, for a solver that can judge a plan from elsewhere.
    kept: dict[str, float] = Field(default_factory=dict)


class WhatIf(Strict):
    solver: str
    status: Status
    summary: str
    metrics: dict[str, float]
    scenarios: list[Scenario]


def facts(problem: Problem) -> dict[str, Any]:
    """What can be changed: the limits, and the columns of every table that are
    numbers or name something."""
    tables = {}
    for role, path in problem.datasets.items():
        if Path(path).suffix.lower() != ".csv":
            continue
        heads, rows = table(path)
        columns = {h: [r[h].strip() for r in rows if r.get(h, "").strip()] for h in heads if re.fullmatch(r"[\w ]+", h)}
        plain = {h: all(NUMBER.fullmatch(v) for v in values) for h, values in columns.items() if values}
        tables[role] = {"numbers": [h for h, is_number in plain.items() if is_number], "names": {h: sorted(set(columns[h]))[:200] for h, is_number in plain.items() if not is_number}}
    return {"limits": [c.model_dump() for c in problem.limits()], "tables": tables}


def numbers(metrics: dict[str, Any]) -> dict[str, float]:
    return {k: float(v) for k, v in metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


def as_answer(solver: Solver, solution: dict[str, Any]) -> str:
    """A solution as the table its solver reads answers from, or nothing."""
    wanted = solver.manifest.answer
    for rows in solution.values() if wanted else []:
        if isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows) and set(wanted.columns) <= rows[0].keys():
            heads = [c for c in [*wanted.columns, *wanted.optional_columns] if c in rows[0]]
            out = io.StringIO()
            writer = csv.writer(out)
            writer.writerow(heads)
            writer.writerows([["" if r[h] is None else r[h] for h in heads] for r in rows])
            return out.getvalue()
    return ""


def survives(solver: Solver, problem: Problem, solution: dict[str, Any], seconds: float = 1.0) -> tuple[bool | None, list[str], dict[str, float]]:
    """Whether a plan made for other facts keeps the limits under these."""
    if text := as_answer(solver, solution):
        r = solver.solve(problem.model_copy(update={"answer": text}), time_limit=seconds)
        if r.status in ("solved", "unverified"):
            return r.verified, [f"{c.name}: {c.detail}" for c in r.verification if c.required and not c.passed], numbers(r.metrics)
        return None, r.questions, {}
    # Its totals were added up from the old facts, so only the limits themselves are asked about.
    try:
        checks = solver.check(problem, solver.params(problem), json.loads(json.dumps(solution)))
    except Exception as e:  # noqa: BLE001  a checker may not know what to do with a plan that names a row that is gone
        return False, [f"the plan does not fit these files: {type(e).__name__} {e}"], {}
    rules = [c for c in checks if c.kind == "constraint" and c.required]
    return (all(c.passed for c in rules) if rules else None), [f"{c.name}: {c.detail}" for c in rules if not c.passed], {}


def react(solver: Solver, problem: Problem, event: dict[str, Any], plan: dict[str, Any]) -> tuple[Problem, bool | None, list[str]]:
    """Takes in what happened, and says whether the plan in force still holds.
    `event` may replace `tables`, `add` rows to them, make `changes` as in a
    what-if run and set `constraints`. The problem's own files are rewritten, and
    a solver that can start from the plan in force gets it as `current`."""
    if strange := event.keys() - {"tables", "add", "changes", "constraints"}:
        raise NeedsInput(f"an event has no {', '.join(sorted(strange))}. It takes tables, add, changes and constraints.")
    datasets, folder = dict(problem.datasets), Path(next(iter(problem.datasets.values()), ".")).parent

    def rows_of(role: str, given: Any) -> tuple[list[str], list[dict[str, str]]]:
        if role not in solver.manifest.datasets:
            raise NeedsInput(f"this solver has no table called {role}. It knows {', '.join(solver.manifest.datasets)}.")
        if not isinstance(given, list) or not given or not all(isinstance(r, dict) for r in given):
            raise NeedsInput(f"{role} has to be a list of rows, each an object with its columns.")
        heads = list(dict.fromkeys(str(k) for r in given for k in r))
        return heads, [{str(k): "" if v is None else str(v) for k, v in r.items()} for r in given]

    for role, given in (event.get("tables") or {}).items():
        path = folder / f"{role}.csv"
        if isinstance(given, str) and role in solver.manifest.datasets:
            path.write_text(given, "utf-8")
        else:
            save(path, *rows_of(role, given))
        datasets[role] = str(path)
    for role, given in (event.get("add") or {}).items():
        heads, more = rows_of(role, given)
        if role in datasets and Path(datasets[role]).suffix.lower() != ".csv":
            raise NeedsInput(f"{role} is not a CSV file, so no rows can be added to it.")
        old, rows = table(datasets[role]) if role in datasets else (heads, [])
        if unknown := [h for h in heads if h not in old and role in datasets and h not in {*solver.manifest.datasets[role].columns, *solver.manifest.datasets[role].optional_columns}]:
            raise NeedsInput(f"{role} has no column {', '.join(unknown)}.")
        datasets[role] = str(folder / f"{role}.csv")
        save(Path(datasets[role]), list(dict.fromkeys([*old, *heads])), rows + more)
    now = problem.model_copy(update={"datasets": datasets, "constraints": event.get("constraints") or problem.constraints})
    if texts := event.get("changes"):
        now = changed(now, [Change.parse(str(t)) for t in texts], folder, random.Random(0))
    now.datasets.pop("current", None)
    try:
        holds, breaks, _ = survives(solver, now, plan)
    except NeedsInput as e:  # the solve that follows says so too
        holds, breaks = None, e.questions
    if "current" in solver.manifest.datasets and (text := as_answer(solver, plan)):
        (folder / "current.csv").write_text(text, "utf-8")
        now.datasets["current"] = str(folder / "current.csv")
    return now, holds, breaks


def what_if(solver: Solver, problem: Problem, scenarios: dict[str, list[str]], time_limit: float = 20.0, seed: int = 0, seconds: float | None = None, on_step: Callable[[Scenario], None] | None = None) -> WhatIf:
    """Solves the problem as it is and once for every scenario. Each solve passes
    the same checks as any other. After `seconds` no further scenario is begun, and
    `scenarios` holds those that were."""
    until = time.monotonic() + seconds if seconds else float("inf")
    parsed = {name: [Change.parse(t) for t in texts] for name, texts in scenarios.items()}
    first = solver.solve(problem, time_limit=time_limit)
    if first.status == "needs_input":
        raise NeedsInput(first.questions)
    base, found = numbers(first.metrics), []
    with tempfile.TemporaryDirectory() as folder:
        for i, (name, changes) in enumerate(parsed.items()):
            if time.monotonic() > until:
                break
            other = changed(problem, changes, Path(folder) / str(i), random.Random(f"{seed}/{i}"))
            r = solver.solve(other, time_limit=time_limit)
            now = numbers(r.metrics)
            holds, breaks, kept = survives(solver, other, first.solution) if first.verified else (None, [], {})
            found.append(Scenario(name=name, status=r.status, summary=" ".join([r.summary, *r.questions]), metrics=now, time_limited=bool(first.metrics.get("time_limited") or r.metrics.get("time_limited")), change={k: round(now[k] - base[k], 9) for k in now if k in base}, holds=holds, breaks=breaks[:5], kept=kept))
            if on_step:
                on_step(found[-1])
    return WhatIf(solver=solver.manifest.name, status=first.status, summary=first.summary, metrics=base, scenarios=found)


def spread(found: WhatIf) -> dict[str, tuple[float, float, float]]:
    """The 10th, 50th and 90th of a hundred, for each number over all scenarios."""
    out = {}
    for k in found.metrics:
        seen = sorted(s.metrics[k] for s in found.scenarios if k in s.metrics)
        if seen:
            out[k] = tuple(seen[min(len(seen) - 1, int(q * len(seen)))] for q in (0.1, 0.5, 0.9))
    return out
