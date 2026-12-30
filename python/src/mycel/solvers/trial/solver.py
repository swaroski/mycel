from __future__ import annotations

import itertools
import math
import time
from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from . import model
from .check import check

FACTORS, LEVELS, TERMS = 15, 10, 60
SHOWN = 0.1  # overlaps below this are left out
USUAL = 0.8

MEANS = {
    "one factor at a time": "one change in each run",
    "full factorial": "every combination of levels",
    "fraction": "a regular part of all combinations",
    "Plackett-Burman": "balanced runs for many factors",
    "D-optimal": "runs chosen to measure all effects as precisely as possible",
}


class Params(Strict):
    matters: float | None = Field(None, gt=0, description="The smallest effect that matters, as the difference in the outcome between the lowest and the highest level")
    spread: float | None = Field(None, gt=0, description="The standard deviation of the outcome when the same run is repeated")
    interactions: list[str] = Field(default_factory=list, max_length=105, description="Pairs of factors that may act together, as `heat * time`, or `all`")
    blocks: int = Field(1, ge=1, le=16, description="Groups of runs, such as days or batches, whose differences must not disturb the effects")
    confidence: float = Field(0.95, ge=0.8, le=0.999, description="How sure to be before an effect counts as found")


def kind(raw: str) -> str:
    if raw.lower() not in ("number", "category"):
        raise ValueError(f"{raw!r} is not number or category")
    return raw.lower()


def power(size: float, freedom: int, confidence: float) -> float | None:
    """How often a t test finds an effect of so many standard errors."""
    from scipy import integrate, special

    if freedom < 1:
        return None
    line, scale = special.stdtrit(freedom, (1 + confidence) / 2), math.log(2) + freedom / 2 * math.log(freedom / 2) - math.lgamma(freedom / 2)
    # Averaged over what the runs may show as the spread, a share s of the true one. SciPy's own
    # noncentral distributions give no number for some sizes.
    seen = lambda s: (special.ndtr(size - line * s) + special.ndtr(-size - line * s)) * math.exp(scale - freedom * s * s / 2) * s ** (freedom - 1)  # noqa: E731
    top = 1 + 12 / math.sqrt(2 * freedom)
    return min(1.0, integrate.quad(seen, 0, top, points=sorted({min(top, max(0.0, p)) for p in (1.0, *((size + d) / line for d in (-7, 0, 7)))}), limit=200, epsabs=1e-11)[0])


def found_from(freedom: int, confidence: float) -> float | None:
    """The size, in standard errors, that is found four times out of five."""
    from scipy.optimize import brentq

    return brentq(lambda s: power(s, freedom, confidence) - USUAL, 0.01, 2000, xtol=1e-12) if freedom > 0 else None


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, self.seed = params, problem.seed
        rows, factors = tables.read(problem.datasets["factors"], {"factor": tables.text, "levels": tables.text}, {"kind": kind}), []
        for r in rows:
            name, levels = r["factor"], [v.strip() for v in r["levels"].replace("|", ";").split(";") if v.strip()]
            if name in [f.name for f in factors] or name.lower() in ("order", "block", "blocks") or "*" in name:
                raise NeedsInput(f"Line {r.line} of factors: {name!r} is there twice, or is a name that this solver uses. Give the factor another name.")
            try:
                amounts = [tables.number(v) for v in levels] if r["kind"] != "category" else None
            except ValueError:
                if r["kind"] == "number":
                    raise NeedsInput(f"Line {r.line} of factors: not every level of {name} is a number.") from None
                amounts = None
            if len(levels) < 2 or len(set(amounts or levels)) < len(levels):
                raise NeedsInput(f"Line {r.line} of factors: {name} needs at least two different levels, split by semicolons.")
            if len(levels) > LEVELS:
                raise TooLarge(f"{name} has {len(levels)} levels, and this solver takes {LEVELS}.")
            factors.append(model.Factor(name, levels, amounts))
        if len(factors) > FACTORS:
            raise TooLarge(f"There are {len(factors)} factors, and this solver takes {FACTORS}. Screen them in groups.")
        limits = {c.name: c for c in problem.limits()}
        runs, wanted_power = limits.get("runs"), limits.get("power")
        if runs is None or runs.op != "<=" or runs.value < 2:
            raise NeedsInput("Say how many runs you can do, as `runs <= number`.")
        if runs.value > model.MOST:
            raise TooLarge(f"This solver plans up to {model.MOST} runs.")
        if wanted_power and (wanted_power.op != ">=" or not 0 < wanted_power.value < 1):
            raise NeedsInput("Give the power as `power >= 0.8`, with a number below 1.")
        if wanted_power and not (params.matters and params.spread):
            raise NeedsInput("Power needs `matters`, the smallest effect that matters, and `spread`, the standard deviation of repeated runs.")
        self.most, self.power = int(runs.value), wanted_power.value if wanted_power else None
        at, wanted = {f.name.lower(): i for i, f in enumerate(factors)}, set()
        for text in params.interactions:
            if text.strip().lower() == "all":
                wanted |= {(i, j) for j in range(len(factors)) for i in range(j)}
                continue
            pair = [at.get(p.strip().lower()) for p in text.split("*")]
            if len(pair) != 2 or None in pair or pair[0] == pair[1]:
                raise NeedsInput(f"The interaction {text!r} does not name two factors. Write it as `{factors[0].name} * {factors[-1].name}`.")
            wanted.add(tuple(sorted(pair)))
        self.plan = model.Plan(factors, sorted(wanted), params.blocks)
        if self.plan.free > TERMS:
            raise TooLarge(f"The effects take {self.plan.free} unknowns, and this solver takes {TERMS}. Name fewer interactions or levels.")
        self.least = max(t.least for t in self.plan.terms)

    def best_power(self, n: int) -> float:
        """What a perfectly balanced design with n runs would reach. None can do better."""
        p = self.params
        return power(p.matters / p.spread / math.sqrt(self.least / n), n - self.plan.free, p.confidence) or 0.0


class ExperimentDesigner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, runs: np.ndarray, block: np.ndarray) -> Candidate:
        p, plan, n, rng = data.params, data.plan, len(runs), np.random.default_rng(data.seed)
        errors = plan.errors(runs, block)
        order = [int(r) for b in rng.permutation(plan.blocks) for r in rng.permutation(np.flatnonzero(block == b))]
        number = {b: i + 1 for i, b in enumerate(dict.fromkeys(int(block[r]) for r in order))}
        rows = [{"order": i + 1, "block": number[int(block[r])], **{f.name: f.levels[v] for f, v in zip(plan.factors, runs[r])}} for i, r in enumerate(order)]
        if errors is None:
            return Candidate(name=name, solution={"runs": rows, "effects": [], "mixed": [], "totals": {}}, metrics={"runs": n, "weakest_power": 0.0 if p.matters and p.spread else None}, score=math.inf)
        spread, freedom, effects = p.spread or 1.0, n - plan.free, []
        far = found_from(freedom, p.confidence)
        for t, e in zip(plan.terms, errors):
            chance = power(p.matters / (e * spread), freedom, p.confidence) if p.matters and p.spread else None
            effects.append({"effect": t.name, "kind": t.kind, "error": e * spread, "found_from": far and far * e * spread, "power": chance})
        mixed = self._mixed(plan, runs, block)
        chances = [e["power"] for e in effects if e["power"] is not None]
        totals = {"runs": n, "unknowns": plan.free, "spare_runs": freedom, "largest_error": max(errors) * spread, "weakest_power": min(chances) if chances else None, "efficiency": data.least / n / max(errors) ** 2}
        metrics = {"runs": n, "weakest_power": totals["weakest_power"] and round(totals["weakest_power"], 4), "largest_error": round(totals["largest_error"], 6), "efficiency": round(totals["efficiency"], 4), "fully_mixed": sum(m["overlap"] > 0.999 for m in mixed)}
        return Candidate(name=name, solution={"runs": rows, "effects": effects, "mixed": mixed, "totals": totals}, metrics=metrics, score=float(n) if data.power else max(errors))

    def _mixed(self, plan: model.Plan, runs: np.ndarray, block: np.ndarray) -> list[dict[str, Any]]:
        """Which effects move together over the runs: the largest correlation between them, each
        cleared of the blocks and an interaction also of its own factors."""
        dummies, names = np.eye(plan.blocks)[block], [f.name for f in plan.factors]
        others = [model.Term(f"{names[i]} * {names[j]}", "left out", (i, j), [], 0) for i, j in itertools.combinations(range(len(names)), 2) if (i, j) not in plan.wanted]

        def basis(t: model.Term) -> np.ndarray:
            own = [plan.columns(runs, plan.terms[i]) for i in t.of] if len(t.of) > 1 or t.kind == "curve" else []
            x, clear = plan.columns(runs, t), np.hstack([dummies, *own])
            u, s, _ = np.linalg.svd(x - clear @ np.linalg.lstsq(clear, x, rcond=None)[0], full_matrices=False)
            return u[:, s > 1e-7]

        called = lambda t: f"curve of {t.name}" if t.kind == "curve" else t.name  # noqa: E731
        every, out = [(t, basis(t)) for t in [*plan.terms, *others]], []
        for i, (a, x) in enumerate(every):
            if not x.size and a.kind == "left out":
                out.append({"effect": a.name, "with": "blocks and its own factors", "overlap": 1.0})
                continue
            for b, y in every[max(i + 1, len(plan.terms)) :]:
                overlap = float(np.linalg.norm(x.T @ y, 2)) if y.size else 0.0
                if overlap >= (0.999 if a.kind == "left out" else SHOWN):
                    out.append({"effect": called(a), "with": b.name, "overlap": min(1.0, round(overlap, 6))})
        return out

    def baseline(self, data: Data) -> Candidate:
        """One factor at a time from the first levels, again and again until the runs are used up."""
        k = len(data.plan.factors)
        tries = [np.zeros(k, dtype=int)] + [np.eye(k, dtype=int)[i] * v for i, f in enumerate(data.plan.factors) for v in range(1, len(f.levels))]
        runs = np.array([tries[i % len(tries)] for i in range(data.most)])
        return self._candidate(data, "one factor at a time", runs, np.arange(len(runs)) // len(tries) % data.plan.blocks)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        plan, ends = data.plan, time.monotonic() + seconds * 0.8
        fewest = plan.free + (1 if data.power else 0)
        if fewest > data.most:
            raise Infeasible([f"The effects to be found take at least {fewest} runs, and the limit is {data.most}. Allow {fewest} runs, or name fewer factors, levels or interactions."])
        if data.power is None:
            best = None
            for n in range(data.most, fewest - 1, -1):
                if best and math.sqrt(data.least / n) >= best[0] - 1e-9 or time.monotonic() > ends:
                    break
                for name, runs, block in model.designs(plan, n, data.seed, ends):
                    if (e := plan.errors(runs, block)) and (best is None or max(e) < best[0] - 1e-9):
                        best = (max(e), name, runs, block)
            chosen = [self._candidate(data, *best[1:])] if best else []
        else:
            least = next((n for n in range(fewest, model.MOST + 1) if data.best_power(n) >= data.power), None)
            chosen = []
            for n in range(least or model.MOST + 1, model.MOST + 1):
                if time.monotonic() > ends:
                    break
                of_size = [self._candidate(data, *d) for d in model.designs(plan, n, data.seed, ends)]
                good = [c for c in of_size if (c.solution["totals"].get("weakest_power") or 0) >= data.power]
                if good:
                    chosen = [min(good, key=lambda c: c.solution["totals"]["largest_error"])]
                    break
            if not chosen or chosen[0].metrics["runs"] > data.most:
                self._explain(data, least, chosen[0].metrics["runs"] if chosen else None)
            chosen[0].metrics["fewest_possible"] = chosen[0].solution["totals"]["fewest_possible"] = least
        for c in chosen:
            c.time_limited = time.monotonic() > ends
        return chosen

    def _explain(self, data: Data, least: int | None, enough: int | None) -> None:
        p, most = data.params, data.most
        size = found_from(most - data.plan.free, p.confidence) * p.spread * math.sqrt(data.least / most)
        reasons = [f"With {most} runs, even a perfectly balanced design finds an effect of {p.matters:g} in at most {data.best_power(most):.0%} of cases." if (least or most + 1) > most else f"No design with {most} runs was found that finds every effect of {p.matters:g} in {data.power:.0%} of cases."]
        reasons.append(f"{enough} runs would do." if enough else f"More than {model.MOST} runs would be needed.")
        reasons.append(f"With {most} runs, effects from about {size:.3g} on are found four times out of five.")
        raise Infeasible(reasons)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, p, t = best.solution, data.params, best.solution["totals"]
        unit, findings = "" if p.spread else " times the spread of repeated runs", []
        worst = max(s["effects"], key=lambda e: e["error"])
        chance = t["weakest_power"]
        share = lambda x: f"{math.floor(100 * x)}%"  # noqa: E731  never more than it is
        if chance is not None:
            before = baseline.metrics["weakest_power"]
            findings.append(Finding(status="estimate", text=f"An effect of {p.matters:g} is found in {share(chance)} of cases or more, whichever factor it belongs to. Changing one factor at a time in {baseline.metrics['runs']} runs finds it in {share(before)}." if before else f"An effect of {p.matters:g} is found in {share(chance)} of cases or more. Changing one factor at a time cannot measure all of these effects."))
        if worst["found_from"]:
            findings.append(Finding(status="estimate", text=f"The least certain effect is {worst['effect']}. It is found four times out of five when it is {worst['found_from']:.3g}{unit} or larger."))
        else:
            findings.append(Finding(status="uncertain", text="Every run is used up by the effects, so nothing is left to measure chance with. Add runs, or judge the effects against a spread known from before."))
        if least := t.get("fewest_possible"):
            findings.append(Finding(status="verified", text=f"No design with fewer than {least} runs can do it, however it is chosen." + ("" if least == t["runs"] else f" The search found none with fewer than {t['runs']}.")))
        full = [m for m in s["mixed"] if m["overlap"] > 0.999]
        main = [m for m in full if m["effect"] in {e["effect"] for e in s["effects"]} or m["effect"].startswith("curve of ")]
        part = [m for m in s["mixed"] if m["overlap"] <= 0.999]
        show = lambda rows: "; ".join(f"{m['effect']} with {m['with']}" for m in rows[:4]) + (f"; and {len(rows) - 4} more pairs" if len(rows) > 4 else "")  # noqa: E731
        if main:
            findings.append(Finding(status="uncertain", text=f"These cannot be told apart: {show(main)}. If one looks real, the other may be the cause."))
        if rest := [m for m in full if m not in main]:
            findings.append(Finding(status="uncertain", text=f"If two factors act together, these pairs look the same: {show(rest)}."))
        if part:
            findings.append(Finding(status="uncertain", text=f"{len(part)} pairs of effects overlap in part, the most {max(part, key=lambda m: m['overlap'])['effect']} with {max(part, key=lambda m: m['overlap'])['with']} ({max(m['overlap'] for m in part):.2f} of 1)."))
        if not s["mixed"]:
            findings.append(Finding(status="verified", text="No effect is mixed up with an interaction of two factors."))
        if any(f.amounts and len(f.levels) == 2 for f in data.plan.factors):
            findings.append(Finding(status="uncertain", text="A factor with two levels cannot show a curve. Add a level between them if the best setting may lie there."))
        if p.spread:
            findings.append(Finding(status="assumption", text=f"Repeated runs spread by {p.spread:g}. With twice that spread, about four times as many runs are needed."))
        findings.append(Finding(status="assumption", text="The runs are done in the order given, so that anything that drifts over time falls on all levels alike."))
        blocks = f" in {data.plan.blocks} blocks" if data.plan.blocks > 1 else ""
        return f"Do {t['runs']} runs{blocks}, in the order given ({best.name}, {MEANS[best.name]})." + (f" Every effect of {p.matters:g} is then found in at least {share(chance)} of cases." if chance is not None else ""), findings
