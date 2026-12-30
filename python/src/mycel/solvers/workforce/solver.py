from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Any, Literal

from pydantic import Field

from mycel import compute
from mycel.answer import ALONE, names, same
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict
from mycel.skills import tables

from . import model
from .check import check_benchmark, check_roster
from .model import RULES, Roster, Weights


class Params(Strict):
    priority: Literal["balanced", "cheapest", "fairest"] = Field("balanced", description="Which of the three options to recommend")
    engine: Literal["highs", "cpsat", "scip"] = Field("highs", description="highs gives the same roster every run; cpsat is often faster on large rosters; scip is a third")
    cross_check_seconds: float = Field(20, ge=0, le=3600, description="How long a second engine may look for a better roster; 0 switches it off")


class Data:
    def __init__(self, roster: Roster, params: Params, seed: int):
        self.roster, self.params, self.seed = roster, params, seed
        shifts = [roster.cents(p, k) for p in roster.people for k in roster.kinds]
        # One broken request or one more unpopular shift is worth a quarter of a
        # shift's pay in the balanced roster.
        unit = max(4, sum(shifts) // max(1, len(shifts))) // 4
        self.weights = {"balanced": Weights(1, unit, unit), "cheapest": Weights(4, 1, 0), "fairest": Weights(0, unit, 4 * unit)}
        if not any(shifts):
            self.weights.pop("cheapest")


def totals(roster: Roster, chosen: dict[tuple[str, int], str]) -> dict[str, Any]:
    placed = Counter((d, k) for (_, d), k in chosen.items())
    people = {p.name: p for p in roster.people}
    broken = 0
    for name, day, shift, wanted, weight in roster.requests:
        kind = chosen.get((name, day))
        matches = kind is not None and shift in ("", roster.kinds[kind].shift)
        broken += weight if matches != wanted else 0
    if roster.benchmark:
        for at, (need, under, over) in roster.cover.items():
            gap = need - placed[at]
            broken += gap * under if gap > 0 else -gap * over
        return {"penalty": broken}
    hard = Counter(n for (n, d), k in chosen.items() if model.unpopular(roster, d, k))
    counts = [hard[p.name] for p in roster.people]
    return {
        "needed": sum(c[0] for c in roster.cover.values()),
        "filled": sum(min(c[0], placed[at]) for at, c in roster.cover.items()),
        "labor_cost": sum(roster.cents(people[n], k) for (n, _), k in chosen.items()) / 100,
        "request_penalty": broken,
        "unpopular_spread": max(counts) - min(counts),
        **({} if roster.current is None else {"changes": roster.changes(chosen)}),
    }


def shares(roster: Roster, chosen: dict[tuple[str, int], str]) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """What everyone works, and how much of the hours they may work that uses."""
    minutes = Counter()
    for (name, _), kind in chosen.items():
        minutes[name] += roster.kinds[kind].minutes
    hard = Counter(n for (n, d), k in chosen.items() if model.unpopular(roster, d, k))
    rows = [{"name": p.name, "hours": round(minutes[p.name] / 60, 2), "share_of_max": round(minutes[p.name] / p.max_minutes, 4) if p.max_minutes else None, "nights_and_weekends": hard[p.name]} for p in roster.people]
    limited = [p for p in roster.people if p.max_minutes]
    if not limited:
        return rows, {}
    used = [r["share_of_max"] for r in rows if r["share_of_max"] is not None]
    return rows, {"utilization": round(sum(minutes[p.name] for p in limited) / sum(p.max_minutes for p in limited), 4), "least_used": min(used), "most_used": max(used)}


class WorkforceScheduler(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require(params.engine)
        return Data(model.read(problem), params, problem.seed)

    def _candidate(self, data: Data, name: str, chosen: dict[tuple[str, int], str], **extra: Any) -> Candidate:
        roster, sums = data.roster, totals(data.roster, chosen)
        rows, solution = [], {}
        for (person, day), key in sorted(chosen.items(), key=lambda c: (c[0][1], c[1], c[0][0])):
            kind = roster.kinds[key]
            when = {"day": day} if roster.start is None else {"date": (roster.start + dt.timedelta(day)).isoformat()}
            rows.append({"name": person, **when, "shift": kind.shift, "skill": kind.skill})
        if roster.benchmark:
            score, metrics = sums["penalty"], dict(sums)
        else:
            w = data.weights.get(data.params.priority) or data.weights["balanced"]
            empty = sums["needed"] - sums["filled"]
            score = w.cost * sums["labor_cost"] * 100 + w.requests * sums["request_penalty"] + w.spread * sums["unpopular_spread"] + 1e9 * empty
            metrics = {"coverage": round(sums["filled"] / max(1, sums["needed"]), 4), **{k: sums[k] for k in ("labor_cost", "request_penalty", "unpopular_spread", "changes") if k in sums}}
            solution["people"], used = shares(roster, chosen)
            metrics |= used
        return Candidate(name=name, solution={"assignments": rows, "totals": sums, **solution}, metrics={**metrics, **extra}, score=score, time_limited=not extra.get("proven_optimal", True))

    answer = ({"name": tables.text, "date": tables.date, "shift": tables.text}, {"skill": tables.text})

    def outside(self, data: Data, rows: list[tables.Row]) -> tuple[Candidate, list[Check]]:
        r = data.roster
        if r.benchmark:
            raise NeedsInput(ALONE)
        people, chosen, kept, strange = {same(p.name): p.name for p in r.people}, {}, [], []
        kinds = {(same(k.shift), k.skill): key for key, k in r.kinds.items()}
        for row in rows:
            name, day, skill = people.get(same(row["name"])), (row["date"] - r.start).days, same(row.values.get("skill"))
            key = kinds.get((same(row["shift"]), skill))
            if name is None:
                strange.append(f"{row['name']} is not in staff")
            elif not 0 <= day < r.days:
                strange.append(f"{row['date']} is outside the period")
            elif key is None:
                asked = sorted({k.skill for k in r.kinds.values() if same(k.shift) == same(row["shift"])})
                strange.append(f"{name} on {row['date']}: " + (f"say which skill the {row['shift']} place is for ({', '.join(s or 'none' for s in asked)})" if asked else f"there is no shift called {row['shift']}"))
            else:
                chosen[name, day] = key
                kept.append({"name": name, "date": row["date"].isoformat(), "shift": r.kinds[key].shift, "skill": r.kinds[key].skill})
        c = self._candidate(data, "the answer", chosen)
        c.solution["assignments"] = kept  # with a second shift on one day, which `chosen` cannot hold
        return c, [names(list(dict.fromkeys(strange)))]

    def baseline(self, data: Data) -> Candidate:
        """Fills places in date order with whoever is free and has worked least."""
        r, chosen, load = data.roster, {}, Counter()
        for (day, key), (need, _, _) in sorted(r.cover.items()):
            kind = r.kinds[key]

            def free(p: model.Person) -> bool:
                if (p.name, day) in chosen or (p.name, day) in r.away or (kind.skill and kind.skill not in p.skills):
                    return False
                before, after = chosen.get((p.name, day - 1)), chosen.get((p.name, day + 1))
                if (before and key in r.clash[before]) or (after and after in r.clash[key]):
                    return False
                if p.max_minutes is not None and load[p.name] + kind.minutes > p.max_minutes:
                    return False
                run = 1
                while (p.name, day - run) in chosen:
                    run += 1
                return p.max_run is None or run <= p.max_run

            for p in sorted(filter(free, r.people), key=lambda p: (load[p.name], p.name))[:need]:
                chosen[p.name, day] = key
                load[p.name] += kind.minutes
        return self._candidate(data, "whoever has worked least, in date order", chosen)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        plans = {"search": Weights(0, 1, 0)} if data.roster.benchmark else data.weights
        out, fewest = [], None
        if data.roster.current is not None:
            seconds /= 2
            found, chosen, _ = model.solve(data.roster, Weights(0, 0, 0), data.params.engine, seconds, data.seed, count_changes=True)
            if found.objective is not None:
                fewest = data.roster.changes(chosen)
        for name, weights in plans.items():
            found, chosen, _ = model.solve(data.roster, weights, data.params.engine, seconds / len(plans), data.seed, most_changes=fewest)
            if found.status == "infeasible":
                self._explain(data, seconds)
            if found.objective is not None:
                out.append(self._candidate(data, name, chosen, proven_optimal=found.status == "optimal", gap=round_gap(found.gap)))
        return out

    def _explain(self, data: Data, seconds: float) -> None:
        """Says what stands in the way, and has a second engine confirm it."""
        r, engine = data.roster, data.params.engine
        reasons, solution = [], {}
        elastic, chosen, short = model.solve(r, Weights(0, 0, 0), engine, seconds, count_short=True)
        if elastic.objective is not None:
            placed = Counter((d, k) for (_, d), k in chosen.items())
            gaps = [{"date": (r.start + dt.timedelta(d)).isoformat() if r.start else d, "shift": r.kinds[k].shift, "skill": r.kinds[k].skill, "short": need - placed[d, k]}
                    for (d, k), (need, _, _) in sorted(r.cover.items()) if placed[d, k] < need]
            solution = {"short_by_at_least": short, "one_way_to_be_short": gaps}
            proven = "at least" if elastic.status == "optimal" else "in the best roster found,"
            reasons.append(f"Filling every place is impossible under these rules: {proven} {short} of {sum(c[0] for c in r.cover.values())} places stay empty, for example " + ", ".join(f"{g['short']} on {g['shift']} {g['skill']} {g['date']}".replace("  ", " ") for g in gaps[:4]) + ".")
        helps = [text for rule, text in RULES.items() if model.solve(r, Weights(0, 0, 0), engine, seconds / 6, without=rule)[0].objective is not None]
        reasons.append(f"Relaxing any one of these alone makes it possible: {', '.join(helps)}." if helps else "Relaxing any single rule is not enough, so it needs more people or less demand.")
        if r.budget_cents is not None:
            cheapest, _, _ = model.solve(r, Weights(1, 0, 0), engine, seconds / 3, without="budget")
            if cheapest.objective is not None:
                cents = round(cheapest.bound if cheapest.status != "optimal" and cheapest.bound else cheapest.objective)
                solution["cheapest_possible"] = cents / 100
                reasons.append(f"No roster that keeps the other rules costs less than {cents / 100:,.2f}.")
        if other := compute.second(engine):
            second = model.solve(r, Weights(0, 0, 0), other, seconds, data.seed)[0].status
            check = Check(name="infeasible", kind="cross_solver", passed={"infeasible": True, "unknown": None}.get(second, False), detail=f"{other} separately finds the problem {second}")
        else:
            check = Check(name="infeasible", kind="cross_solver", passed=None, detail=f"no second engine is installed, so only {engine} says so")
        raise Infeasible(reasons, [check], solution)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        benchmark = "nrp" in problem.datasets
        checks = check_benchmark(problem.datasets["nrp"], solution) if benchmark else check_roster(problem, solution)
        if benchmark and params.cross_check_seconds:
            other = compute.second(params.engine)
            if other is None:
                checks.append(Check(name="second_engine", kind="cross_solver", passed=None, required=False, detail="no second engine is installed"))
            else:
                found, _, _ = model.solve(model.read(problem), Weights(0, 1, 0), other, params.cross_check_seconds, problem.seed)
                mine = solution["totals"]["penalty"]
                better = found.objective is not None and found.objective < mine - 0.5
                said = "found nothing" if found.objective is None else f"reached {found.objective:g}{', proven best' if found.status == 'optimal' else ''}"
                checks.append(Check(name="second_engine", kind="cross_solver", required=False, passed=None if found.status in ("unknown", "feasible") and not better else not better, detail=f"{other} {said}; this roster has {mine}"))
        return checks

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, r = best.metrics, baseline.metrics, data.roster
        proof = "No better roster exists under this model." if m["proven_optimal"] else f"The search stopped on its time limit; the best possible may be up to {m['gap']:.1%} better."
        findings = [Finding(status="verified" if m["proven_optimal"] else "uncertain", text=proof)]
        if r.benchmark:
            return f"A roster with a penalty of {m['penalty']}. {proof}", findings
        summary = f"The {best.name} roster fills {best.solution['totals']['filled']} of {best.solution['totals']['needed']} places at a labor cost of {m['labor_cost']:,.2f}, with {m['request_penalty']} in broken requests and a gap of {m['unpopular_spread']} between the most and fewest nights and weekends anyone works. {proof}"
        findings.append(Finding(status="verified", text=f"Coverage is {m['coverage']:.1%}; filling shifts in date order reaches {b['coverage']:.1%}."))
        if "changes" in m:
            summary = f"This roster differs from the one in force on {m['changes']} of its working days. " + summary
            findings.append(Finding(status="verified", text=f"Counted per person and day, {m['changes']} change. Building it anew by hand changes {b['changes']}."))
        if "utilization" in m:
            findings.append(Finding(status="verified", text=f"The roster uses {m['utilization']:.0%} of the hours people may work. The least used person has {m['least_used']:.0%} of theirs and the most used {m['most_used']:.0%}."))
        findings.append(Finding(status="assumption", text="Nobody is assumed to have worked just before the first date, because the inputs do not say."))
        if not any(p.cents_per_hour for p in r.people):
            findings.append(Finding(status="assumption", text="No hourly costs were given, so cost played no part."))
        return summary, findings


def round_gap(gap: float | None) -> float | None:
    return None if gap is None else round(gap, 6)
