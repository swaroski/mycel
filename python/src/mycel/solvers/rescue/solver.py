from __future__ import annotations

import math
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables
from mycel.skills.geography import distance

from .check import check

MOST = {"donations": 40, "charities": 15, "vans": 10}
SPOT = {"lat": tables.number, "lon": tables.number, "x": tables.number, "y": tables.number}


class Params(Strict):
    speed: float = Field(20, gt=0, le=200, description="Kilometers per hour in a straight line. Streets are longer than that line, so take less than the speed on the street")
    stop: int = Field(10, ge=0, le=240, description="Minutes to load a donation or to unload at a charity")
    fairness: float = Field(0.5, ge=0, le=1, description="What a kg at the wrong charity counts against a kg wasted. 0 ignores the shares")


def hour(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


class Data:
    def __init__(self, problem: Problem, params: Params):
        from . import model

        self.seed = problem.seed
        clock, text, amount = tables.clock, tables.text, tables.positive
        self.donations = tables.read(problem.datasets["donations"], {"donation": text, "kg": amount, "ready": clock, "spoils": clock}, {"closes": clock, **SPOT})
        self.charities = tables.read(problem.datasets["charities"], {"charity": text, "people": amount, "opens": clock, "closes": clock}, {"room": amount, **SPOT})
        self.vans = tables.read(problem.datasets["vans"], {"van": text, "room": amount, "starts": clock, "ends": clock}, SPOT)
        given = {"donations": self.donations, "charities": self.charities, "vans": self.vans}
        for role, rows in given.items():
            if len(rows) > MOST[role]:
                raise TooLarge(f"There are {len(rows)} {role}, and this solver takes {MOST[role]}. Plan parts of the city by themselves.")
        spots = [(r[role[:-1] if role != "charities" else "charity"], role, r) for role, rows in given.items() for r in rows]
        ask, lines = [], {}
        for name, role, r in spots:
            if name in lines:
                ask.append(f"{role} line {r.line}: {name} is there already. Give every donation, charity and van its own name.")
            lines[name] = r
        ask += [f"donations line {r.line}: {r['donation']} spoils at {hour(r['spoils'])}, before it is ready." for r in self.donations if r["spoils"] < r["ready"]]
        ask += [f"donations line {r.line}: {r['donation']} has no weight." for r in self.donations if not r["kg"]]
        ask += [f"charities line {r.line}: {r['charity']} closes before it opens." for r in self.charities if r["closes"] < r["opens"]]
        ask += [f"vans line {r.line}: {r['van']} ends before it starts." for r in self.vans if r["ends"] < r["starts"]]
        if not sum(r["people"] for r in self.charities):
            ask.append("No charity feeds anybody. Fill in `people`.")
        for c in problem.limits():
            if c.op != {"wasted": "<=", "lowest_share": ">="}[c.name] or c.value < 0 or (c.name == "lowest_share" and c.value > 1):
                ask.append(f"Give {c.name} as `wasted <= kg` or `lowest_share >= 60%`, from 0 to 100%.")
        if ask:
            raise NeedsInput(ask[:6])
        way = self._ways(problem, spots, params)
        n, c = len(self.donations), len(self.charities)
        kinds: dict[tuple, list[int]] = {}
        for v, r in enumerate(self.vans):
            row = n + c + v
            kinds.setdefault((r["room"], r["starts"], r["ends"], tuple(way[row]), tuple(w[row] for w in way)), []).append(v)
        self.alike = list(kinds.values())
        keep = [*range(n + c), *(n + c + vs[0] for vs in self.alike)]
        people = sum(r["people"] for r in self.charities)
        limits = {c.name: c.value for c in problem.limits()}
        self.day = model.Day(
            [[way[a][b] for b in keep] for a in keep], [r["kg"] for r in self.donations], [r["ready"] for r in self.donations],
            [min(r["spoils"], r["closes"] if r["closes"] is not None else r["spoils"]) for r in self.donations],
            [[min(r["spoils"], s["closes"]) for s in self.charities] for r in self.donations], [r["opens"] for r in self.charities],
            [r["people"] / people for r in self.charities], [math.inf if r["room"] is None else r["room"] for r in self.charities],
            [(*k[:3], len(vs)) for k, vs in kinds.items()], params.stop, params.fairness, limits.get("lowest_share"), limits.get("wasted"),
        )

    def _ways(self, problem: Problem, spots: list, params: Params) -> list[list[int]]:
        names = {name: i for i, (name, _, _) in enumerate(spots)}
        if "travel" in problem.datasets:
            told: dict[tuple[int, int], int] = {}
            for r in tables.read(problem.datasets["travel"], {"from": tables.text, "to": tables.text, "minutes": tables.positive}):
                if r["from"] not in names or r["to"] not in names:
                    raise NeedsInput(f"travel line {r.line} goes from {r['from']} to {r['to']}, and one of them is not in the other files.")
                if told.setdefault((names[r["from"]], names[r["to"]]), math.ceil(r["minutes"])) != math.ceil(r["minutes"]):
                    raise NeedsInput(f"travel line {r.line}: {r['from']} to {r['to']} is there twice with different minutes.")
            # A pair that nobody gave takes longer than the day.
            return [[0 if a == b else told.get((a, b), told.get((b, a), 1440)) for b in range(len(spots))] for a in range(len(spots))]
        kind = "earth" if spots[0][2]["lat"] is not None else "plane"
        keys = ("lat", "lon") if kind == "earth" else ("x", "y")
        at = []
        for name, role, r in spots:
            if r[keys[0]] is None or r[keys[1]] is None:
                raise NeedsInput(f"{role} line {r.line}: {name} has no {' and '.join(keys)}. Give every place the same kind of position, or a travel file.")
            if kind == "earth" and (abs(r["lat"]) > 90 or abs(r["lon"]) > 180):
                raise NeedsInput(f"{role} line {r.line}: {name} is not on Earth.")
            at.append((r[keys[0]], r[keys[1]]))
        return [[math.ceil((distance(a, b) if kind == "earth" else math.dist(a, b)) / params.speed * 60 - 1e-6) for b in at] for a in at]


class FoodRescue(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, rounds: list[Any]) -> Candidate:
        """Drives the rounds as early as possible and writes down every stop."""
        day, n = data.day, len(data.donations)
        left, stops, got = [list(v) for v in data.alike], [], [0.0] * len(data.charities)
        reach = [r["charity"] for r in data.charities]
        minutes = 0
        for r in sorted(rounds, key=lambda r: (r.kind, r.pairs)):
            v = left[r.kind].pop(0)
            at, time, aboard, home = n + len(reach) + r.kind, day.vans[r.kind][1], 0.0, n + len(reach) + r.kind
            for number, (i, c) in enumerate(r.steps, 1):
                to = i if c < 0 else n + c
                if to != at or c < 0:
                    come = max(time + day.way[at][to], day.ready[i] if c < 0 else day.opens[c])
                    minutes += day.way[at][to]
                    at, time = to, come + day.stop
                aboard += day.kg[i] if c < 0 else -day.kg[i]
                if c >= 0:
                    got[c] += day.kg[i]
                stops.append({"van": data.vans[v]["van"], "stop": number, "action": "pick up" if c < 0 else "drop off", "donation": data.donations[i]["donation"], "place": data.donations[i]["donation"] if c < 0 else reach[c], "arrive": hour(come), "leave": hour(time), "kg": day.kg[i], "on_board": round(aboard, 3)})
            minutes += day.way[at][home]
        stops.sort(key=lambda s: [r["van"] for r in data.vans].index(s["van"]))
        saved, taken = sum(got), {s["donation"] for s in stops}
        charities = [{"charity": c, "people": r["people"], "kg": round(g, 3), "fair_kg": round(f * saved, 3), "share": round(g / (f * saved), 4) if f * saved else None} for c, r, g, f in zip(reach, data.charities, got, day.fair)]
        wrong = sum(max(0.0, f * saved - g) for f, g in zip(day.fair, got))
        wasted = [{"donation": r["donation"], "kg": r["kg"], "in_reach": self._reach(day, i)} for i, r in enumerate(data.donations) if r["donation"] not in taken]
        lost = sum(day.kg) - saved
        lowest = min((c["share"] for c in charities if c["share"] is not None), default=0.0)
        totals = {"donated_kg": round(sum(day.kg), 3), "saved_kg": round(saved, 3), "wasted_kg": round(lost, 3), "misplaced_kg": round(wrong, 3), "lowest_share": lowest, "driving_minutes": minutes}
        return Candidate(name=name, solution={"stops": stops, "charities": charities, "wasted": wasted, "totals": totals}, metrics={k: v for k, v in totals.items() if k != "donated_kg"}, score=round(lost + day.weight * wrong + 0.01 * minutes, 6))

    def _reach(self, day: Any, i: int) -> bool:
        """Whether some van could bring this donation somewhere if it had nothing else to do."""
        n = len(day.kg)
        for k, (room, start, end, _) in enumerate(day.vans):
            home = n + len(day.opens) + k
            picked = max(start + day.way[home][i], day.ready[i])
            if day.kg[i] > room or picked > day.until[i]:
                continue
            for c, last in enumerate(day.latest[i]):
                come = max(picked + day.stop + day.way[i][n + c], day.opens[c])
                if come <= last and day.kg[i] <= day.room[c] and come + day.stop + day.way[n + c][home] <= end:
                    return True
        return False

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "one donation at a time", self._by_hand(data))

    def _by_hand(self, data: Data) -> list[Any]:
        """Van by van: fetch what spoils first and take it straight to the charity furthest behind."""
        from .model import Round

        day, n, rounds, done, got = data.day, len(data.donations), [], set(), [0.0] * len(data.charities)
        for v in [k for k, van in enumerate(day.vans) for _ in range(van[3])]:
            room, time, end, _ = day.vans[v]
            at = home = n + len(got) + v
            steps, pairs, minutes = [], [], 0
            while True:
                for i in sorted(set(range(n)) - done, key=lambda i: (day.latest[i], i)):
                    picked = max(time + day.way[at][i], day.ready[i])
                    if day.kg[i] > room or picked > day.until[i]:
                        continue
                    fits = []
                    for c, last in enumerate(day.latest[i]):
                        come = max(picked + day.stop + day.way[i][n + c], day.opens[c])
                        if come <= last and got[c] + day.kg[i] <= day.room[c] and come + day.stop + day.way[n + c][home] <= end:
                            fits.append((got[c] / day.fair[c] if day.fair[c] else math.inf, c, come + day.stop))
                    if fits:
                        _, c, time = min(fits)
                        break
                else:
                    break
                minutes += day.way[at][i] + day.way[i][n + c]
                at = n + c
                got[c] += day.kg[i]
                done.add(i)
                pairs.append((i, c))
                steps += [(i, -1), (i, c)]
            if steps:
                rounds.append(Round(v, tuple(sorted(pairs)), minutes + day.way[at][home], steps))
        return rounds

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from .model import plan

        found = plan(data.day, seconds * 0.9, self._by_hand(data), data.seed)
        proven = found.bound is not None and found.cost - found.bound <= 1e-6
        # Driving nowhere breaks no share inside the model, but nobody gets a share either.
        if proven and not found.late and (found.short > 1e-6 or (data.day.least and not found.rounds)):
            self._explain(data, seconds)
        best = self._candidate(data, "rounds chosen together", found.rounds)
        best.metrics |= {"proven_optimal": proven, "within_kg": None if found.bound is None or found.short > 1e-6 else round(max(0.0, found.cost - found.bound), 3)}
        best.time_limited = found.late
        return [best]

    def _explain(self, data: Data, seconds: float) -> None:
        from dataclasses import replace

        from .model import plan

        day, reasons = data.day, []
        for limit, text in (("wasted", "at least {:g} kg would be wasted"), ("least", "the lowest share would be {:.0%}")):
            if getattr(day, limit) is None:
                continue
            free = self._candidate(data, "", plan(replace(day, **{limit: None}), seconds * 0.5, self._by_hand(data), data.seed).rounds).metrics
            value = free["wasted_kg"] if limit == "wasted" else free["lowest_share"]
            other = " and the other limit kept" if day.wasted is not None and day.least is not None else ""
            name = {"wasted": "wasted", "least": "lowest_share"}[limit]
            reasons.append(f"Without the limit on {name}{other}, " + text.format(value) + " in the best plan.")
        raise Infeasible(["The vans cannot do this in the time they have.", *reasons], [Check(name="infeasible", kind="constraint", passed=True, detail="no set of rounds meets the limits, after a complete search")])

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, best.solution
        far, late = [w for w in s["wasted"] if not w["in_reach"]], [w for w in s["wasted"] if w["in_reach"]]
        told = lambda rows: ", ".join(f"{w['donation']} ({w['kg']:g} kg)" for w in rows)  # noqa: E731
        findings = [Finding(status="verified", text=f"Fetching one donation at a time would waste {b['wasted_kg']:g} kg, against {m['wasted_kg']:g} kg here.")]
        if far:
            findings.append(Finding(status="verified", text=f"No van can bring these to an open charity in time, even with nothing else to do: {told(far)}. Ask those donors for an earlier time or find somebody close by."))
        if late:
            findings.append(Finding(status="verified", text=f"These could be saved with more vans or more time: {told(late)}."))
        served = [c for c in s["charities"] if c["share"] is not None]
        if len(served) > 1:
            low, high = min(served, key=lambda c: c["share"]), max(served, key=lambda c: c["share"])
            findings.append(Finding(status="verified", text=f"For its number of people, {low['charity']} gets the least, {low['share']:.0%} of an equal share, and {high['charity']} the most, {high['share']:.0%}."))
        if m["proven_optimal"]:
            findings.append(Finding(status="estimate", text="The optimizer reports that no other plan does better on waste, shares and driving together."))
        elif m["within_kg"] is not None:
            findings.append(Finding(status="estimate", text=f"The optimizer reports that no plan can do better by more than {m['within_kg']:g} kg."))
        else:
            findings.append(Finding(status="uncertain", text="A better plan may exist. The search was cut short before it could tell."))
        if "x" in data.donations[0].raw or "lat" in data.donations[0].raw:
            findings.append(Finding(status="assumption", text="Driving times are straight lines at one speed unless a travel file was given."))
        findings.append(Finding(status="assumption", text="The food keeps until the time the donor gave, and nobody checked its temperature here."))
        total = s["totals"]
        used, left = len({x["van"] for x in s["stops"]}), len(s["wasted"])
        rest = f"{left} donation{'s are' if left > 1 else ' is'} left behind" if left else "Nothing is left behind"
        return f"Saves {total['saved_kg']:g} of {total['donated_kg']:g} kg with {used} van{'s' if used != 1 else ''}. {rest}.", findings
