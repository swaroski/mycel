from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables
from mycel.skills.graphs import circles

from .check import check

MOST_SYSTEMS, MOST_LINKS, MOST_WEEKS = 150, 600, 156
ROUNDS = 20_000  # of the search, for each of its starts
RULES = ("first", "together")


class Params(Strict):
    start: str = Field("", description="The first day of week 1, as 2027-01-04")
    settle: int = Field(2, ge=1, le=26, description="Weeks from one wave to the next at least. In this time a wave can be undone by itself")


def rule(raw: str) -> str:
    if raw.lower() not in RULES:
        raise ValueError(f"{raw!r} is not first or together. Leave it empty when the order is free")
    return raw.lower()


class Data:
    def __init__(self, problem: Problem, params: Params):
        from . import model

        files, self.params, self.seed = problem.datasets, params, problem.seed
        limits = constraints.at_most(problem)
        if not limits.keys() & {"risk", "systems", "back_hours"}:
            raise NeedsInput("Say how much may move in one wave, as `risk <= number`, `systems <= number` or `back_hours <= number`. Without that, moving everything at once is the shortest way.")
        try:
            self.start = dt.date.fromisoformat(params.start)
        except ValueError:
            raise NeedsInput("Give `start`, the first day of week 1, as a date like 2027-01-04.") from None
        capacity = {}
        for r in tables.read(files["teams"], {"team": tables.text, "days_per_week": tables.positive}):
            if r["team"] in capacity:
                raise NeedsInput(f"Line {r.line} of teams has {r['team']} a second time.")
            capacity[r["team"]] = r["days_per_week"]
        self.rows: dict[str, Any] = {}
        for r in tables.read(files["systems"], {"system": tables.text, "team": tables.text, "days": tables.positive}, {"risk": tables.positive, "back_hours": tables.positive}):
            if r["system"] in self.rows:
                raise NeedsInput(f"Line {r.line} of systems has {r['system']} a second time.")
            if r["days"] and not capacity.get(r["team"]):
                raise NeedsInput(f"Line {r.line} of systems: the team {r['team']} has no days in teams.")
            self.rows[r["system"]] = r
        self.links = []
        for r in tables.read(files["links"], {"system": tables.text, "needs": tables.text}, {"rule": rule, "cost": tables.positive}):
            if missing := [r[k] for k in ("system", "needs") if r[k] not in self.rows]:
                raise NeedsInput(f"Line {r.line} of links names {missing[0]}, which is not in systems.")
            if r["system"] != r["needs"]:
                self.links.append(r)
        if len(self.rows) > MOST_SYSTEMS or len(self.links) > MOST_LINKS:
            raise TooLarge(f"There are {len(self.rows)} systems and {len(self.links)} links, and this solver takes {MOST_SYSTEMS} and {MOST_LINKS}. Plan each platform or region by itself.")

        # What has to move together becomes one unit: by rule, or because each needs the other first.
        both = [(r["needs"], r["system"]) for r in self.links if r["rule"]] + [(r["system"], r["needs"]) for r in self.links if r["rule"] == "together"]
        unit = {name: i for i, group in enumerate(circles(list(self.rows), both)) for name in group}
        for name in self.rows:
            unit.setdefault(name, len(set(unit.values())))
        names = defaultdict(list)
        for name in self.rows:
            names[unit[name]].append(name)
        most = {k: limits[k] for k in ("risk", "systems", "back_hours") if k in limits}
        units = []
        for i in range(len(names)):
            work, rows = defaultdict(float), [self.rows[n] for n in names[i]]
            for r in rows:
                work[r["team"]] += r["days"]
            units.append(model.Unit(names[i], dict(work), {"risk": sum(self.risk(r) for r in rows), "systems": float(len(rows)), "back_hours": sum(r["back_hours"] or 0.0 for r in rows)}))
        heavy = [f"{' and '.join(u.names[:6])} {'have to move together and ' if len(u.names) > 1 else ''}bring {u.loads[k]:g} of {k.replace('_', ' ')} into one wave, and the limit is {n:g}." for u in units for k, n in most.items() if u.loads[k] > n + 1e-9]
        if heavy:
            raise Infeasible(heavy[:5], [Check(name="infeasible", kind="constraint", passed=True, detail="read from the files")])
        first = sorted({(unit[r["needs"]], unit[r["system"]]) for r in self.links if r["rule"] == "first" and unit[r["needs"]] != unit[r["system"]]})
        links = [(unit[r["system"]], unit[r["needs"]], 1.0 if r["cost"] is None else r["cost"]) for r in self.links if unit[r["system"]] != unit[r["needs"]]]

        self.frozen = []
        for r in tables.read(files["freezes"], {"from": tables.date, "to": tables.date}) if "freezes" in files else []:
            if r["to"] < r["from"]:
                raise NeedsInput(f"Line {r.line} of freezes ends before it begins.")
            self.frozen.append((r["from"], r["to"]))
        self.case = model.Case(units, first, links, capacity, most, [], params.settle)
        self.limit = int(min(limits["weeks"], MOST_WEEKS)) if "weeks" in limits else None
        if self.limit is None:
            self.case.open = self.weeks(MOST_WEEKS)
            by_hand = model.fill(self.case)
            if by_hand is None:
                raise TooLarge(f"The work does not end within {MOST_WEEKS} weeks. Give the teams more days, or plan fewer systems.")
            # Long enough to prepare everything first and then move in as many waves as by hand.
            busy = max(math.ceil(sum(u.work.get(t, 0.0) for u in units) / n) if n else 0 for t, n in capacity.items())
            last = busy + params.settle * len(set(by_hand))
            last += sum(not free for free in self.case.open[:last])
            self.case.open = self.weeks(min(MOST_WEEKS, max(last, max(by_hand) + 1)))
        else:
            if self.limit < 1:
                raise NeedsInput("Give `weeks` as at least 1.")
            self.case.open = self.weeks(self.limit)

    def risk(self, r: Any) -> float:
        return 1.0 if r["risk"] is None else r["risk"]

    def weeks(self, n: int) -> list[bool]:
        """For each week, whether it is free of freezes."""
        days = [(self.start + dt.timedelta(7 * t), self.start + dt.timedelta(7 * t + 6)) for t in range(n)]
        return [not any(a <= to and b >= since for since, to in self.frozen) for a, b in days]


class MigrationPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def _order(self, data: Data, names: list[str]) -> list[str]:
        """What others need first goes first."""
        needs = {n: {r["needs"] for r in data.links if r["system"] == n and r["needs"] in names and r["rule"] == "first"} for n in names}
        out: list[str] = []
        while left := [n for n in names if n not in out]:
            out.append(next((n for n in left if needs[n] <= set(out)), left[0]))  # in a circle, any order
        return out

    def _candidate(self, data: Data, name: str, at: list[int], proven: bool = False) -> Candidate:
        week = {n: at[i] + 1 for i, u in enumerate(data.case.units) for n in u.names}
        weeks, waves = sorted(set(week.values())), []
        date = lambda w: str(data.start + dt.timedelta(7 * (w - 1)))  # noqa: E731
        for k, w in enumerate(weeks):
            order = self._order(data, [n for n in data.rows if week[n] == w])
            rows = [data.rows[n] for n in order]
            stuck = [n for n in order if data.rows[n]["back_hours"] is None]
            waves.append({
                "wave": k + 1, "week": w, "date": date(w), "systems": "; ".join(order), "count": len(order), "risk": math.fsum(data.risk(r) for r in rows), "back_hours": math.fsum(r["back_hours"] or 0.0 for r in rows),
                "back": "; ".join(reversed(order)) if not stuck else "", "no_way_back": "; ".join(stuck), "back_until": weeks[k + 1] if k + 1 < len(weeks) else w + data.params.settle,
            })
        number = {w: k + 1 for k, w in enumerate(weeks)}
        bridges = []
        for r in data.links:
            a, b, c = week[r["system"]], week[r["needs"]], 1.0 if r["cost"] is None else r["cost"]
            if a != b:
                bridges.append({"system": r["system"], "needs": r["needs"], "from_week": min(a, b), "until_week": max(a, b), "weeks": abs(a - b), "cost": c * abs(a - b)})
        total = math.fsum(b["cost"] for b in bridges)
        solution = {
            "method": name, "waves": waves, "systems": [{"system": n, "wave": number[w], "week": w, "date": date(w)} for n, w in week.items()], "bridges": bridges,
            "totals": {"bridge_cost": total, "bridge_weeks": sum(b["weeks"] for b in bridges), "weeks": weeks[-1]},
        }
        metrics = {"bridge_cost": round(total, 2), "bridge_weeks": solution["totals"]["bridge_weeks"], "waves": len(waves), "weeks": weeks[-1], "proven_optimal": proven}
        # The end decides only between plans with the same bridging.
        return Candidate(name=name, solution=solution, metrics=metrics, score=total, time_limited=name != "as soon as possible" and not proven)

    def baseline(self, data: Data) -> Candidate:
        from . import model

        at = model.fill(data.case)
        return self._candidate(data, "as soon as possible", at) if at else Candidate(name="as soon as possible", solution={}, metrics={"bridge_cost": None})

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from . import model

        case, status = data.case, ""
        at = model.fill(case)
        if at is None:
            status, at, _ = model.solve(case, seconds * 0.4, soonest=True)
        if at is None:
            if status == "infeasible":
                self._explain(data, seconds * 0.5)
            return []
        at = model.improve(case, at, ROUNDS, seconds * 0.3, data.seed)
        now = model.cost(case, at)
        status, other, _ = model.solve(case, seconds * 0.4, below=now)
        if other and model.cost(case, other) < now - 1e-9:
            at = model.polish(case, other)
            now = model.cost(case, at)
        _, sooner, _ = model.solve(case, seconds * 0.2, below=now + 1e-7, soonest=True)
        if sooner and (model.cost(case, sooner), max(sooner)) < (now + 1e-6, max(at)):
            at = model.polish(case, sooner)  # a plan that is only as good may have a better one next to it
        return [self._candidate(data, "least time side by side", at, status == "optimal" or now < 1e-9)]

    def _explain(self, data: Data, seconds: float) -> None:
        from dataclasses import replace

        from . import model

        reasons = [f"The systems cannot all move within {data.limit} weeks."]
        for team, days in data.case.capacity.items():
            work = sum(u.work.get(team, 0.0) for u in data.case.units)
            if work > days * data.limit + 1e-9:
                reasons.append(f"{team} has {work:g} days of work and {days * data.limit:g} days in that time.")
        longer = replace(data.case, open=data.weeks(MOST_WEEKS))
        if by_hand := model.fill(longer):
            longer.open = longer.open[: max(by_hand) + 1]
            found = model.solve(longer, seconds, soonest=True)[1] or by_hand
            reasons.append(f"{max(found) + 1} weeks would do.")
        raise Infeasible(reasons, [Check(name="infeasible", kind="cross_solver", passed=None, detail="HiGHS proved it. No second engine was asked")])

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.start, params.settle, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s, findings = best.metrics, baseline.metrics, best.solution, []
        for w in s["waves"][:8]:
            names = w["systems"].split("; ")
            findings.append(Finding(status="verified", text=f"Wave {w['wave']}, week of {w['date']}: {', '.join(names[:8])}{f' and {len(names) - 8} more' if len(names) > 8 else ''}."))
        if b["bridge_cost"] is None:
            findings.append(Finding(status="verified", text="Moving whatever is ready as soon as possible does not end in time."))
        else:
            findings.append(Finding(status="verified", text=f"Moving whatever is ready as soon as possible needs {b['bridge_weeks']} weeks of bridges at a cost of {b['bridge_cost']:g} and ends in week {b['weeks']}, against {m['bridge_weeks']} weeks at {m['bridge_cost']:g} and week {m['weeks']} here."))
        findings.append(Finding(status="estimate", text="The optimizer reports that no plan needs less bridging." if m["proven_optimal"] else "The time ran out before the optimizer could rule out a plan with less bridging."))
        if s["bridges"]:
            longest = max(s["bridges"], key=lambda x: x["weeks"])
            findings.append(Finding(status="verified", text=f"The longest bridge is between {longest['system']} and {longest['needs']}, for {longest['weeks']} weeks."))
        stuck = [w for w in s["waves"] if w["no_way_back"]]
        if stuck:
            findings.append(Finding(status="verified", text="There is no way back after " + ", or ".join(f"wave {w['wave']}, because of {w['no_way_back'].replace('; ', ' and ')}" for w in stuck[:4]) + "."))
        if slow := max((w for w in s["waves"] if not w["no_way_back"]), key=lambda w: w["back_hours"], default=None):
            findings.append(Finding(status="estimate", text=f"Going back takes longest for wave {slow['wave']}: {slow['back_hours']:g} hours if done one after the other. Keep a wave's bridges and old systems until the next wave starts."))
        findings.append(Finding(status="assumption", text="Teams prepare in advance and get their work done in the days given. Every connection between the systems is in links."))
        return f"Move the {len(data.rows)} systems in {m['waves']} waves, the last in the week of {s['waves'][-1]['date']}. Bridges between old and new are needed for {m['bridge_weeks']} weeks in all.", findings
