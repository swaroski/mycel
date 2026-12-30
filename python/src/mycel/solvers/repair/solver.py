from __future__ import annotations

import difflib
import json
import tempfile
import weakref
from pathlib import Path
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict

from . import model
from .check import check
from .model import Edit

SHOWN, MAX_EDITS = 10, 50


class Params(Strict):
    test_seconds: float = Field(5, gt=0, le=120, description="A test that takes longer than this counts as failed")
    ignore: list[str] = Field(default_factory=list, max_length=50, description="Files the search must leave alone, by their path in the zip file")


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.folder, self.params = tempfile.TemporaryDirectory(), params
        project = Path(self.folder.name, "project")
        project.mkdir()
        model.unpack(problem.datasets["code"], project)
        self.texts: dict[str, str] = {}
        for path in sorted(project.rglob("*.py")):
            try:
                with path.open(encoding="utf-8", newline="") as f:
                    self.texts[path.relative_to(project).as_posix()] = f.read()
            except UnicodeDecodeError:
                continue
        if not any(model.is_test(n) for n in self.texts):
            raise NeedsInput("The zip file has no tests. Add a test that fails because of the fault, in a file like test_orders.py.")
        self.change = self._change(problem.datasets["change"]) if "change" in problem.datasets else []
        self.runner = model.Runner(project, params.test_seconds)
        weakref.finalize(self, self.runner.close)
        try:
            self.before = self.runner({}, [], 600, trace=True)
            if not self.before or not self.before["outcome"]:
                raise NeedsInput("The tests could not be run at all. Run `python -m pytest` in the project once to see why.")
            self.failing = sorted(t for t, o in self.before["outcome"].items() if o == "failed")
            self.passing = {t for t, o in self.before["outcome"].items() if o == "passed"}
            if not self.failing:
                raise NeedsInput(f"All {len(self.passing)} tests pass. Add one that fails because of the fault.")
            if broken := [t for t in self.failing if "::" not in t]:
                raise NeedsInput([f"{t} cannot be loaded: {self.before['why'][t].strip().splitlines()[-1]}" for t in broken[:3]])
        except NeedsInput:
            self.runner.close()
            raise
        self.score = {at: s for at, s in model.suspicion(self.before).items() if at[0] in self.texts and at[0] not in params.ignore}

    def _change(self, path: str) -> list[Edit]:
        try:
            raw = json.loads(Path(path).read_text("utf-8"))
        except ValueError as e:
            raise NeedsInput(f"change is not valid JSON: {e}.") from None
        if not isinstance(raw, list) or not 0 < len(raw) <= MAX_EDITS or not all(isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("file", "old", "new")) for r in raw):
            raise NeedsInput(f'change has to be a list of 1 to {MAX_EDITS} edits like {{"file": "shop/stock.py", "old": "text that is there once", "new": "text to put there"}}.')
        texts, out = dict(self.texts), []
        for n, r in enumerate(raw, 1):
            text = texts.get(r["file"])
            if text is None:
                raise NeedsInput(f"change {n}: there is no Python file {r['file']!r}. There are: {', '.join([f for f in texts if not model.is_test(f)][:10])}.")
            if model.is_test(r["file"]):
                raise NeedsInput(f"change {n}: {r['file']} is a test. A fix has to leave the tests alone.")
            if not r["old"] or text.count(r["old"]) != 1:
                raise NeedsInput(f"change {n}: the old text is in {r['file']} {text.count(r['old']) if r['old'] else 0} times, and has to be there once.")
            at = text.index(r["old"])
            first = text.rfind("\n", 0, at) + 1
            last = text.find("\n", at + len(r["old"]) - 1) + 1 or len(text)
            e = Edit(r["file"], text.count("\n", 0, first) + 1, text[first:last], text[first:at] + r["new"] + text[at + len(r["old"]) : last], "the change that was sent")
            out.append(e)
            texts[r["file"]] = model.applied(text, e)
        return out


def diff(texts: dict[str, str], edits: list[Edit]) -> str:
    after = dict(texts)
    for e in edits:
        after[e.file] = model.applied(after[e.file], e)
    out = []
    for name in sorted({e.file for e in edits}):
        for line in difflib.unified_diff(texts[name].splitlines(keepends=True), after[name].splitlines(keepends=True), f"a/{name}", f"b/{name}"):
            out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out)


class CodeRepair(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("pytest")
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, edits: list[Edit], others: list[Edit] = [], **extra: Any) -> Candidate:  # noqa: B006
        lines = sorted(data.score.items(), key=lambda s: (-s[1], s[0]))[:SHOWN]
        solution = {
            "edits": [vars(e) for e in edits], "diff": diff(data.texts, edits),
            "failing": [{"test": t, "why": data.before["why"].get(t, "")} for t in data.failing], "tests": len(data.failing) + len(data.passing),
            "suspects": [{"file": f, "line": n, "text": data.texts[f].splitlines()[n - 1].strip(), "score": round(s, 3)} for (f, n), s in lines],
            "others": [{**vars(e), "diff": diff(data.texts, [e])} for e in others[:SHOWN]],
        }
        size = sum(len(e.old.splitlines()) for e in edits)
        return Candidate(name=name, solution=solution, metrics={"failing_before": len(data.failing), "tests": solution["tests"], "lines_changed": size, "other_fixes": len(others), **extra}, score=size)

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "the code as it is", [])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if data.change and not attempt:
            return [self._candidate(data, "the change that was sent", data.change)]
        if attempt > bool(data.change):
            return []
        queue = sorted((x for f in {f for f, _ in data.score} for x in model.edits(f, data.texts[f], data.score)), key=lambda x: x[0])
        good, tried, late = model.search(data.runner, data.texts, [e for _, e in queue], data.failing, data.passing, 4 * data.params.test_seconds + 20, seconds)
        extra = {"edits_tried": tried, "edits_possible": len(queue)}
        c = self._candidate(data, "a small edit", good[:1], good[1:], **extra) if good else self._candidate(data, "no small edit works", [], **extra)
        c.time_limited = late
        return [c]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.test_seconds, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, findings = best.solution, best.metrics, []
        n = m["failing_before"]
        tests = f"{n} failing test{'s' if n != 1 else ''}"
        if s["suspects"]:
            x = s["suspects"][0]
            findings.append(Finding(status="estimate", text=f"The failing tests point to {x['file']} line {x['line']} most: {x['text']}"))
        if not s["edits"]:
            why = "The search ran out of time." if best.time_limited else "The fault needs more than one small edit."
            findings.append(Finding(status="uncertain", text=f"{why} {m['edits_tried']:,} of {m['edits_possible']:,} edits were tried. Send a change of your own as `change`, and it is tested the same way."))
            return f"No small edit fixes the {tests}.", findings
        where = ", ".join(dict.fromkeys(f"{e['file']} line {e['line']}" for e in s["edits"]))
        findings.append(Finding(status="verified", text=f"With the change, all {m['tests']} tests pass, {n} of which failed before."))
        if s["others"]:
            findings.append(Finding(status="uncertain", text=f"{m['other_fixes']} other small edits pass the same tests, so the tests do not settle which one is right. Compare them, or add a test that tells them apart."))
        findings.append(Finding(status="uncertain", text="Passing the tests does not make a change right. Read it before you use it. Your own files were not touched."))
        return f"A change to {where} makes the {tests} pass and breaks none of the others.", findings
