"""Puts a solver to the test. It uses the solver's own example, changes it in ways
whose effect is known, and spoils answers to see whether the checker notices."""

from __future__ import annotations

import copy
import json
import random
import tempfile
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .core import Check, Problem, Result, Solver, digest
from .scenarios import NUMBER, save, table

SPOILED = 60
# Of the spoiled answers a checker has to notice this share.
NOTICED = 0.8


def _where(e: BaseException, folder: Path) -> str:
    """What went wrong, with the last line of the solver's own code it went through."""
    own = [f for f in traceback.extract_tb(e.__traceback__) if Path(f.filename).parent == folder]
    return f"{type(e).__name__}: {e}" + (f" ({Path(own[-1].filename).name} line {own[-1].lineno}: {own[-1].line})" if own else "")


def _leaves(value: Any, path: tuple = ()) -> Iterator[tuple[tuple, Any]]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _leaves(v, (*path, k))
    elif isinstance(value, list):
        if value:
            yield path, value
        for i, v in enumerate(value):
            yield from _leaves(v, (*path, i))
    elif isinstance(value, (int, float)):
        yield path, value


def spoiled(solution: dict[str, Any], luck: random.Random) -> Iterator[tuple[str, dict[str, Any]]]:
    """Copies of an answer with one number changed or one row left out."""
    places = list(_leaves(solution))
    # Each kind of place once before any twice, so that a long table does not crowd out the totals.
    luck.shuffle(places)
    seen: dict[tuple, int] = {}
    rank = []
    for path, value in places:
        kind = tuple("*" if isinstance(p, int) else p for p in path)
        seen[kind] = seen.get(kind, 0) + 1
        rank.append((seen[kind], len(rank), path, value))
    for _, _, path, value in sorted(rank, key=lambda r: r[:2])[:SPOILED]:
        made = copy.deepcopy(solution)
        if not path:
            continue
        at = made
        for p in path[:-1]:
            at = at[p]
        name = ".".join(map(str, path))
        if isinstance(value, list):
            at[path[-1]] = value[1:]
            yield f"the first entry of {name} was left out", made
        else:
            new = (not value) if isinstance(value, bool) else value + max(1, round(abs(value) * 0.1)) if isinstance(value, int) else value * 1.1 + 1
            at[path[-1]] = new
            yield f"{name} was changed from {value} to {new}", made


def variations(problem: Problem, folder: Path, count: int, luck: random.Random) -> Iterator[tuple[str, Problem]]:
    """The example with a column doubled or halved, a row gone, or every number a little off."""
    tables = {role: table(p) for role, p in problem.datasets.items() if Path(p).suffix.lower() == ".csv"}
    columns = [(role, h) for role, (heads, rows) in tables.items() for h in heads if rows and all(NUMBER.fullmatch(r.get(h, "").strip() or "0") for r in rows) and any(r.get(h, "").strip() for r in rows)]
    long = [role for role, (_, rows) in tables.items() if len(rows) > 1]
    kinds = ["row"] * bool(long) + ["scale", "noise"] * bool(columns)
    for i in range(count if kinds else 0):
        kind, made = kinds[i % len(kinds)], copy.deepcopy(tables)
        if kind == "row":
            role = luck.choice(long)
            at = luck.randrange(len(made[role][1]))
            made[role][1].pop(at)
            what = f"without row {at + 1} of {role}"
        else:
            picked = [luck.choice(columns)] if kind == "scale" else columns
            by = luck.choice([0.5, 2])
            for role, head in picked:
                for r in made[role][1]:
                    if old := r[head].strip():
                        new = float(old) * (by if kind == "scale" else luck.uniform(0.7, 1.3))
                        r[head] = f"{new:.2f}" if "." in old else str(round(new))
            what = f"with {picked[0][0]}.{picked[0][1]} times {by}" if kind == "scale" else "with every number up to 30% off"
        into = folder / str(i)
        into.mkdir()
        for role, (heads, rows) in made.items():
            save(into / f"{role}.csv", heads, rows)
        yield what, problem.model_copy(update={"datasets": {**problem.datasets, **{role: str(into / f"{role}.csv") for role in made}}})


def prove(solver: Solver, problem: Problem, seconds: float = 60.0, cases: int = 9, on_step: Callable[[str], None] | None = None) -> tuple[Result | None, list[Check]]:
    """Runs the tests one after the other. Only the first has to pass for the rest to run."""
    ends, checks, luck, each = time.monotonic() + seconds, [], random.Random(1), max(3.0, seconds / 15)

    def say(name: str, passed: bool | None, detail: str, required: bool = True, kind: str = "independent") -> None:
        checks.append(Check(name=name, kind=kind, passed=passed, detail=detail, required=required))
        if on_step:
            on_step(name)

    def run(p: Problem) -> tuple[Result | None, str]:
        try:
            return solver.solve(p, time_limit=each), ""
        except Exception as e:  # noqa: BLE001  any crash of the solver under test is a finding
            return None, _where(e, solver.folder)

    first, crash = run(problem)
    if first is None or not first.verified:
        failed = [f"{c.name}: {c.detail}" for c in first.verification if c.required and not c.passed] if first else []
        say("example", False, crash or f"the example ends as {first.status}. " + " ".join([first.summary, *first.questions, *failed]))
        return first, checks
    say("example", True, f"the example is solved and passes {len(first.verification)} checks")
    score, limited = first.record["score"], bool(first.metrics.get("time_limited"))
    near = 1e-6 * max(1.0, abs(score))

    again, crash = run(problem)
    same = again is not None and digest(again.solution) == digest(first.solution)
    say("repeatable", None if limited and not same else same, "a second run gave the same answer" if same else crash or "a second run gave another answer. Use the seed for anything random, and sort what comes from a set", kind="simulation")

    params = solver.params(problem)
    try:
        by_hand = solver.baseline(solver.prepare(problem, params))
        # An analysis may have a figure to compare and no answer of its own.
        fair = bool(by_hand.solution) and all(c.passed is not False for c in solver.check(problem, params, json.loads(json.dumps(by_hand.solution))))
        say("better_than_simple", score <= by_hand.score + near if fair else True, (f"it scores {score:g} and the simple way {by_hand.score:g}, where lower is better" + (". The example is too easy to tell them apart" if abs(score - by_hand.score) <= near else "")) if fair else "the simple way does not pass every check", kind="optimality")
    except Exception as e:  # noqa: BLE001
        say("better_than_simple", False, "the simple way fails: " + _where(e, solver.folder))

    missed, tried = [], 0
    for what, bad in spoiled(first.solution, luck):
        if time.monotonic() > ends:
            break
        tried += 1
        try:
            if all(c.passed for c in solver.check(problem, params, json.loads(json.dumps(bad))) if c.required):
                missed.append(what)
        except Exception:  # noqa: BLE001  a checker that stumbles over a spoiled answer has not let it pass
            pass
    share = 1 - len(missed) / tried if tried else 0.0
    few = "; ".join(missed[:6]) + (f" and {len(missed) - 6} more" if len(missed) > 6 else "")
    say("checker_notices", share >= NOTICED, f"the checker noticed {tried - len(missed)} of {tried} spoiled answers" + (f". It let pass: {few}" if missed else ""))

    wrong = []
    for i, limit in enumerate(problem.limits()):
        for looser in (True, False):
            if time.monotonic() > ends or limit.op == "==":
                continue
            by = 1.2 if (limit.op == "<=") == looser else 0.8
            moved = limit.model_copy(update={"value": limit.value * by if limit.value != int(limit.value) else float(round(limit.value * by))})
            if 0 < limit.value <= 1 < moved.value or moved.value == limit.value:
                continue  # a share cannot pass 1
            r, crash = run(problem.model_copy(update={"constraints": [str(moved) if j == i else c for j, c in enumerate(problem.constraints)]}))
            if r is None:
                wrong.append(f"{moved} crashes it: {crash}")
            elif r.metrics.get("time_limited") or limited:
                continue
            elif looser and (not r.verified or r.record["score"] > score + near):
                wrong.append(f"with the looser {moved} the answer gets worse ({r.status}" + (f", {r.record['score']:g} against {score:g})" if r.verified else ")"))
            elif not looser and r.verified and r.record["score"] < score - near:
                wrong.append(f"with the tighter {moved} the answer gets better ({r.record['score']:g} against {score:g}), so the first was not the best")
    say("limits_make_sense", not wrong, "; ".join(wrong[:4]) if wrong else "a looser limit never made the answer worse, nor a tighter one better", kind="optimality")

    broke, ran = [], 0
    with tempfile.TemporaryDirectory() as folder:
        for what, other in variations(problem, Path(folder), cases, luck):
            if time.monotonic() > ends:
                break
            ran += 1
            r, crash = run(other)
            if r is None:
                broke.append(f"{what} it crashes: {crash}")
            elif r.status == "unverified":
                broke.append(f"{what} its answer fails its own checks: " + "; ".join(f"{c.name}: {c.detail}" for c in r.verification if c.required and not c.passed))
    say("changed_files", (not broke) if ran else None, f"{len(broke)} of {ran} changed files end badly. " + " | ".join(broke[:4]) if broke else f"it coped with {ran} changed versions of the example" if ran else "no time was left to try changed versions of the example", required=bool(ran))
    return first, checks
