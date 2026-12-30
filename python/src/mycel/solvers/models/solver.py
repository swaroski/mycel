from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables
from mycel.skills.statistics import holm

from .check import check

MOST_ROWS, MOST_MODELS = 200_000, 40
YES = {"yes": True, "true": True, "1": True, "no": False, "false": False, "0": False}


class Params(Strict):
    confidence: float = Field(0.9, ge=0.5, le=0.999, description="How sure to be that the quality of a choice is above the floor")
    check_cost: float = Field(0.0, ge=0, description="What one run of the check behind `accepted` costs, in the currency of the prices")


def yes(raw: str) -> bool:
    if raw.lower() not in YES:
        raise ValueError(f"{raw!r} is not yes or no")
    return YES[raw.lower()]


def share(raw: str) -> float:
    value = tables.number(raw)
    if not 0 <= value <= 1:
        raise ValueError(f"{raw!r} is not between 0 and 1. Divide by the highest score there is")
    return value


def surprise(mean: float, floor: float) -> float:
    """How far a measured average is from a floor below it (Kullback and Leibler's measure)."""
    part = lambda a, b: a * math.log(a / b) if a else 0.0  # noqa: E731
    return math.inf if floor >= 1 else part(mean, floor) + part(1 - mean, 1 - floor)


def luck(scores: list[float], floor: float) -> float:
    """The most likely it can be that a model at or under the floor scores this well."""
    from scipy.stats import binom

    n, total = len(scores), math.fsum(scores)
    if floor <= 0:
        return 0.0
    if floor >= 1 or total / n <= floor:
        return 1.0
    if all(s in (0, 1) for s in scores):
        return float(binom.sf(total - 1, n, floor))
    return math.exp(-n * surprise(total / n, floor))  # Hoeffding's bound, for any scores between 0 and 1


@dataclass
class Option:
    first: str
    then: str
    scores: list[float]
    cost: float  # of one call, on average
    seconds: float | None
    sent_on: float

    @property
    def quality(self) -> float:
        return math.fsum(self.scores) / len(self.scores)


class Data:
    def __init__(self, problem: Problem, params: Params):
        files, self.params = problem.datasets, params
        limits = {c.name: c for c in problem.limits()}
        for name, op in (("quality", ">="), ("seconds", "<=")):
            if name in limits and (limits[name].op != op or limits[name].value < 0):
                raise NeedsInput(f"Give {name} as `{name} {op} number`, with a number that is not negative.")
        if "quality" in limits and limits["quality"].value > 1:
            raise NeedsInput("The floor for quality is a share, from 0 to 1.")
        self.seconds = limits["seconds"].value if "seconds" in limits else None

        self.prices = {}
        for r in tables.read(files["prices"], {"model": tables.text, "input": tables.positive, "output": tables.positive}, {"per_call": tables.positive}):
            if r["model"] in self.prices:
                raise NeedsInput(f"Line {r.line} of prices gives a second price for {r['model']}. Keep one.")
            self.prices[r["model"]] = r
        self.calls, self.floors = {}, {}
        for r in tables.read(files["tasks"], {"kind": tables.text, "calls": tables.positive}, {"quality": share}):
            if r["kind"] in self.calls:
                raise NeedsInput(f"Line {r.line} of tasks names {r['kind']} a second time. Add the calls up in one row.")
            if r["quality"] is None and "quality" not in limits:
                raise NeedsInput(f"Say how good {r['kind']} has to be, as `quality >= number` or in a column `quality` in tasks.")
            self.calls[r["kind"]] = r["calls"]
            self.floors[r["kind"]] = limits["quality"].value if r["quality"] is None else r["quality"]
        if not sum(self.calls.values()):
            raise NeedsInput("There are no calls in tasks. Fill in `calls`.")

        number = tables.positive
        rows = tables.read(files["results"], {"kind": tables.text, "item": tables.text, "model": tables.text, "quality": share, "tokens_in": number, "tokens_out": number}, {"setting": tables.text, "seconds": number, "accepted": yes})
        if len(rows) > MOST_ROWS:
            raise TooLarge(f"There are {len(rows):,} results, and this solver takes {MOST_ROWS:,}. Draw items at random, the same for every model.")
        # kind -> model with its setting -> item -> its row and what it cost
        self.results: dict[str, dict[str, dict[str, tuple[Any, float]]]] = defaultdict(lambda: defaultdict(dict))
        for r in rows:
            if r["model"] not in self.prices:
                raise NeedsInput(f"Line {r.line} of results uses {r['model']}, which has no price. Add it to prices.")
            if self.seconds is not None and r["seconds"] is None:
                raise NeedsInput(f"Line {r.line} of results has no seconds, and there is a limit on them.")
            name, p = f"{r['model']} ({r['setting']})" if r["setting"] else r["model"], self.prices[r["model"]]
            mine = self.results[r["kind"]][name]
            if r["item"] in mine:
                raise NeedsInput(f"Line {r.line} of results has {name} on item {r['item']} a second time. Average repeated runs of an item into one row.")
            mine[r["item"]] = (r, (r["tokens_in"] * p["input"] + r["tokens_out"] * p["output"]) / 1e6 + (p["per_call"] or 0.0))
        if missing := [k for k in self.calls if k not in self.results]:
            raise NeedsInput(f"There are no results for {', '.join(missing[:5])}. Measure some items of that kind, or take it out of tasks.")
        if busy := [k for k in self.calls if len(self.results[k]) > MOST_MODELS]:
            raise TooLarge(f"{busy[0]} has {len(self.results[busy[0]])} models with their settings, and this solver takes {MOST_MODELS}.")
        self.options = {k: self._options(self.results[k]) for k in self.calls}

    def _options(self, results: dict[str, dict[str, tuple[Any, float]]]) -> list[Option]:
        mean = lambda values: math.fsum(values) / len(values)  # noqa: E731
        time = lambda rows: mean([r["seconds"] for r in rows]) if all(r["seconds"] is not None for r in rows) else None  # noqa: E731
        out = [Option(m, "", [r["quality"] for r, _ in items.values()], mean([c for _, c in items.values()]), time([r for r, _ in items.values()]), 0.0) for m, items in results.items()]
        cost = {o.first: o.cost for o in out}
        for a, one in results.items():
            if any(r["accepted"] is None for r, _ in one.values()):
                continue
            for b, two in results.items():
                both = [i for i in one if i in two]
                if cost[a] >= cost[b] * (1 - 1e-12) or not both:
                    continue
                kept = {i: one[i][0]["accepted"] for i in both}
                timed = all(x[i][0]["seconds"] is not None for x in (one, two) for i in both)
                out.append(Option(
                    a, b, [(one if kept[i] else two)[i][0]["quality"] for i in both], mean([one[i][1] + (0.0 if kept[i] else two[i][1]) for i in both]) + self.params.check_cost,
                    mean([one[i][0]["seconds"] + (0.0 if kept[i] else two[i][0]["seconds"]) for i in both]) if timed else None, 1 - sum(kept.values()) / len(both),
                ))
        return out

    def doubts(self, kind: str, floor: float) -> list[float]:
        return holm([luck(o.scores, floor) for o in self.options[kind]])

    def quick(self, o: Option) -> bool:
        return self.seconds is None or (o.seconds is not None and o.seconds <= self.seconds + 1e-9)


class LlmOptimizer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("scipy")
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, picks: dict[str, Option], claim: bool = False) -> Candidate:
        """`claim` adds the table of all options, which says that none is cheaper."""
        table, choices, level = [], [], 1 - data.params.confidence + 1e-12
        for kind, options in data.options.items():
            for o, doubt in zip(options, data.doubts(kind, data.floors[kind])):
                row = {"kind": kind, "first": o.first, "then": o.then, "items": len(o.scores), "quality": o.quality, "doubt": doubt, "sent_on": o.sent_on, "cost_per_call": o.cost, "seconds": o.seconds, "allowed": doubt <= level and data.quick(o)}
                table.append(row)
                if o is picks[kind]:
                    n = data.calls[kind]
                    choices.append({"kind": kind, "calls": n, **{k: row[k] for k in ("first", "then", "quality", "doubt", "sent_on", "cost_per_call", "seconds")}, "floor": data.floors[kind], "cost": n * o.cost})
        cost, calls = math.fsum(c["cost"] for c in choices), math.fsum(data.calls.values())
        metrics = {"cost": round(cost, 2), "cost_per_call": round(cost / calls, 6), "lowest_quality": round(min(c["quality"] for c in choices), 4), "pairs_used": sum(bool(c["then"]) for c in choices), "options": len(table)}
        solution: dict[str, Any] = {"choices": choices, "totals": {"cost": cost, "calls": calls}}
        return Candidate(name=name, solution=solution | ({"options": table} if claim else {}), metrics=metrics, score=cost)

    def baseline(self, data: Data) -> Candidate:
        """The model that does best over all calls, for everything."""
        alone = {k: {o.first: o for o in options if not o.then} for k, options in data.options.items()}
        everywhere = [m for m in next(iter(alone.values())) if all(m in a for a in alone.values())]
        if not everywhere:  # no model was measured on every kind
            return self._candidate(data, "one model for everything", {k: max(a.values(), key=lambda o: (o.quality, -o.cost)) for k, a in alone.items()})
        best = max(everywhere, key=lambda m: (round(sum(data.calls[k] * a[m].quality for k, a in alone.items()), 9), -sum(data.calls[k] * a[m].cost for k, a in alone.items())))
        return self._candidate(data, "one model for everything", {k: a[best] for k, a in alone.items()})

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        picks, reasons, level = {}, [], 1 - data.params.confidence + 1e-12
        for kind, options in data.options.items():
            good = [o for o, doubt in zip(options, data.doubts(kind, data.floors[kind])) if doubt <= level and data.quick(o)]
            if good:
                picks[kind] = min(good, key=lambda o: (o.cost, -o.quality, o.first, o.then))
            else:
                reasons.append(self._explain(data, kind))
        if reasons:
            raise Infeasible(reasons, [Check(name="infeasible", kind="constraint", passed=True, detail="every model and every pair was tried")])
        return [self._candidate(data, "cheapest that is shown to be good enough", picks, claim=True)]

    def _explain(self, data: Data, kind: str) -> str:
        options, floor, level = data.options[kind], data.floors[kind], 1 - data.params.confidence + 1e-12
        quick = [o for o in options if data.quick(o)]
        if not quick:
            times = [o.seconds for o in options if o.seconds is not None]
            return f"{kind}: no model answers within {data.seconds:g} seconds on average. The fastest takes {min(times):.3g}."
        low, high = 0.0, 1.0
        for _ in range(40):  # the highest floor that one of them is shown to keep
            middle = (low + high) / 2
            ok = any(d <= level and data.quick(o) for o, d in zip(options, data.doubts(kind, middle)))
            low, high = (middle, high) if ok else (low, middle)
        top = max(quick, key=lambda o: o.quality)
        text = f"{kind}: no {'model' if data.seconds is None else 'model that is fast enough'} is shown to reach {floor:g}. "
        if top.quality > floor and floor < 1:
            text += f"{label(top)} averages {top.quality:.3g} on {len(top.scores)} items, and about {self._needed(data, kind, top):,} items at that average would show it."
        else:
            text += f"The best average is {top.quality:.3g}, by {label(top)}."
        return text + f" With these results a floor of {math.floor(low * 1000) / 1000:g} would do."

    def _needed(self, data: Data, kind: str, o: Option) -> int:
        """How many items would settle it if the average stayed the same."""
        return max(len(o.scores) + 1, math.ceil(math.log(len(data.options[kind]) / (1 - data.params.confidence)) / surprise(o.quality, data.floors[kind])))

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.confidence, params.check_cost, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, sure, findings = best.metrics, baseline.metrics, data.params.confidence, []
        for c in best.solution["choices"]:
            then = f", then {c['then']} for the {c['sent_on']:.0%} that the check does not accept" if c["then"] else ""
            findings.append(Finding(status="estimate", text=f"{c['kind']}: {c['first']}{then}. Quality {c['quality']:.3g} against a floor of {c['floor']:g}, at {1000 * c['cost_per_call']:,.3g} per 1,000 calls."))
        one = baseline.solution["choices"]
        same = len({c["first"] for c in one}) == 1
        findings.append(Finding(status="verified", text=f"{one[0]['first'] if same else 'The best model of each kind'} for everything would cost {b['cost']:,.2f}, against {m['cost']:,.2f} here."))
        for kind, options in data.options.items():
            pick = next(c for c in best.solution["choices"] if c["kind"] == kind)
            maybe = [o for o in options if o.quality > data.floors[kind] and o.cost < pick["cost_per_call"] - 1e-12 and data.quick(o)]
            if maybe:
                o = min(maybe, key=lambda o: o.cost)
                findings.append(Finding(status="uncertain", text=f"{kind}: {label(o)} would save {data.calls[kind] * (pick['cost_per_call'] - o.cost):,.2f} and averages {o.quality:.3g}, but {len(o.scores)} items are too few to be sure. About {self._needed(data, kind, o):,} would settle it if the average holds."))
            if len({frozenset(items) for items in data.results[kind].values()}) > 1:
                findings.append(Finding(status="uncertain", text=f"{kind}: the models were not measured on the same items, so one may have had easier ones."))
        if left := [k for k in data.results if k not in data.calls]:
            findings.append(Finding(status="uncertain", text=f"Left out, because tasks has no calls for them: {', '.join(left[:5])}."))
        if not any(o.then for options in data.options.values() for o in options):
            findings.append(Finding(status="assumption", text="No pair of models was tried, because `accepted` is not filled in for a cheaper model."))
        findings.append(Finding(status="assumption", text=f"The items are typical of the real calls. For each kind, the chance of a choice that is under its floor is then at most {1 - sure:.0%}, with the number of options compared counted in."))
        return f"The cheapest choice costs {m['cost']:,.2f} for {best.solution['totals']['calls']:,.0f} calls, and every kind of task is shown to stay above its floor.", findings


def label(o: Option) -> str:
    return f"{o.first} with {o.then} behind it" if o.then else o.first
