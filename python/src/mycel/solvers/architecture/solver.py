from __future__ import annotations

import math
from collections import Counter
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict
from mycel.skills import tables

from . import model
from .check import check


class Params(Strict):
    tests: bool = Field(False, description="Read the tests of a Python project as well")


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.names, self.weight, self.where = model.read(problem, params.tests)
        self.layers: list[tuple[str, float]] = []
        if "layers" in problem.datasets:
            self.layers = [(r["prefix"], r["layer"]) for r in tables.read(problem.datasets["layers"], {"prefix": tables.text, "layer": tables.number})]
            if len({p for p, _ in self.layers}) != len(self.layers):
                raise NeedsInput("Every prefix in layers can be there once.")
        self.affects = model.affected(self.names, self.weight)
        self.circles = model.circles(self.names, self.weight)

    def layer(self, module: str) -> float | None:
        fits = [(len(p), n) for p, n in self.layers if module == p or module.startswith((p + ".", p + "/", p + "::"))]
        return max(fits)[1] if fits else None


class ArchitectureReview(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def _candidate(self, d: Data, name: str, cuts: set[model.Edge], proof: list[tuple[list[str], float]]) -> Candidate:
        uses, used = Counter(a for a, _ in d.weight), Counter(b for _, b in d.weight)
        of = {n: i + 1 for i, g in enumerate(d.circles) for n in g}
        row = lambda a, b: {"module": a, "uses": b, "count": d.weight[a, b], "where": d.where[a, b]}  # noqa: E731
        wrong = [row(a, b) for a, b in sorted(d.weight) if (x := d.layer(a)) is not None and (y := d.layer(b)) is not None and y > x]
        solution = {
            "cuts": [row(a, b) for a, b in sorted(cuts, key=lambda e: (of[e[0]], e))],
            "circles": [{"circle": i + 1, "modules": g} for i, g in enumerate(d.circles)],
            "modules": [{"module": n, "uses": uses[n], "used_by": used[n], "affects": d.affects[n], "circle": of.get(n)} for n in sorted(d.names, key=lambda n: (-d.affects[n], n))],
            "violations": wrong, "proof": [{"circle": c, "weight": w} for c, w in proof],
        }
        places, n = sum(d.weight[e] for e in cuts), len(d.names)
        metrics: dict[str, Any] = {
            "modules": n, "uses": len(d.weight), "circles": len(d.circles), "modules_in_circles": len(of), "cuts": len(cuts), "places_to_change": places,
            "violations": len(wrong), "reach": round(sum(d.affects.values()) / max(1, n * (n - 1)), 4),
        }
        return Candidate(name=name, solution=solution, metrics=metrics, score=places)

    def baseline(self, d: Data) -> Candidate:
        return self._candidate(d, "every use that leads back", model.greedy(d.names, d.weight), [])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        cuts, proven, proof = model.cheapest(data.names, data.weight, seconds * 0.8)
        best = self._candidate(data, "fewest places to change", cuts, proof)
        # Places are whole, so the bound may be rounded up.
        best.metrics |= {"at_least": math.ceil(sum(w for _, w in proof) - 1e-4), "proven_optimal": proven}
        best.time_limited = not proven
        return [best]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s, findings = best.metrics, best.solution, []
        if not data.circles:
            text = f"None of the {m['modules']} modules is in a circle."
        else:
            text = f"{m['modules_in_circles']} of {m['modules']} modules are in {m['circles']} circle{'s' if m['circles'] > 1 else ''}. Removing {m['cuts']} uses, in {m['places_to_change']} places, breaks all of them. Removing every use that leads back would take {baseline.metrics['places_to_change']} places."
            if m["at_least"] >= m["places_to_change"]:
                findings.append(Finding(status="verified", text=f"No set of cuts with fewer than {m['places_to_change']} places breaks every circle."))
            elif m["proven_optimal"]:
                findings.append(Finding(status="estimate", text=f"The optimizer found nothing cheaper. The checker can only confirm that at least {m['at_least']} places are needed."))
            else:
                findings.append(Finding(status="uncertain", text=f"The search stopped on its time limit. At least {m['at_least']} places are needed."))
        top = s["modules"][0]
        if top["affects"]:
            findings.append(Finding(status="verified", text=f"A change to {top['module']} can reach {top['affects']} other modules, more than one to any other."))
        if data.layers:
            findings.append(Finding(status="verified", text=f"{m['violations']} uses go from a lower layer to a higher one." + (f" The first is {s['violations'][0]['module']} using {s['violations'][0]['uses']}, at {s['violations'][0]['where']}." if s["violations"] else "")))
            if loose := sum(data.layer(n) is None for n in data.names):
                findings.append(Finding(status="uncertain", text=f"{loose} modules match no layer, so nothing was checked for them."))
        findings.append(Finding(status="unverified", text="Whether a cut makes sense is for somebody who knows the program to say."))
        return text, findings
