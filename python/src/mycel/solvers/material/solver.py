from __future__ import annotations

import re
from typing import Any

import numpy as np

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MATERIALS, GOALS, DRAWS = 3000, 12, 20_000
POWER = re.compile(r"\^\s*\(\s*(-?[\d.]+)\s*(?:/\s*([\d.]+)\s*)?\)")
TERM = re.compile(r"([a-z_][\w ]*?|[\d.]+)\s*(?:\^\s*(-?[\d.]+))?")
TAKEN = ("material", "score", "front", "wins", "beaten_by")


class Params(Strict):
    pass


def index(text: str) -> dict[str, float]:
    """The powers of a product of properties, such as `modulus^(1/2) / density`."""
    plain = POWER.sub(lambda m: f"^{float(m[1]) / float(m[2] or 1)!r}", text.strip().lower().replace("**", "^"))
    parts, powers = re.split(r"([*/])", plain), {}
    for sign, part in zip(["*", *parts[1::2]], parts[::2]):
        found = TERM.fullmatch(part.strip())
        if not found:
            raise ValueError(f"{text!r} is not a product of properties. Write it like modulus^(1/2) / density")
        name, power = found[1].strip(), float(found[2] or 1) * (1 if sign == "*" else -1)
        if name[0].isalpha() or name[0] == "_":
            powers[name] = powers.get(name, 0.0) + power
        elif float(name) != 1:
            raise ValueError(f"{text!r} has the number {name} in it. A constant changes nothing here, so leave it out")
    if not powers:
        raise ValueError(f"{text!r} names no property")
    return powers


def aim(raw: str) -> bool:
    if raw.lower() not in ("high", "low"):
        raise ValueError(f"{raw!r} is not high or low")
    return raw.lower() == "high"


class Data:
    def __init__(self, problem: Problem):
        files = problem.datasets
        goals = tables.read(files["goals"], {"goal": tables.text, "index": index, "weight": tables.positive}, {"aim": aim})
        limits = tables.read(files["limits"], {"index": index}, {"least": tables.number, "most": tables.number}) if "limits" in files else []
        used = {name for r in [*goals, *limits] for name in r["index"]}
        rows = tables.read(files["materials"], {"material": tables.text}, dict.fromkeys(sorted(used), tables.number))
        ask = [f"There is no column called {n} in materials. The columns are {', '.join(c for c in rows[0].raw if c != 'material')}." for n in sorted(used - rows[0].raw.keys())]
        names = [r["goal"] for r in goals]
        ask += [f"Line {r.line} of goals: give {r['goal']} another name. This one is there twice or is used by the solver." for r in goals if names.count(r["goal"]) > 1 or r["goal"].lower() in TAKEN]
        ask += [f"Line {r.line} of goals: {r['goal']} needs a weight above 0." for r in goals if r["weight"] == 0]
        ask += [f"Line {r.line} of limits: give the least, the most, or both, with the least first." for r in limits if (r["least"] is None and r["most"] is None) or None not in (r["least"], r["most"]) and r["least"] > r["most"]]
        seen: dict[str, int] = {}
        ask += [f"Line {r.line} of materials: {r['material']} is on line {seen[r['material']]} already." for r in rows if seen.setdefault(r["material"], r.line) != r.line]
        powered = {n for r in [*goals, *limits] if len(r["index"]) > 1 or [*r["index"].values()] != [1.0] for n in r["index"]} | {n for r in goals for n in r["index"]}
        ask += [f"Line {r.line} of materials: {n} is {r[n]:g}, and only amounts above 0 can be multiplied, divided or compared in proportion." for r in rows for n in sorted(powered & r.values.keys()) if r[n] is not None and r[n] <= 0]
        if ask:
            raise NeedsInput(ask[:6])
        if len(rows) > MATERIALS or len(goals) > GOALS:
            raise TooLarge(f"There are {len(rows)} materials and {len(goals)} goals, and this solver takes {MATERIALS} and {GOALS}.")
        self.goals, self.high, self.seed = names, np.array([r["aim"] is not False for r in goals]), problem.seed
        self.weights = np.array([r["weight"] for r in goals]) / sum(r["weight"] for r in goals)

        def value(row: tables.Row, powers: dict[str, float]) -> float | None:
            if any(row[n] is None for n in powers):
                return None
            return row[next(iter(powers))] if [*powers.values()] == [1.0] else float(np.prod([row[n] ** p for n, p in powers.items()]))

        self.tests = [(r.raw["index"], op, r[side], r["index"]) for r in limits for op, side in ((">=", "least"), ("<=", "most")) if r[side] is not None]
        self.fit, self.out, self.unknown = [], [], []
        for r in rows:
            broken = [{"material": r["material"], "limit": f"{text} {op} {edge:g}", "value": v} for text, op, edge, powers in self.tests if (v := value(r, powers)) is not None and (v < edge if op == ">=" else v > edge)]
            missing = sorted(n for n in used if r[n] is None)
            if broken:
                self.out += broken
            elif missing:
                self.unknown.append({"material": r["material"], "missing": ", ".join(missing)})
            else:
                self.fit.append((r["material"], [value(r, g["index"]) for g in goals]))
        if not self.fit:
            raise Infeasible(self._reasons(rows, value))
        self.names = [n for n, _ in self.fit]
        self.values = np.array([v for _, v in self.fit])
        self.share = np.where(self.high, self.values / self.values.max(axis=0), self.values.min(axis=0) / self.values)

    def _reasons(self, rows: list[tables.Row], value: Any) -> list[str]:
        """Which single limit keeps everything out, and how far it would have to move."""
        broken: dict[str, list[dict[str, Any]]] = {}
        for b in self.out:
            broken.setdefault(b["material"], []).append(b)
        if not broken:
            return ["Every material lacks a property that the goals or limits need. Fill in the empty cells."]
        lacking = {r["material"] for r in rows if any(v is None for v in r.values.values())}
        reasons, near = ["No material keeps every limit."], [b[0] for m, b in broken.items() if len(b) == 1 and m not in lacking]
        for limit in dict.fromkeys(b["limit"] for b in near):
            best = (max if ">=" in limit else min)((b for b in near if b["limit"] == limit), key=lambda b: b["value"])
            reasons.append(f"{best['material']} breaks only {limit}, with {best['value']:.6g}.")
        if not near:
            name, least = min(((m, b) for m, b in broken.items()), key=lambda p: len(p[1]))
            reasons.append(f"The nearest is {name}, which breaks {', '.join(b['limit'] for b in least)}.")
        return reasons


class MaterialSelector(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem)

    def _candidate(self, data: Data, name: str, first: int | None = None) -> Candidate:
        scores, share, names = data.share @ data.weights, data.share, data.names
        order = sorted(range(len(names)), key=lambda i: (i != first, -scores[i], names[i]))
        best, front = order[0], []
        for s in share:
            above = (share >= s - 1e-12).all(axis=1) & (share > s + 1e-12).any(axis=1)
            front.append(int(np.where(above, scores, -1).argmax()) if above.any() else None)
        draws = np.random.default_rng(data.seed).dirichlet(np.ones(len(data.goals)), DRAWS)
        kept = [i for i in range(len(names)) if front[i] is None]
        won = np.bincount((draws @ share[kept].T).argmax(axis=1), minlength=len(kept)) / DRAWS
        wins = dict(zip(kept, won))
        ranked = [{"material": names[i], "score": float(scores[i]), "front": front[i] is None, "wins": float(wins.get(i, 0.0)), "beaten_by": "" if front[i] is None else names[front[i]], **{g: float(v) for g, v in zip(data.goals, data.values[i])}} for i in order]
        weights, nearest = self._room(data, best) if len(names) > 1 and len(data.goals) > 1 else ([], None)
        ratio = data.weights @ np.log(share).T
        solution = {"ranked": ranked, "weights": weights, "nearest": nearest, "out": data.out, "unknown": data.unknown, "by_ratio": names[int(ratio.argmax())]}
        lead = float(scores[best] - max((scores[i] for i in order[1:]), default=0.0))
        metrics = {"material": names[best], "passed": len(names), "on_front": len(kept), "lead": round(lead, 4), "smallest_change": round(nearest["change"], 4) if nearest else None}
        return Candidate(name=name, solution=solution, metrics=metrics, score=1 - float(scores[best]))

    def _room(self, data: Data, best: int) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        w, ahead = data.weights, data.share[best] - data.share  # by goal, for each rival
        rows = []
        for j, goal in enumerate(data.goals):
            rest = (ahead @ w - w[j] * ahead[:, j]) / (1 - w[j])
            low, high, below, above = 0.0, 1.0, "", ""
            for i in range(len(ahead)):
                slope = ahead[i, j] - rest[i]  # the lead over i is rest + t * slope at weight t
                t = -rest[i] / slope if abs(slope) > 1e-12 else None
                if i != best and t is not None:
                    if slope > 0 and t > low:
                        low, below = min(t, float(w[j])), data.names[i]
                    elif slope < 0 and t < high:
                        high, above = max(t, float(w[j])), data.names[i]
            rows.append({"goal": goal, "weight": float(w[j]), "from": float(low), "to": float(high), "below": below, "above": above})
        nearest = None
        for i in range(len(ahead)):
            # Weight goes from the goals where the choice leads most to the one where it leads least.
            to, gap, moved = int(ahead[i].argmin()), float(ahead[i] @ w), 0.0
            if i == best or ahead[i, to] > 0:
                continue
            for k in np.argsort(-ahead[i], kind="stable"):
                gain = float(ahead[i, k] - ahead[i, to])
                if gap <= 1e-15 or gain <= 0:
                    break
                step = min(float(w[k]), gap / gain)
                moved, gap = moved + step, gap - step * gain
            if gap <= 1e-9 and (nearest is None or moved < nearest["change"] - 1e-12):
                nearest = {"material": data.names[i], "change": moved}
        return rows, nearest

    def baseline(self, data: Data) -> Candidate:
        main = int(data.weights.argmax())
        return self._candidate(data, "best at the main goal", int(np.lexsort((-(data.share @ data.weights), -data.share[:, main]))[0]))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "weighted goals")]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, findings = best.solution, best.metrics, []
        first, rest = s["ranked"][0], s["ranked"][1:]
        if rest:
            tie = " That is less than the usual spread of property values, so treat them as equal." if m["lead"] < 0.03 else ""
            findings.append(Finding(status="uncertain" if tie else "verified", text=f"{rest[0]['material']} comes second, with a score of {rest[0]['score']:.3f} against {first['score']:.3f}.{tie}"))
        if baseline.metrics["material"] != first["material"]:
            findings.append(Finding(status="verified", text=f"{baseline.metrics['material']} is the best at {data.goals[int(data.weights.argmax())]} alone, and scores {1 - baseline.score:.3f} on all goals together."))
        for r in s["weights"]:
            ends = [f"below {r['from']:.0%} {r['below']} wins"] * bool(r["below"]) + [f"above {r['to']:.0%} {r['above']} wins"] * bool(r["above"])
            if ends:
                findings.append(Finding(status="verified", text=f"{r['goal']} counts {r['weight']:.0%}. With the others in proportion, {' and '.join(ends)}."))
        if near := s["nearest"]:
            findings.append(Finding(status="verified", text=f"The smallest change that makes another win moves {near['change']:.1%} of the weight between goals, and then it is {near['material']}."))
        elif rest and len(data.goals) > 1:
            findings.append(Finding(status="verified", text="No other material wins under any weights."))
        front = [r["material"] for r in s["ranked"] if r["front"]]
        if len(data.goals) > 1 and len(front) > 1:
            findings.append(Finding(status="estimate", text=f"{len(front)} of {len(s['ranked'])} materials are worth a look, since none beats them at every goal: {', '.join(front[:6])}{' and others' if len(front) > 6 else ''}. {first['material']} comes first under {first['wins']:.0%} of all possible weights."))
        if s["by_ratio"] != first["material"]:
            findings.append(Finding(status="uncertain", text=f"The way of adding up matters here. Multiplying the goals instead of adding them puts {s['by_ratio']} first."))
        if s["unknown"]:
            findings.append(Finding(status="uncertain", text=f"{len(s['unknown'])} materials could not be judged, because values are missing: {', '.join(u['material'] for u in s['unknown'][:5])}."))
        findings.append(Finding(status="assumption", text="The indices fit the way the part is loaded, and the property values hold for the form and treatment that you can buy."))
        gone = len({o["material"] for o in s["out"]})
        return f"Choose {first['material']}. It scores best of the {len(s['ranked'])} materials that keep the limits." + (f" {gone} others do not." if gone else ""), findings
