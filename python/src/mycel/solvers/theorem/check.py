"""Judges proofs from the two files alone, with Lean's kernel and a program
that compares what was asked with what was proved (`Judge.lean`)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from mycel import compute
from mycel.core import Check, Problem

from .lean import SMALL, compiled, refused, run

# What the library of Lean itself is built on.
USUAL = {"propext", "Classical.choice", "Quot.sound"}
JUDGE = Path(__file__).with_name("Judge.lean")


def check(problem: Problem, seconds: float, solution: dict[str, Any]) -> list[Check]:
    def failed(name: str, why: str) -> list[Check]:
        return [Check(name=name, kind="constraint", passed=False, detail=why)]

    if why := refused(solution["file"]):
        return failed("compiles", f"the file with the proofs {why}")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        asked, given = root / "asked", root / "given"
        asked.mkdir(), given.mkdir()
        done, said = compiled(solution["file"], given, seconds)
        errors = [f"line {line}: {text.splitlines()[0]}" for line, _, how, text in said if how == "error"]
        if not done or errors or not (given / "Main.olean").is_file():
            return failed("compiles", "; ".join(errors[:3]) or "Lean did not finish the file with the proofs in time")
        compiled(Path(problem.datasets["statements"]).read_text("utf-8"), asked, seconds)
        if not (asked / "Main.olean").is_file():
            return failed("compiles", "the statements do not compile by themselves")
        code, out = run("lean", [*SMALL, "--run", str(JUDGE), str(compute.lean() / "lib" / "lean"), str(asked), str(given)], root, seconds)
        rows = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
        if code != 0 or not rows:
            return failed("same_statements", f"the two files could not be compared: {out.strip()[:200] or 'Lean did not finish in time'}")
        again, trouble = run("leanchecker", ["Main"], given, seconds, LEAN_PATH=str(given))
    listed = {t["name"]: t["proved"] for t in solution["theorems"]}
    changed = [f"{r['name']} {'rests on a different ' + r['differs'] if r['differs'] != r['name'] else 'says something else'}" if r["there"] else f"{r['name']} is not there" for r in rows if not r["there"] or r["differs"]]
    # Lean adds theorems of its own for each type, which nobody has to list.
    if not {r["name"] for r in rows if r["open"]} <= listed.keys() <= {r["name"] for r in rows}:
        changed.append("the list of theorems is not the one in the statements")
    gaps, extra, assumed = [], [], set()
    for r in rows:
        others = set(r["axioms"]) - USUAL - set(r["assumed"])
        assumed |= set(r["assumed"])
        if "sorryAx" in others:
            gaps.append(r["name"])
        if others - {"sorryAx"}:
            extra.append(f"{r['name']} assumes {', '.join(sorted(others - {'sorryAx'}))}")
        if r["name"] in listed and listed[r["name"]] != ("sorryAx" not in others):
            changed.append(f"{r['name']} is listed wrongly as {'proved' if listed.get(r['name']) else 'open'}")
    shown = f"{len(gaps)} still open: {', '.join(gaps[:5])}{' and more' if len(gaps) > 5 else ''}"
    return [
        Check(name="compiles", kind="constraint", passed=True, detail="Lean accepts the whole file"),
        Check(name="same_statements", kind="independent", passed=not changed, detail="; ".join(changed[:3]) or f"all {len(listed)} theorems say what was asked, on the same definitions"),
        Check(name="complete", kind="constraint", passed=not gaps, detail=shown if gaps else f"no gap under any of the {len(listed)} proofs"),
        Check(name="axioms", kind="independent", passed=not extra, detail="; ".join(extra[:3]) or f"nothing is assumed besides the axioms of Lean's library{' and your own: ' + ', '.join(sorted(assumed)) if assumed else ''}"),
        Check(name="kernel", kind="independent", passed=again == 0, detail="every step was gone through again by the kernel" if again == 0 else "the kernel did not finish in time" if again is None else f"the kernel refuses it: {trouble.strip()[:200]}"),
    ]
