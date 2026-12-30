from __future__ import annotations

import itertools
import math
import time
from functools import cached_property
from typing import Any

import numpy as np

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import formulas, tables

from . import model
from .check import check

PARAMETERS, FORMULAS, GOALS, SAMPLES = 30, 100, 4, 2000
FRONT = {2: 9, 3: 5, 4: 4}  # steps between the goals along each edge of the front


class Params(Strict):
    pass


def aim(raw: str) -> bool:
    if raw.lower() not in ("low", "high"):
        raise ValueError(f"{raw!r} is not low or high")
    return raw.lower() == "high"


class Data:
    def __init__(self, problem: Problem):
        self.seed, self.spaces, ask = problem.seed, [], []
        rows = tables.read(problem.datasets["parameters"], {"parameter": tables.text, "low": tables.number, "high": tables.number}, {"step": tables.positive, "unit": tables.text})
        self.lines = tables.read(problem.datasets["formulas"], {"name": tables.text, "formula": tables.text}, {"aim": aim, "least": tables.number, "most": tables.number, "unit": tables.text})
        self.names, known = [r["parameter"] for r in rows], set()
        for file, r, name in [*(("parameters", r, r["parameter"]) for r in rows), *(("formulas", r, r["name"]) for r in self.lines)]:
            if not formulas.allowed(name) or name in known:
                ask.append(f"Line {r.line} of {file}: {name!r} is used already, or is not a name of letters, digits and _ that a formula can hold.")
            known.add(name)
        ask += [f"Line {r.line} of parameters: the low end of {r['parameter']} is above the high end." for r in rows if r["low"] > r["high"]]
        self.runs, known = [], set(self.names)
        for r in self.lines:
            try:
                self.runs.append((r["name"], formulas.read(r["formula"], known)[0]))
            except ValueError as e:
                ask.append(f"Line {r.line} of formulas: the formula for {r['name']} {e}.")
            known.add(r["name"])
            if None not in (r["least"], r["most"]) and r["least"] > r["most"]:
                ask.append(f"Line {r.line} of formulas: the least {r['name']} is above the most.")
        self.goals = [i for i, r in enumerate(self.lines) if r["aim"] is not None]
        if not self.goals:
            ask.append("No formula has an `aim`. Write low or high beside what the design should be good at.")
        if ask:
            raise NeedsInput(ask[:6])
        if len(rows) > PARAMETERS or len(self.lines) > FORMULAS or len(self.goals) > GOALS:
            raise TooLarge(f"There are {len(rows)} parameters, {len(self.lines)} formulas and {len(self.goals)} goals, and this solver takes {PARAMETERS}, {FORMULAS} and {GOALS}.")
        self.low, self.high = (np.array([r[k] for r in rows]) for k in ("low", "high"))
        self.step = np.array([r["step"] or 0.0 for r in rows])
        self.sign = np.array([-1.0 if self.lines[i]["aim"] else 1.0 for i in self.goals])
        self.limits = [(i, side, self.lines[i][side]) for i in range(len(self.lines)) for side in ("least", "most") if self.lines[i][side] is not None]
        # The same least and most is an equation, which holds to a millionth.
        self.band = np.array([1e-6 * (abs(edge) or 1.0) if self.lines[i]["least"] == self.lines[i]["most"] else 0.0 for i, _, edge in self.limits])
        self.at, self.edge = [i for i, _, _ in self.limits], np.array([edge for _, _, edge in self.limits])
        self.side = np.array([-1.0 if side == "least" else 1.0 for _, side, _ in self.limits])
        self.size = np.ones(len(self.limits))
        x = self.low + np.random.default_rng(self.seed).random((SAMPLES, len(rows))) * (self.high - self.low)
        over = np.abs(self.values(x)[1] + self.band)
        # Limits in pascals and in meters weigh the same when each is measured by its usual distance.
        self.size = np.array([max(1e-12, abs(edge) or 0.0, float(np.median(v[np.isfinite(v)])) if np.isfinite(v).any() and not edge else 0.0) for (_, _, edge), v in zip(self.limits, over.T)])
        self.margin = np.where(self.band > 0, self.band / 4, 1e-9 * self.size) / self.size if self.limits else np.zeros(1)

    def work(self, x: np.ndarray) -> np.ndarray:
        """Every formula, in a column each, for designs in rows."""
        at: dict[str, Any] = dict(zip(self.names, x.T))
        out = np.empty((len(x), len(self.runs)))
        with np.errstate(all="ignore"):
            for i, (name, run) in enumerate(self.runs):
                out[:, i] = run(at)
                at[name] = out[:, i]
        return out

    def values(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        out = self.work(x)
        goals = out[:, self.goals] * self.sign
        goals[~np.isfinite(out).all(axis=1)] = np.nan
        return goals, ((out[:, self.at] - self.edge) * self.side - self.band) / self.size if len(self.at) else np.zeros((len(x), 1)) - 1

    def point(self, x: np.ndarray) -> dict[str, float]:
        return dict(zip([*self.names, *(n for n, _ in self.runs)], map(float, [*x, *self.work(x[None])[0]])))

    def space(self, seconds: float) -> model.Space:
        return model.Space(self.low, self.high, self.step, self.values, self.margin, time.monotonic() + seconds)

    @cached_property
    def corners(self) -> tuple[list[np.ndarray], np.ndarray, np.ndarray, float, bool]:
        """The best design for each goal alone, with each goal's best value there and its worst."""
        k, space, best, agree, tried = len(self.goals), self.space(30), [], 1.0, True
        self.spaces.append(space)
        for g in range(k):
            x, same, whole = model.search(space, np.eye(k)[g], np.zeros(k), np.ones(k), [self.seed, g])
            best.append(x)
            agree, tried = min(agree, same), tried and whole
        goals, over = self.values(np.array(best))
        if not (over <= 0).all() or not np.isfinite(goals).all():
            self._explain(space, best[int(over.max(axis=1).argmax())], tried)
        ideal, worst = goals.min(axis=0), goals.max(axis=0)
        return best, ideal, np.maximum(worst - ideal, 1e-12 * np.maximum(1.0, abs(ideal))), agree, tried

    def _explain(self, space: model.Space, x: np.ndarray, tried: bool) -> None:
        """How far each broken limit would have to move, with the others kept."""
        k, over, reasons = len(self.limits), self.values(x[None])[1][0], []
        if not np.isfinite(self.work(x[None])).all():
            raise Infeasible(["Wherever the search looked, a formula had no value, such as a division by 0 or the root of a negative number. Narrow the ranges or correct the formula."])
        for j in sorted(range(k), key=lambda j: over[j] <= 0)[:6]:
            others = [i for i in range(k) if i != j]

            def alone(z: np.ndarray, j: int = j, others: list[int] = others) -> tuple[np.ndarray, np.ndarray]:
                goals, all_over = self.values(z)
                return np.where(np.isfinite(goals).all(axis=1, keepdims=True), all_over[:, [j]], np.nan), all_over[:, others] if others else all_over * 0 - 1

            y, _, _ = model.search(model.Space(self.low, self.high, self.step, alone, self.margin[others] if others else np.zeros(1), time.monotonic() + 8), np.ones(1), np.zeros(1), np.ones(1), [self.seed, 99, j], 4)
            value, rest = alone(y[None])
            i, side, edge = self.limits[j]
            if (rest <= 0).all() and np.isfinite(value).all():
                reach = float(self.work(y[None])[0, i])
                reasons.append(f"With the other limits kept, the {'largest' if side == 'least' else 'smallest'} {self.lines[i]['name']} found is {reach:.6g}, and the limit is {edge:g}.")
        reasons = reasons or ["Several limits clash, and moving one of them is not enough."]
        raise Infeasible([("None of the possible combinations" if tried else "No design that the search found") + " keeps every limit.", *reasons])


class DesignOptimizer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem)

    def _candidate(self, data: Data, name: str, x: np.ndarray, front: list[np.ndarray]) -> Candidate:
        at = data.point(x)
        goals = data.values(x[None])[0][0]
        solution: dict[str, Any] = {
            "design": [{"parameter": n, "value": float(v)} for n, v in zip(data.names, x)],
            "values": [{"name": r["name"], "value": at[r["name"]], "least": r["least"], "most": r["most"]} for r in data.lines],
            "front": [], "ends": [],
        }
        aims = [data.lines[i]["name"] for i in data.goals]
        if len(aims) == 1:
            score = float(goals[0])
        else:
            _, ideal, size, _, _ = data.corners
            score = float(((goals - ideal) / size).max())
            solution["ends"] = [{"goal": n, "best": float(v * s), "worst": float((v + d) * s)} for n, v, d, s in zip(aims, ideal, size, data.sign)]
            solution["front"] = [{k: v for k, v in data.point(y).items() if k in data.names or k in aims} for y in front]
        metrics: dict[str, Any] = {n: float(f"{at[n]:.10g}") for n in aims}
        if len(aims) > 1:
            metrics["on_front"] = len(front)
        return Candidate(name=name, solution=solution, metrics=metrics, score=score if math.isfinite(score) else 1e30)

    def baseline(self, data: Data) -> Candidate:
        """From the middle, one parameter after the other over 21 values, until nothing improves."""
        space, k = data.space(10), len(data.goals)
        _, ideal, size, _, _ = data.corners if k > 1 else (0, np.zeros(1), np.ones(1), 0, 0)
        aim, x = model.scalar(np.ones(k), ideal, size), space.snap((data.low + data.high) / 2)
        for _ in range(20):
            before = x
            for i in range(len(x)):
                tries = np.vstack([x, np.tile(x, (21, 1))])
                tries[1:, i] = np.linspace(data.low[i], data.high[i], 21)
                tries = space.snap(tries)
                x = tries[int(np.lexsort(space.judge(tries, aim))[0])]
            if (x == before).all():
                break
        return self._candidate(data, "one parameter at a time", x, [])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt > 2:
            return []
        k = len(data.goals)
        if attempt:  # the checker found something better, so search on from other starts
            x, agree, tried = model.search(data.space(seconds * 0.6), np.ones(1), np.zeros(1), np.ones(1), [data.seed, 7, attempt], model.STARTS * 2) if k == 1 else (None, 0.0, False)
            if x is None:
                return []
            front = []
        else:
            best, ideal, size, agree, tried = data.corners
            x, front = best[0], []
            if k > 1:
                front = self._front(data, best, ideal, size, seconds * 0.9)
                # The best design for one goal alone may be beaten at the others by one that is as good at it.
                goals = data.values(np.array(front))[0]
                size = np.maximum(goals[goals.argmin(axis=0)].max(axis=0) - ideal, 1e-12 * np.maximum(1.0, abs(ideal)))
                data.corners = best, ideal, size, agree, tried
                aim = model.scalar(np.ones(k), ideal, size)
                x = front[int(aim(data.values(np.array(front))[0]).argmin())]
        c = self._candidate(data, "global search", x, front)
        c.metrics |= {"starts_that_agree": round(agree, 3), "all_tried": tried}
        c.time_limited = any(s.late for s in data.spaces)
        return [c]

    def _front(self, data: Data, best: list[np.ndarray], ideal: np.ndarray, size: np.ndarray, seconds: float) -> list[np.ndarray]:
        """For many mixes of the goals, the design whose largest weighted distance from the best values is least."""
        k, space, found = len(ideal), data.space(seconds), list(best)
        data.spaces.append(space)
        steps = FRONT[k]
        mixes = [np.array(m) for m in itertools.product(range(steps + 1), repeat=k) if sum(m) == steps and min(m) > 0 or m == (1,) * k]
        for n, m in enumerate(mixes):
            weight = 1 / (m / m.sum())
            aim = model.scalar(weight, ideal, size)
            known = sorted(found, key=lambda y: float(aim(data.values(y[None])[0])[0]))[:1]
            found.append(model.search(space, weight, ideal, size, [data.seed, 50, n], 1, known, 80)[0])
        goals, over = data.values(np.array(found))
        near, keep = 1e-6 * size, []
        for i in np.lexsort(goals.T[::-1]):
            if (over[i] <= 0).all() and not any((goals[j] <= goals[i] + near).all() for j in keep) and not ((goals <= goals[i]).all(axis=1) & (goals < goals[i] - near).any(axis=1) & (over <= 0).all(axis=1)).any():
                keep.append(int(i))
        return [found[i] for i in keep]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, findings = best.solution, best.metrics, []
        unit = {r["name"]: f" {r['unit']}" if r["unit"] else "" for r in data.lines}
        goals = [data.lines[i]["name"] for i in data.goals]
        kept = (data.values(np.array([[d["value"] for d in baseline.solution["design"]]]))[1] <= 1e-6).all()
        told = ", ".join(f"{g} {baseline.metrics[g]:.5g}{unit[g]}" for g in goals)
        findings.append(Finding(status="verified", text=f"Moving one parameter at a time from the middle gives {told}." if kept else "Moving one parameter at a time from the middle finds no design that keeps the limits."))
        if m["all_tried"]:
            findings.append(Finding(status="estimate", text="All combinations were tried, so none is better."))
        else:
            findings.append(Finding(status="estimate" if m["starts_that_agree"] >= 0.5 else "uncertain", text=f"{m['starts_that_agree']:.0%} of the starts, from all over the range, ended at the same value. A search cannot prove that nothing is better."))
        touch = [f"{v['name']} at {v['value']:.5g}{unit[v['name']]}" for v in s["values"] for side in ("least", "most") if v[side] is not None and abs(v["value"] - v[side]) <= 1e-5 * max(abs(v[side]), 1e-9)]
        if touch:
            findings.append(Finding(status="verified", text=f"The design sits on these limits: {', '.join(touch)}. Leave a margin there, or it fails with the first deviation."))
        ends = [f"{n} at {v:.5g}" for n, v, lo, hi in zip(data.names, (d["value"] for d in s["design"]), data.low, data.high) if hi > lo and min(v - lo, hi - v) <= 1e-7 * (hi - lo)]
        if ends:
            findings.append(Finding(status="uncertain", text=f"At the end of the range: {', '.join(ends)}. A wider range may give a better design."))
        for e in s["ends"]:
            findings.append(Finding(status="estimate", text=f"{e['goal']} runs from {e['best']:.5g} to {e['worst']:.5g}{unit[e['goal']]} along the front."))
        findings.append(Finding(status="assumption", text="The formulas hold over the whole range of the parameters, and all numbers use one system of units."))
        free = [d for d, lo, hi in zip(s["design"], data.low, data.high) if hi > lo]
        chosen = ", ".join(f"{d['parameter']} {d['value']:.5g}" for d in free[:8]) + (" and more" if len(free) > 8 else "")
        reached = ", ".join(f"{g} {next(v['value'] for v in s['values'] if v['name'] == g):.5g}{unit[g]}" for g in goals)
        return f"Take {chosen}. That gives {reached}." + (f" It is the middle of {len(s['front'])} compromises, none of which beats another at every goal." if len(goals) > 1 else ""), findings
