from __future__ import annotations

import itertools
import random
from typing import Any

from pydantic import Field, field_validator

from mycel import compute
from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import statistics, tables

from .check import check

MAX_ROWS, MAX_COLUMNS, MAX_KINDS = 100_000, 60, 12


class Params(Strict):
    outcome: str = Field("", description="The column the question is about. Left out, every pair of columns is searched")
    ignore: list[str] = Field(default_factory=list, max_length=100, description="Columns to leave out, such as notes or numbers that only name a row")
    most: int = Field(12, ge=1, le=50, description="The most hypotheses to test. More of them make each harder to confirm")
    confidence: float = Field(0.95, ge=0.8, le=0.999, description="How sure to be of all confirmed hypotheses together")

    @field_validator("ignore")
    @classmethod
    def _as_read(cls, names: list[str]) -> list[str]:
        return [n.strip().lower() for n in names]


class Data:
    def __init__(self, problem: Problem, params: Params):
        import numpy as np

        from . import model

        self.params = params
        rows = tables.read(problem.datasets["observations"], {}, {"unit": tables.text})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} rows, and this solver takes {MAX_ROWS:,}.")
        if len(rows) < 40:
            raise NeedsInput(f"There are {len(rows)} rows. It takes at least 40, since half are held back for testing.")
        names = [n for n in rows[0].raw if n != "unit"]
        self.outcome = params.outcome.strip().lower()
        if wrong := [n for n in [*params.ignore, *([self.outcome] if self.outcome else [])] if n not in names]:
            raise NeedsInput(f"There is no column called {', '.join(wrong)}. The columns are {', '.join(names[:30])}.")
        self.lines = [r.line for r in rows]
        self.columns: dict[str, model.Column] = {}
        self.left_out: list[str] = []
        for n in names:
            if n in params.ignore:
                continue
            raw = [(r.raw.get(n) or "").strip() for r in rows]
            kinds = sorted({v for v in raw if v})
            numbers = []
            for v in raw:
                try:
                    numbers.append(tables.number(v) if v else np.nan)
                except ValueError:
                    break
            if len(numbers) == len(raw) and len(kinds) > 2:
                self.columns[n] = model.Column(n, np.array(numbers), [])
            elif 2 <= len(kinds) <= MAX_KINDS:
                self.columns[n] = model.Column(n, np.array([kinds.index(v) if v else -1 for v in raw]), kinds)
            else:
                self.left_out.append(n)
        if self.outcome and self.outcome not in self.columns:
            raise NeedsInput(f"{self.outcome} is neither a number nor one of 2 to {MAX_KINDS} categories in every row.")
        if len(self.columns) < 2:
            raise NeedsInput("It takes at least two columns that hold numbers or a few categories.")
        if len(self.columns) > MAX_COLUMNS:
            raise TooLarge(f"There are {len(self.columns)} columns, and this solver takes {MAX_COLUMNS}. Name those that do not matter in `ignore`.")
        self.pairs = [(self.outcome, n) for n in self.columns if n != self.outcome] if self.outcome else list(itertools.combinations(self.columns, 2))
        # Whole units go to one half, so that the other half is new in earnest.
        units = [r["unit"] or f"line {r.line}" for r in rows]
        self.units = len(set(units)) if any(r["unit"] for r in rows) else None
        if self.units is not None and self.units < 20:
            raise NeedsInput(f"There are {self.units} units. It takes at least 20, since half of them are held back for testing.")
        order = sorted(set(units), key=units.index)
        random.Random(problem.seed).shuffle(order)
        first = set(order[: len(order) // 2])
        self.search = np.array([i for i, u in enumerate(units) if u in first])
        self.test = np.array([i for i, u in enumerate(units) if u not in first])


class HypothesisFinder(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("scipy")
        return Data(problem, params)

    def _proposed(self, data: Data, rows) -> list:
        from . import model

        least = max(8, len(rows) // 100)
        found = [h for a, b in data.pairs if (h := model.proposals(data.columns[a], data.columns[b], rows, least))]
        return sorted((h for h in found if h.chance <= 0.05), key=lambda h: (h.chance, h.a, h.b))

    def baseline(self, data: Data) -> Candidate:
        """Searching all rows and believing whatever looks unlikely by chance."""
        import numpy as np

        found = self._proposed(data, np.arange(len(data.lines)))
        return Candidate(name="believing every pattern", solution={}, metrics={"pairs_searched": len(data.pairs), "confirmed": len(found)})

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from . import model

        tested = self._proposed(data, data.search)
        dropped, tested = tested[data.params.most :], tested[: data.params.most]
        for h in tested:
            a, b = data.columns[h.a], data.columns[h.b]
            rows = model.both(a, b, data.test)
            h.rows = len(rows)
            h.tested, h.p = model.measure(h, a, b, rows)
        for h, corrected in zip(tested, statistics.holm([h.p for h in tested])):
            h.corrected = corrected
        rows = []
        for h in tested:
            sure = h.corrected <= 1 - data.params.confidence
            rows.append({
                "hypothesis": h.text(), "answer": "confirmed" if sure else "not confirmed", "strength_found": round(h.found, 6), "strength_tested": round(h.tested, 6),
                "p": float(f"{h.p:.6g}"), "p_corrected": float(f"{h.corrected:.6g}"), "rows_tested": h.rows,
                "column": h.a, "other": h.b, "kind": h.kind, "sign": h.sign, "group": h.group, "value": h.value,
                "explained_by": [{"column": n, "left": left} for n, left in model.explained(h, data.columns, data.test)] if sure else [],
            })
        solution = {"hypotheses": rows, "held_back": [data.lines[i] for i in data.test], "searched": [data.lines[i] for i in data.search], "columns": [{"column": c.name, "holds": "categories" if c.kinds else "numbers"} for c in data.columns.values()], "also_seen": len(dropped)}
        metrics = {"columns": len(data.columns), "pairs_searched": len(data.pairs), "tested": len(rows), "confirmed": sum(r["answer"] == "confirmed" for r in rows)}
        return [Candidate(name="found in one half, tested on the other", solution=solution, metrics=metrics)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, findings = best.solution, best.metrics, []
        chance = lambda p: "fewer than 1 in 10,000 cases" if p < 1e-4 else f"{p:.1%} of cases"  # noqa: E731
        for r in s["hypotheses"][:10]:
            if r["answer"] == "confirmed":
                findings.append(Finding(status="estimate", text=f"{r['hypothesis']}. Strength {r['strength_tested']:+.2f} on {r['rows_tested']:,} rows it was not found in, and chance alone gives one as strong in {chance(r['p_corrected'])}."))
                if r["explained_by"]:
                    findings.append(Finding(status="uncertain", text=f"Most of that goes away once {' or '.join(e['column'] for e in r['explained_by'][:3])} is taken into account, so it may be no link of its own."))
            else:
                findings.append(Finding(status="uncertain", text=f"{r['hypothesis']}. It looked so in the first half, at {r['strength_found']:+.2f}, and the other half does not confirm it, at {r['strength_tested']:+.2f}."))
        if s["also_seen"]:
            findings.append(Finding(status="uncertain", text=f"{s['also_seen']} weaker patterns were seen and not tested, because more tests make each one harder to confirm."))
        if data.left_out:
            findings.append(Finding(status="verified", text=f"Left out, as neither numbers nor a few categories: {', '.join(data.left_out[:10])}."))
        findings.append(Finding(status="assumption", text=f"Each {'unit' if data.units else 'row'} is independent of the others. A relationship is not a cause. Only an experiment can show one."))
        n = m["confirmed"]
        if not m["tested"]:
            return f"None of the {m['pairs_searched']} pairs of columns showed a pattern worth testing.", findings
        lead = next((r["hypothesis"] for r in s["hypotheses"] if r["answer"] == "confirmed"), None)
        return f"{n} of {m['tested']} hypotheses {'holds' if n == 1 else 'hold'} up on the half of the data that was held back." + (f" The clearest: {lead[0].lower() + lead[1:] if lead.startswith('Where') else lead}." if lead else ""), findings
