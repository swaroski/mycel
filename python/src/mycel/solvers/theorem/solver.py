from __future__ import annotations

import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict

from . import lean
from .check import check

_OPEN = re.compile(r":=\s*(?:by\s+)?sorry\b")
_THEOREM = re.compile(r"^[ \t]*(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|nonrec|noncomputable)\s+)*(?:theorem|lemma)\s+(\S+)", re.M)
_DEFINITION = re.compile(r"^[ \t]*(?:@\[[^\]]*\]\s*)?(?:(?:protected|noncomputable)\s+)*(?:def|abbrev)\s+([^\s:({\[]+)", re.M)
_SCOPE = re.compile(r"^[ \t]*(?:noncomputable\s+)?(namespace|section|mutual|end)\b[ \t]*([^\s]*)", re.M)
_NAMED = re.compile(r"[({]\s*([^\W\d]\w*(?:\s+[^\W\d]\w*)*)\s*:")
# From quick and plain to slow and strong. Each is tried on every theorem that is
# open. KNOWN stands for the definitions above it and the theorems already proved.
METHODS = [
    "rfl", "decide", "omega", "simp", "grind", "(intros; omega)", "(simp [KNOWN]; done)", "(simp [KNOWN] <;> omega)", "grind [KNOWN]",
    "(simp only [KNOWN]; split <;> simp_all <;> omega)", "(repeat' constructor) <;> grind [KNOWN]", "exact?",
]
AFTER_CASES = ["simp_all [KNOWN]", "grind [KNOWN]", "(simp_all [KNOWN]; omega)"]
VARIABLES = 4


def theorems(text: str, what: re.Pattern = _THEOREM) -> list[tuple[int, str]]:
    """Where each theorem is named, and its name in full."""
    out, scope = [], []
    for m in sorted([*what.finditer(text), *_SCOPE.finditer(text)], key=lambda m: m.start()):
        if m.re is what:
            name = m[1].removeprefix("_root_.")
            out.append((m.start(1), name if name != m[1] else ".".join([*(s for s in scope if s), name])))
        elif m[1] == "end":
            del scope[-1:]
        else:
            scope.append(m[2] if m[1] == "namespace" else "")
    return out


class Params(Strict):
    seconds: float = Field(60, gt=0, le=600, description="How long Lean may take over the file once")


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params = params
        self.text = self._read(problem, "statements")
        self.proofs = self._read(problem, "proofs") if "proofs" in problem.datasets else None
        self.names = theorems(self.text)
        self.definitions = theorems(self.text, _DEFINITION)
        self.open = [m for m in _OPEN.finditer(self.text)]
        if not self.names:
            raise NeedsInput("There is no theorem in statements. Write each one as `theorem its_name (n : Nat) : what_holds := sorry`.")
        with tempfile.TemporaryDirectory() as folder:
            done, said = lean.compiled(self.text, Path(folder), params.seconds)
        if not done:
            raise NeedsInput("Lean did not finish the statements in time. Give more `seconds`, or fewer statements.")
        if wrong := [f"statements line {line}: {text.splitlines()[0]}" for line, _, how, text in said if how == "error"]:
            raise NeedsInput(wrong[:5])

    def _read(self, problem: Problem, role: str) -> str:
        try:
            text = Path(problem.datasets[role]).read_text("utf-8")
        except UnicodeDecodeError:
            raise NeedsInput(f"{role} is not a text file in UTF-8.") from None
        if why := lean.refused(text):
            raise NeedsInput(f"{role} {why}.")
        return text

    def of(self, gap: re.Match) -> int:
        """Which theorem a gap is in: the last one named before it."""
        return max((i for i, (at, _) in enumerate(self.names) if at < gap.start()), default=-1)

    def variables(self, gap: re.Match) -> list[str]:
        """The things in the statement to go through case by case."""
        head = self.text[self.names[i][0] if (i := self.of(gap)) >= 0 else 0 : gap.start()]
        return list(dict.fromkeys(v for m in _NAMED.finditer(head) for v in m[1].split()))[:VARIABLES]

    def filled(self, methods: dict[int, str]) -> str:
        """The text with some gaps filled."""
        gaps = iter(range(len(self.open)))
        return _OPEN.sub(lambda gap: f":= by {methods[i]}" if (i := next(gaps)) in methods else gap[0], self.text)


def search(data: Data, seconds: float) -> tuple[dict[int, str], int, bool]:
    """A method for each gap that one closes, how many were tried, and whether time ran out."""
    stop, found, tried = time.monotonic() + seconds, {}, 0

    def method(i: int, pattern: str) -> str:
        """Fills in what can be used at this gap. Without anything, the brackets go too."""
        gap = data.open[i]
        proved = [n for at, n in data.names if at < data.names[data.of(gap)][0] and n in {data.names[data.of(data.open[k])][1] for k in found}]
        known = ", ".join([n for at, n in data.definitions if at < gap.start()] + proved)
        return pattern.replace("KNOWN", known) if known else pattern.replace(" [KNOWN]", "")

    def attempt(methods: dict[int, str]) -> set[int]:
        """The gaps that these methods close. An error counts against the theorem it is in."""
        text = data.filled({**found, **methods})
        with tempfile.TemporaryDirectory() as folder:
            done, said = lean.compiled(text, Path(folder), max(1.0, min(data.params.seconds, stop - time.monotonic())))
        heads = [text.count("\n", 0, at) + 1 for at, _ in theorems(text)]
        bad = {max((i for i, h in enumerate(heads) if h <= line), default=-1) for line, _, how, _ in said if how == "error"}
        return {i for i in methods if data.of(data.open[i]) not in bad} if done and -1 not in bad else set()

    plans: list[dict[int, str]] = [dict.fromkeys(range(len(data.open)), m) for m in METHODS]
    for how in AFTER_CASES:
        for n in range(VARIABLES):
            plan = {}
            for i, gap in enumerate(data.open):
                if len(names := data.variables(gap)) > n:
                    others = " ".join(v for v in names if v != names[n])
                    # First with the other things free to change from step to step.
                    plan[i] = f"first | (induction {names[n]} generalizing {others} <;> {how}; done) | (induction {names[n]} <;> {how}; done)" if others else f"(induction {names[n]} <;> {how}; done)"
            plans.append(plan)
    before = -1
    with ThreadPoolExecutor(4) as pool:
        # What was proved can help with the rest, so go round until nothing new comes.
        while before < len(found) < len(data.open):
            before = len(found)
            for k in range(0, len(plans), 4):
                batch = [b for p in plans[k : k + 4] if (b := {i: method(i, m) for i, m in p.items() if i not in found})]
                if batch and time.monotonic() >= stop:
                    return found, tried, True
                tried += len(batch)
                for methods, good in zip(batch, list(pool.map(attempt, batch))):
                    for i in good:
                        found.setdefault(i, methods[i])
    return found, tried, False


class TheoremProver(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("lean")
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, text: str, **extra: Any) -> Candidate:
        with tempfile.TemporaryDirectory() as folder:
            _, said = lean.compiled(text + "".join(f"\n#print axioms {n}" for _, n in data.names), Path(folder), data.params.seconds)
        # Lean answers "'name' depends on axioms: [...]", or that it depends on none.
        proved = {m[1] for _, _, how, t in said if how == "information" and "sorryAx" not in t and (m := re.match(r"'(.+?)' (?:depends|does not depend) on", t))}
        methods = extra.get("methods", {})
        rows = [{"name": n, "line": data.text.count("\n", 0, at) + 1, "proved": n in proved, "method": methods.get(n, "as written") if n in proved else ""} for at, n in data.names]
        done = sum(r["proved"] for r in rows)
        return Candidate(name=name, solution={"theorems": rows, "file": text}, metrics={"theorems": len(rows), "proved": done, "methods_tried": extra.get("tried", 0)}, score=len(rows) - done, time_limited=extra.get("late", False))

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "the statements as they are", data.text)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        if data.proofs is not None:
            return [self._candidate(data, "the proofs that were sent", data.proofs)]
        found, tried, late = search(data, seconds)
        names = {data.names[data.of(data.open[i])][1]: m for i, m in found.items()}
        return [self._candidate(data, "Lean's automatic methods", data.filled(found), methods=names, tried=tried, late=late)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.seconds, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        rows, findings = best.solution["theorems"], []
        left = [r["name"] for r in rows if not r["proved"]]
        done = len(rows) - len(left)
        if best.verified:
            findings.append(Finding(status="verified", text=f"{'Each' if done > 1 else 'It'} follows from the definitions in the file and the axioms of Lean's library, for every value, not only for the ones that were tried."))
        if left:
            findings.append(Finding(status="uncertain", text=f"Not proved: {', '.join(left[:10])}{' and more' if len(left) > 10 else ''}. That does not make a statement false. {'The search ran out of time. ' if best.time_limited else ''}Send proofs of your own as `proofs`, and they are checked the same way."))
        findings.append(Finding(status="assumption", text="The statements say what you mean. Read them, because nothing here can check that."))
        return f"{done} of {len(rows)} statements {'is' if done == 1 else 'are'} proved." if left else f"{'All ' + str(done) + ' statements are' if done > 1 else 'The statement is'} proved.", findings
