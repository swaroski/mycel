from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator

from mycel import compute
from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import statistics, tables

from .check import check

MAX_COMPARISONS, MAX_ROWS = 200, 200_000
ANSWERS = {"higher": "higher", "lower": "lower", "same": "no difference that matters", "open": "no difference shown"}


class Params(Strict):
    control: str = Field("", description="The group the others are compared with. Left out, every pair is compared")
    outcomes: list[str] = Field(default_factory=list, max_length=50, description="The columns to compare. Left out, every other column is")
    confidence: float = Field(0.95, ge=0.8, le=0.999, description="How sure to be before calling a difference real")
    matters_from: float | None = Field(None, gt=0, description="The smallest difference that would matter, in the outcome's own unit")
    shuffles: int = Field(10_000, ge=1000, le=200_000, description="How often the labels are dealt again at random")

    @field_validator("outcomes")
    @classmethod
    def _as_read(cls, names: list[str]) -> list[str]:
        return list(dict.fromkeys(n.strip().lower() for n in names))


class Data:
    def __init__(self, problem: Problem, params: Params):
        import numpy as np

        self.params, self.seed = params, problem.seed
        rows = tables.read(problem.datasets["measurements"], {"group": tables.text}, {"unit": tables.text})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} rows, and this solver takes {MAX_ROWS:,}.")
        names = [c for c in rows[0].raw if c not in ("group", "unit")]
        self.outcomes = params.outcomes or names
        if missing := [o for o in self.outcomes if o not in names]:
            raise NeedsInput(f"There is no column called {', '.join(missing)}. The columns are {', '.join(names) or 'only group'}.")
        if not self.outcomes:
            raise NeedsInput("Add a column with what was measured.")
        self.groups = list(dict.fromkeys(r["group"] for r in rows))
        if params.control and params.control not in self.groups:
            raise NeedsInput(f"There is no group called {params.control!r}. The groups are {', '.join(self.groups[:20])}.")
        if len(self.groups) < 2:
            raise NeedsInput("There is only one group, so there is nothing to compare it with.")
        self.paired = any(r["unit"] for r in rows)
        self.values: dict[str, dict[str, Any]] = {}
        self.missing: dict[str, int] = {}
        ask = []
        for o in self.outcomes:
            cells: dict[str, dict[Any, float]] = {g: {} for g in self.groups}
            self.missing[o] = 0
            for r in rows:
                if not r.raw.get(o):
                    self.missing[o] += 1
                    continue
                key = r["unit"] if self.paired else r.line
                if key is None or key in cells[r["group"]]:
                    raise NeedsInput(f"Line {r.line}: every unit needs a name, and one row in each group.")
                try:
                    cells[r["group"]][key] = tables.number(r.raw[o])
                except ValueError as e:
                    ask.append(f"Line {r.line}: {o} {e}. Name the numeric columns in `outcomes` if this is not one.")
            if self.paired:
                whole = [u for u in cells[self.groups[0]] if all(u in c for c in cells.values())]
                self.missing[o] = len(rows) - len(whole) * len(self.groups)
                cells = {g: {u: c[u] for u in whole} for g, c in cells.items()}
            short = [g for g, c in cells.items() if len(c) < 3]
            if short and not ask:
                ask.append(f"{o} needs at least 3 measurements in every group, and {', '.join(short[:5])} has fewer.")
            self.values[o] = {g: np.array(list(c.values())) for g, c in cells.items()}
        if ask:
            raise NeedsInput(ask[:5])
        self.pairs = [(g, params.control) for g in self.groups if g != params.control] if params.control else [(b, a) for i, a in enumerate(self.groups) for b in self.groups[i + 1 :]]
        if len(self.pairs) * len(self.outcomes) > MAX_COMPARISONS:
            raise TooLarge(f"That is {len(self.pairs) * len(self.outcomes)} comparisons, and this solver takes {MAX_COMPARISONS}. Name a control group.")
        self.earlier: list[tuple[str, float, float]] = []
        if "earlier" in problem.datasets:
            if len(self.pairs) > 1 or len(self.outcomes) > 1:
                raise NeedsInput("Earlier studies can be added to one comparison only: two groups and one outcome. Name the outcome in `outcomes`.")
            if not params.control:
                raise NeedsInput("Name the control group, so that the direction of the earlier differences is clear.")
            rows = tables.read(problem.datasets["earlier"], {"study": tables.text, "difference": tables.number, "standard_error": tables.positive}, {"checked": tables.text})
            # literature-finder leaves this column empty, for whoever compares the numbers with the paper.
            if "checked" in rows[0].raw and (nobody := [r["study"] for r in rows if not r["checked"]]):
                raise NeedsInput(f"Nobody has compared {', '.join(nobody[:5])}{' and others' if len(nobody) > 5 else ''} with the paper. Write who did in the column checked, or take the row out.")
            self.earlier = [(r["study"], r["difference"], r["standard_error"]) for r in rows]
            if any(e == 0 for _, _, e in self.earlier):
                raise NeedsInput("Every standard_error must be above 0.")


class ExperimentAnalyst(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def baseline(self, data: Data) -> Candidate:
        """Comparing each pair by itself, as if it were the only one."""
        from . import model

        alone = [model.compare(o, a, b, data.values[o][a], data.values[o][b], data.paired) for o in data.outcomes for a, b in data.pairs]
        found = sum(low > 0 or high < 0 for low, high in (c.interval(data.params.confidence) for c in alone))
        return Candidate(name="each comparison by itself", solution={}, metrics={"comparisons": len(alone), "differences_found": found})

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        import numpy as np

        from . import model

        p, rng, found = data.params, np.random.default_rng(data.seed), []
        for o in data.outcomes:
            for a, b in data.pairs:
                x, y = data.values[o][a], data.values[o][b]
                c = model.compare(o, a, b, x, y, data.paired)
                c.p = model.shuffled(c, x, y, data.paired, p.shuffles, rng)
                found.append(c)
        for c, corrected in zip(found, statistics.holm([c.p for c in found])):
            c.corrected = corrected
        rows = []
        for c in found:
            low, high = c.interval(p.confidence)
            base = float(data.values[c.outcome][c.control].mean())
            real = c.corrected <= 1 - p.confidence
            small = p.matters_from is not None and -p.matters_from < low and high < p.matters_from
            answer = "same" if small else ("higher" if c.difference > 0 else "lower") if real else "open"
            rows.append({
                "outcome": c.outcome, "group": c.group, "control": c.control, "answer": ANSWERS[answer], "difference": c.difference, "low": low, "high": high,
                "percent": round(100 * c.difference / abs(base), 2) if base else None, "p": round(c.p, 6), "p_corrected": round(c.corrected, 6), "detectable": c.detectable(p.confidence),
            })
        groups = [{"outcome": o, "group": g, "n": len(v), "average": float(v.mean()), "deviation": float((v - v[0]).std(ddof=1)), "middle": float(np.median(v))} for o in data.outcomes for g, v in data.values[o].items()]
        solution: dict[str, Any] = {"comparisons": rows, "groups": groups}
        if len(data.groups) > 2 and not data.paired:
            solution["variance"] = [{"outcome": o, **statistics.variance(list(data.values[o].values()))} for o in data.outcomes]
        if data.earlier:
            c = found[0]
            studies = [*data.earlier, ("this experiment", c.difference, c.error)]
            before = statistics.pool([(d, e) for _, d, e in data.earlier], p.confidence) if len(data.earlier) > 1 else None
            solution["studies"] = [{"study": s, "difference": d, "standard_error": e} for s, d, e in studies]
            solution["pooled"] = statistics.pool([(d, e) for _, d, e in studies], p.confidence)
            solution["pooled_before"] = before
        metrics = {"comparisons": len(found), "differences_found": sum(r["answer"] in ("higher", "lower") for r in rows), "smallest_p": min(r["p_corrected"] for r in rows)}
        return [Candidate(name="corrected for all comparisons", solution=solution, metrics=metrics)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, sure = best.solution, best.metrics, data.params.confidence
        rows, findings = s["comparisons"], []
        for r in sorted(rows, key=lambda r: r["p_corrected"])[:6]:
            size = f"{r['difference']:+.4g} on {r['outcome']} for {r['group']} against {r['control']}, {sure:.0%} interval {r['low']:.4g} to {r['high']:.4g}"
            if r["answer"] in ("higher", "lower"):
                findings.append(Finding(status="estimate", text=f"{size}. Shuffled labels give one this clear in {'fewer than 0.1%' if r['p'] < 0.001 else format(r['p'], '.1%')} of cases."))
            elif r["answer"] == ANSWERS["same"]:
                findings.append(Finding(status="estimate", text=f"{size}. All of it is below the {data.params.matters_from:g} that would matter."))
            else:
                findings.append(Finding(status="uncertain", text=f"{size}. This may be chance. A true difference of {r['detectable']:.3g} would be found four times out of five."))
        if (alone := baseline.metrics["differences_found"]) > m["differences_found"]:
            findings.append(Finding(status="uncertain", text=f"Taken one by one, {alone} of {len(rows)} comparisons look real. With this many, some do by chance."))
        if left := {o: n for o, n in data.missing.items() if n}:
            findings.append(Finding(status="uncertain", text=f"Left out for missing values: {', '.join(f'{o} in {n} of the rows' for o, n in left.items())}. If they are missing for a reason, the result is off."))
        if "pooled" in s:
            p, own = s["pooled"], rows[0]
            findings.append(Finding(status="estimate", text=f"All {len(s['studies'])} studies together give {p['difference']:+.4g}, {sure:.0%} interval {p['low']:.4g} to {p['high']:.4g}."))
            if p["p_disagreement"] < 0.1:
                findings.append(Finding(status="uncertain", text=f"The studies contradict each other more than chance explains: {p['disagreement']:.0%} of the spread between them is real. Look for what they did differently."))
            else:
                findings.append(Finding(status="estimate", text="The studies agree as well as chance allows."))
            signs = [x["study"] for x in s["studies"][:-1] if x["difference"] * own["difference"] < 0 and abs(x["difference"]) > 1.96 * x["standard_error"]]
            if signs:
                findings.append(Finding(status="verified", text=f"{', '.join(signs)} found a clear difference the other way."))
        findings.append(Finding(status="assumption", text="Pairs are independent of each other." if data.paired else "Each row is independent of the others, and the groups were formed by chance."))
        n = m["differences_found"]
        if len(rows) == 1:
            r = rows[0]
            what = {"higher": f"{r['outcome']} is higher", "lower": f"{r['outcome']} is lower"}.get(r["answer"])
            return (f"{what} with {r['group']} than with {r['control']}, by {abs(r['difference']):.4g}." if what else f"There is {r['answer']} in {r['outcome']} between {r['group']} and {r['control']}."), findings
        return f"{n or 'None'} of {len(rows)} comparisons {'show' if n != 1 else 'shows'} a difference beyond chance.", findings
