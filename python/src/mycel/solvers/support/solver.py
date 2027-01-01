from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MOST = 400  # pairs of a programme and a place
GRID = 2000  # the same with the pairs that cannot be, which take memory too
WORLDS, SEARCHED = 2000, 40  # draws of the effects, and how many of them get a best plan of their own


class Params(Strict):
    poverty_weight: float = Field(1.5, ge=0, le=4, description="How much more a gain counts for poorer people. Its value falls with income to this power. 0 counts everybody the same. Groom and Maddison (2018) estimate 1.5 for the UK")
    place_variation: float = Field(0.3, ge=0, le=2, description="How much an effect differs from place to place, as a share of the effect. One standard deviation, on top of the interval in the evidence")


def _share(raw: str) -> float:
    value = float(raw.rstrip("% ")) / (100 if raw.strip().endswith("%") else 1) if raw.strip() else 1.0
    if not 0 <= value <= 1:
        raise ValueError("a share from 0% to 100%")
    return value


def _names(raw: str) -> list[str]:
    return [w.strip() for w in raw.split(";") if w.strip()]


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.work = tables.read(problem.datasets["programmes"], {"programme": tables.text, "effect": tables.number, "low": tables.number, "high": tables.number, "cost": tables.positive}, {"setup": tables.positive, "eligible": _share})
        self.places = tables.read(problem.datasets["places"], {"place": tables.text, "people": tables.positive, "income": tables.positive}, {"without": _names})
        ask = []
        for rows, key in ((self.work, "programme"), (self.places, "place")):
            seen: set[str] = set()
            for r in rows:
                if r[key] in seen:
                    ask.append(f"{key}s line {r.line}: {r[key]} is there twice.")
                seen.add(r[key])
        for r in self.work:
            if not r["low"] <= r["effect"] <= r["high"]:
                ask.append(f"programmes line {r.line}: the effect of {r['programme']} has to lie between low and high, the ends of its 95% interval.")
            if r["cost"] == 0:
                ask.append(f"programmes line {r.line}: give the cost per person of {r['programme']}.")
        names = {r["programme"] for r in self.work}
        for r in self.places:
            if r["income"] == 0:
                ask.append(f"places line {r.line}: give the yearly income per person in {r['place']}. It cannot be 0.")
            if lost := [w for w in r["without"] or [] if w not in names]:
                ask.append(f"places line {r.line}: {lost[0]} is not a programme in the file.")
        self.limits = {c.name: c for c in problem.limits()}
        if "budget" not in self.limits:
            ask.append("Say how much money there is, as `budget <= 500000`.")
        if any(c.op != (">=" if c.name == "people_reached" else "<=") or c.value <= 0 for c in self.limits.values()):
            ask.append("Give limits as `budget <= number`, `programme_share <= 60%`, `place_share <= 50%` and `people_reached >= number`.")
        if ask:
            raise NeedsInput(ask[:6])
        self.pairs = [(w, p) for w, r in enumerate(self.work) for p, q in enumerate(self.places) if r["programme"] not in (q["without"] or [])]
        if len(self.work) * len(self.places) > GRID:
            raise TooLarge(f"{len(self.work)} programmes in {len(self.places)} places are too many for one plan. Split them, for example by region.")
        if len(self.pairs) > MOST:
            raise TooLarge(f"There are {len(self.pairs)} pairs of a programme and a place, and this solver takes {MOST}. Leave out programmes that others beat in every way.")
        self.params, self.seed = params, problem.seed
        self.budget = self.limits["budget"].value
        self.of, self.at = (np.array(x, dtype=int) for x in zip(*self.pairs)) if self.pairs else (np.zeros(0, int), np.zeros(0, int))
        people = np.array([q["people"] for q in self.places])
        income = np.array([q["income"] for q in self.places])
        if not people.sum():
            raise NeedsInput(["Nobody lives in the places given. Fill in `people`."])
        self.people = np.floor(people)
        self.mean_income = float((people * income).sum() / people.sum())
        self.weight = (self.mean_income / income) ** params.poverty_weight
        self.cost = np.array([r["cost"] for r in self.work])[self.of]
        self.setup = np.array([r["setup"] or 0.0 for r in self.work])[self.of]
        eligible = np.array([1.0 if r["eligible"] is None else r["eligible"] for r in self.work])[self.of]
        self.most = np.floor(people[self.at] * eligible + 1e-9)
        effect = np.array([r["effect"] for r in self.work])
        spread = np.array([r["high"] - r["low"] for r in self.work]) / 3.92
        luck = np.random.default_rng(problem.seed)
        shared = luck.standard_normal((WORLDS, len(self.work)))
        local = luck.standard_normal((WORLDS, len(self.work), len(self.places)))
        worlds = effect[:, None] + (spread * shared)[:, :, None] + np.abs(effect)[:, None] * params.place_variation * local
        self.gain = effect[self.of]
        self.worlds = worlds[:, self.of, self.at] * self.weight[self.at]  # what a person reached is worth in each draw
        self.worth = self.gain * self.weight[self.at]


def spent(data: Data, n: np.ndarray) -> np.ndarray:
    return n * data.cost + (n > 0) * data.setup


def best(data: Data, worth: np.ndarray, seconds: float, goal: str = "worth", whole: bool = False) -> tuple[np.ndarray | None, float, str]:
    """The people to reach with each pair for the most benefit. `goal` may also be the smallest budget.
    Parts of people are rounded down, which is much faster than whole numbers and hardly costs anything."""
    m = compute.LinearModel()
    k = range(len(data.pairs))
    if goal == "worth":
        pay = {i: float(worth[i]) for i in k}
    else:
        pay = dict.fromkeys(k, 0.0)
    scale = max(1.0, max(map(abs, pay.values()), default=1.0))
    n = [m.var(cost=-pay[i] / scale, high=float(data.most[i]), integer=whole) for i in k]
    on = [m.var() for _ in k]
    for i in k:
        m.add({n[i]: 1.0, on[i]: -float(data.most[i])}, high=0)
    for p in range(len(data.places)):
        if here := [i for i in k if data.at[i] == p]:
            m.add({n[i]: 1.0 for i in here}, high=float(data.people[p]))
    limit = {name: c.value for name, c in data.limits.items()}
    money = lambda ks: {**{n[i]: float(data.cost[i]) for i in ks}, **{on[i]: float(data.setup[i]) for i in ks if data.setup[i]}}  # noqa: E731
    if goal == "worth":
        m.add(money(k), high=data.budget)
        for name, side, count in (("programme_share", data.of, len(data.work)), ("place_share", data.at, len(data.places))):
            for j in range(count) if name in limit else []:
                if any(side == j):
                    m.add(money([i for i in k if side[i] == j]), high=limit[name] * data.budget)
    else:
        for v, c in money(k).items():
            m.cost[v] = c
    if "people_reached" in limit:
        m.add({v: 1.0 for v in n}, low=limit["people_reached"])
    found = m.solve(seconds=seconds, gap=1e-6)
    bound = found.bound if found.bound is not None else -math.inf
    plan = np.floor(np.array(found.values[: len(n)]) + 1e-6) if found.values else None
    if plan is not None and not whole and goal == "worth" and plan.sum() < limit.get("people_reached", 0):
        return best(data, worth, seconds, goal, True)
    return plan, (-bound * scale if goal == "worth" else bound), found.status


class PovertyIntervention(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        data = Data(problem, params)
        able = data.most > 0
        why = ""
        if not able.any():
            why = "No programme can run in any place. Check `eligible` and `without`."
        elif (least := float((data.cost + data.setup)[able].min())) > data.budget:
            why = f"The cheapest programme takes {least:,.0f} for its first person. Raise the budget to at least that."
        if why:
            raise Infeasible([why], [Check(name="infeasible", kind="constraint", passed=True, detail="read from the costs in the file")])
        return data

    def _candidate(self, data: Data, name: str, plan: np.ndarray, others: list[np.ndarray]) -> Candidate:
        """`others` are plans that would be best if the effects were different. The chances are counted against them."""
        plans = np.array([plan, *others])
        value = data.worlds @ plans.T  # draws by plans
        top = value.max(axis=1)
        close = value[:, 0] >= top - 0.1 * np.abs(top)
        winner = np.argmax(value >= top[:, None] - 1e-9, axis=1)
        money = np.array([spent(data, p) for p in plans])
        rows = []
        for i in np.flatnonzero(plan > 0):
            w, p = data.pairs[i]
            rows.append(
                {
                    "programme": data.work[w]["programme"],
                    "place": data.places[p]["place"],
                    "people": int(plan[i]),
                    "money": round(float(money[0][i]), 2),
                    "gain_per_person": float(data.gain[i]),
                    "weight": round(float(data.weight[p]), 4),
                    "benefit": round(float(plan[i] * data.worth[i]), 2),
                    "chance_it_works": round(float((data.worlds[:, i] > 0).mean()), 4),
                }
            )
        works = []
        for w, r in enumerate(data.work):
            mine = data.of == w
            share = money[:, mine].sum(axis=1) > 0
            works.append({"programme": r["programme"], "money": round(float(money[0][mine].sum()), 2), "people": int(plan[mine].sum()), "chance_in_best_plan": round(float(share[winner].mean()), 4)})
        low, high = np.quantile(value[:, 0], [0.05, 0.95])
        gain = float((plan * data.worth).sum())
        totals = {
            "benefit": round(gain, 2),
            "benefit_low": round(float(low), 2),
            "benefit_high": round(float(high), 2),
            "income_gain": round(float((plan * data.gain).sum()), 2),
            "people": int(plan.sum()),
            "money": round(float(money[0].sum()), 2),
            "benefit_per_money": round(gain / float(money[0].sum()), 4) if plan.sum() else 0.0,
            "chance_nearly_best": round(float(close.mean()), 4),
            "expected_loss": round(float((top - value[:, 0]).mean()), 2),
        }
        alternatives = [{"plan": k, "people": [{"programme": data.work[data.pairs[i][0]]["programme"], "place": data.places[data.pairs[i][1]]["place"], "people": int(o[i])} for i in np.flatnonzero(o > 0)]} for k, o in enumerate(others, 1)]
        # Without other plans to compare with, a chance of being best says nothing.
        metrics = {k: v for k, v in totals.items() if others or k not in ("chance_nearly_best", "expected_loss")}
        return Candidate(name=name, solution={"choices": rows, "programmes": works, "alternatives": alternatives, "totals": totals}, metrics=metrics, score=round(-gain, 4))

    def baseline(self, data: Data) -> Candidate:
        """Down the list by benefit for the money when a place is served in full."""
        limit = {name: c.value for name, c in data.limits.items()}
        plan, left = np.zeros(len(data.pairs)), data.people.copy()
        most = np.maximum(data.most, 1)
        for i in np.argsort(-data.worth * most / (data.cost * most + data.setup), kind="stable"):
            money = spent(data, plan)
            room = [data.budget - money.sum()]
            for name, side in (("programme_share", data.of), ("place_share", data.at)):
                if name in limit:
                    room.append(limit[name] * data.budget - money[side == side[i]].sum())
            n = min(data.most[i], left[data.at[i]], math.floor((min(room) - data.setup[i]) / data.cost[i] + 1e-9))
            if n > 0 and data.worth[i] * n > 0:
                plan[i], left[data.at[i]] = n, left[data.at[i]] - n
        return self._candidate(data, "down the list by benefit for the money", plan, [])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        began = time.monotonic()
        plan, top, state = best(data, data.worth, max(1.0, seconds * 0.4))
        if state == "infeasible":
            _, least, how = best(data, data.worth, 5.0, "budget")
            enough = f"It takes a budget of at least {math.ceil(least):,} to reach that many." if how == "optimal" else "There are not that many people whom the programmes can reach."
            if how == "optimal" and least <= data.budget:
                enough = "The budget would do without the limits on shares, so loosen those."
            raise Infeasible([f"No plan within these limits reaches {data.limits['people_reached'].value:,.0f} people." if "people_reached" in data.limits else "No plan holds these limits.", enough], [Check(name="infeasible", kind="constraint", passed=True, detail="an integer program over every programme and place has no answer")])
        if plan is None:
            return []
        others, seen, late = [], {plan.tobytes()}, state != "optimal"
        for world in data.worlds[:SEARCHED]:
            if time.monotonic() > began + seconds * 0.85:
                late = True
                break
            other, _, _ = best(data, world, 2.0)
            if other is not None and other.tobytes() not in seen:
                seen.add(other.tobytes())
                others.append(other)
        c = self._candidate(data, "most benefit on average", plan, others)
        gain = float((plan * data.worth).sum())
        c.metrics |= {"gap": round(max(0.0, top - gain) / max(1e-9, abs(top)), 6)}
        c.time_limited = late
        return [c]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best_: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, b = best_.solution, best_.metrics, baseline.metrics
        findings = [
            Finding(status="verified", text=f"Going down the list by benefit for the money gives a benefit of {b['benefit']:,.0f}, against {m['benefit']:,.0f} here."),
            Finding(status="estimate", text="No draw of the effects made another plan best." if not s["alternatives"] else f"The chance is {m['chance_nearly_best']:.0%} that this plan is the best one or within 10% of it, among {len(s['alternatives']) + 1} plans that could be best. On average it gives {m['expected_loss']:,.0f} less than somebody would get who knew the effects."),
            Finding(status="estimate", text=f"The benefit is between {m['benefit_low']:,.0f} and {m['benefit_high']:,.0f} with a chance of 90%."),
        ]
        inside = {r["programme"] for r in s["choices"]}
        shaky = [w for w in s["programmes"] if w["programme"] in inside and w["chance_in_best_plan"] < 0.6]
        if shaky:
            findings.append(Finding(status="uncertain", text="Chosen, but often not in the plan that turns out best: " + ", ".join(f"{w['programme']} ({w['chance_in_best_plan']:.0%})" for w in shaky[:4]) + ". Better evidence on these is worth most."))
        near = [w for w in s["programmes"] if w["programme"] not in inside and w["chance_in_best_plan"] >= 0.3]
        if near:
            findings.append(Finding(status="uncertain", text="Left out, but often in the plan that turns out best: " + ", ".join(f"{w['programme']} ({w['chance_in_best_plan']:.0%})" for w in near[:4]) + "."))
        harm = [r for r in s["choices"] if r["chance_it_works"] < 0.9]
        if harm:
            r = min(harm, key=lambda r: r["chance_it_works"])
            findings.append(Finding(status="uncertain", text=f"{r['programme']} in {r['place']} has a chance of {1 - r['chance_it_works']:.0%} to do nothing or harm."))
        empty = [q["place"] for q in data.places if q["place"] not in {r["place"] for r in s["choices"]}]
        if empty:
            findings.append(Finding(status="verified", text=f"Nothing goes to {', '.join(empty[:6])}."))
        if data.params.poverty_weight:
            plain, _, _ = best(data, data.gain, 3.0)
            if plain is not None:
                names = sorted({data.work[data.pairs[i][0]]["programme"] for i in np.flatnonzero(plain > 0)})
                findings.append(Finding(status="estimate", text=f"If a gain counted the same for rich and poor, the money would go to {', '.join(names)}."))
        findings.append(Finding(status="assumption", text=f"A gain counts more the poorer somebody is, by income to the power {data.params.poverty_weight:g}. Benefit is in money as it is worth to somebody with the mean income of {data.mean_income:,.0f}."))
        findings.append(Finding(status="assumption", text=f"Effects differ by {data.params.place_variation:.0%} from place to place, on top of the interval in the evidence, and nobody gets two programmes."))
        places = {r["place"] for r in s["choices"]}
        return f"Reaches {m['people']:,} people with {len(inside)} programmes in {len(places)} places for {m['money']:,.0f}, with a benefit worth {m['benefit']:,.0f}.", findings
