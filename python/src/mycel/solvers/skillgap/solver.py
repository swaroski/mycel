from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MAX_ROWS = 100_000
MAX_WISHES = 5_000


class Params(Strict):
    today: dt.date | None = Field(None, description="The day to look from. The real one when it is not given")
    soon_days: int = Field(60, ge=1, le=730, description="How many days ahead to look for certificates that run out")
    each: int = Field(1, ge=1, le=20, description="The most one person learns in this plan")


def count(raw: str) -> int:
    if (value := tables.whole(raw)) < 0:
        raise ValueError(f"{raw!r} is negative")
    return value


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, self.on, files, text = params, params.today or dt.date.today(), problem.datasets, tables.text
        limits = {c.name: c for c in problem.limits()}
        ask = ["training_cost takes <=."] if "training_cost" in limits and limits["training_cost"].op != "<=" else []
        self.budget = limits["training_cost"].value if "training_cost" in limits else math.inf
        needed = tables.read(files["needed"], {"skill": text, "people": count}, {"cost": tables.positive})
        held = tables.read(files["skills"], {"name": text, "skill": text}, {"valid_until": tables.date})
        wishes = tables.read(files["willing"], {"name": text, "skill": text}) if "willing" in files else []
        if len(held) > MAX_ROWS or len(wishes) > MAX_WISHES:
            raise TooLarge(f"There are {len(held):,} skills and {len(wishes):,} wishes, and this solver takes {MAX_ROWS:,} and {MAX_WISHES:,}.")
        names = [r["skill"] for r in needed]
        ask += [f"{n} is twice in needed." for n in dict.fromkeys(names) if names.count(n) > 1]
        ask += [f"willing line {r.line}: {r['skill']} is not in needed. Is it written the same way?" for r in wishes if r["skill"] not in set(names)]
        if "training_cost" in limits:
            ask += [f"needed line {r.line}: what does training somebody in {r['skill']} cost? The budget needs it." for r in needed if r["cost"] is None and any(w["skill"] == r["skill"] for w in wishes)]
        if ask:
            raise NeedsInput(ask[:5])
        self.needed = {r["skill"]: r["people"] for r in needed}
        self.cost = {r["skill"]: r["cost"] for r in needed}
        # The same skill twice for one person is a renewal, and the later date counts.
        until: dict[tuple[str, str], dt.date] = {}
        for r in held:
            key = (r["name"], r["skill"])
            until[key] = max(until.get(key, dt.date.min), r["valid_until"] or dt.date.max)
        self.holders: dict[str, list[str]] = defaultdict(list)
        self.expiring = []
        for (name, skill), day in sorted(until.items()):
            if day >= self.on:
                self.holders[skill].append(name)
                if skill in self.needed and (day - self.on).days <= params.soon_days:
                    self.expiring.append({"name": name, "skill": skill, "valid_until": str(day), "days_left": (day - self.on).days})
        self.expiring.sort(key=lambda r: (r["days_left"], r["name"], r["skill"]))
        self.gap = {s: max(0, n - len(self.holders[s])) for s, n in self.needed.items()}
        self.wishes = [w for w in dict.fromkeys((r["name"], r["skill"]) for r in wishes) if w[0] not in self.holders[w[1]] and self.gap[w[1]]]


class SkillsPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, chosen: list[tuple[str, str]]) -> Candidate:
        trained = defaultdict(int)
        for _, skill in chosen:
            trained[skill] += 1
        rows = [{
            "skill": s, "needed": n, "have": len(data.holders[s]), "gap": data.gap[s], "trained": trained[s], "left": data.gap[s] - trained[s],
            "cost": round(trained[s] * data.cost[s], 2) if data.cost[s] is not None else None,
        } for s, n in data.needed.items()]
        alone = [{"skill": s, "name": data.holders[s][0]} for s in data.needed if len(data.holders[s]) == 1 and not data.gap[s]]
        training = [{"name": p, "skill": s, "cost": data.cost[s]} for p, s in sorted(chosen, key=lambda c: (c[1], c[0]))]
        metrics = {
            "skills": len(rows), "gap": sum(data.gap.values()), "closed": len(chosen), "left": sum(r["left"] for r in rows), "training_cost": round(sum(r["cost"] or 0.0 for r in training), 2),
            "on_one_person": len(alone), "expiring": len(data.expiring),
        }
        # One more gap closed counts for more than any sum of money.
        worth = 1 + sum((c or 0.0) * data.gap[s] for s, c in data.cost.items())
        return Candidate(name=name, solution={"today": str(data.on), "skills": rows, "alone": alone, "training": training, "expiring": data.expiring}, metrics=metrics, score=metrics["training_cost"] - worth * len(chosen))

    def baseline(self, data: Data) -> Candidate:
        chosen, busy, spent = [], defaultdict(int), 0.0
        left = dict(data.gap)
        for person, skill in data.wishes:
            cost = data.cost[skill] or 0.0
            if left[skill] and busy[person] < data.params.each and spent + cost <= data.budget + 1e-9:
                chosen.append((person, skill))
                left[skill], busy[person], spent = left[skill] - 1, busy[person] + 1, spent + cost
        return self._candidate(data, "first come, first served", chosen)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        wanted: dict[str, list[str]] = defaultdict(list)
        for person, skill in data.wishes:
            wanted[skill].append(person)
        learns: dict[str, set[str]] = defaultdict(set)

        def place(skill: str) -> bool:
            """Finds somebody for one more place, moving others along a chain if it takes that."""
            came: dict[str, tuple[str, str | None]] = {}
            seen, line = {skill}, [(skill, None)]
            while line:
                at, via = line.pop(0)
                for person in wanted[at]:
                    if person in came or at in learns[person]:
                        continue
                    came[person] = (at, via)
                    if len(learns[person]) < data.params.each:
                        while True:
                            at, via = came[person]
                            learns[person].add(at)
                            if via is None:
                                return True
                            learns[via].remove(at)
                            person = via
                    for other in sorted(learns[person] - seen):
                        seen.add(other)
                        line.append((other, person))
            return False

        # The places that can be filled together form a matroid, so taking the cheapest first is best for any budget.
        spent = 0.0
        for skill in sorted(data.gap, key=lambda s: (data.cost[s] or 0.0, s)):
            cost = data.cost[skill] or 0.0
            for _ in range(data.gap[skill]):
                if spent + cost > data.budget + 1e-9 or not place(skill):
                    break
                spent += cost
        best = self._candidate(data, "the most gaps for the least money", [(p, s) for p, all_ in learns.items() for s in all_])
        best.solution["best"] = {"closed": best.metrics["closed"], "training_cost": best.metrics["training_cost"]}
        return [best]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        limits = {c.name: c.value for c in problem.limits()}
        return check(problem, {**params.model_dump(), "budget": limits.get("training_cost")}, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, out = best.solution, best.metrics, []
        for r in sorted((r for r in s["skills"] if r["gap"]), key=lambda r: (-r["left"], r["skill"]))[:5]:
            after = "" if not r["trained"] else " The training closes that." if not r["left"] else f" With the training {r['left']} {'is' if r['left'] == 1 else 'are'} still missing."
            out.append(Finding(status="verified", text=f"{r['skill']}: {r['needed']} needed, {r['have']} there.{after}"))
        if one := s["alone"]:
            out.append(Finding(status="verified", text=f"{', '.join(r['skill'] for r in one[:5])}: one person alone can do it."))
        for r in s["expiring"][:3]:
            out.append(Finding(status="verified", text=f"The certificate of {r['name']} for {r['skill']} runs out on {r['valid_until']}."))
        if m["closed"] > baseline.metrics["closed"]:
            out.append(Finding(status="verified", text=f"Granting wishes in the order of the list would close {baseline.metrics['closed']}."))
        if any(r["trained"] and r["cost"] is None for r in s["skills"]):
            out.append(Finding(status="uncertain", text="Some training has no cost in the file, and counts as free."))
        if m["left"]:
            out.append(Finding(status="uncertain", text="Nobody free has asked to learn what is left, or the budget ends before it. Ask the team, or look outside."))
        out.append(Finding(status="assumption", text="Everybody passes. Ask each person before you book anything."))
        if not m["gap"]:
            return f"Every one of the {m['skills']} skills has enough people today." + (f" {m['expiring']} {'certificate runs' if m['expiring'] == 1 else 'certificates run'} out soon." if m["expiring"] else ""), out
        return f"{m['gap']} {'place is' if m['gap'] == 1 else 'places are'} missing in {sum(r['gap'] > 0 for r in s['skills'])} of {m['skills']} skills. Training closes {m['closed']} of them for {m['training_cost']:,.0f}.", out
