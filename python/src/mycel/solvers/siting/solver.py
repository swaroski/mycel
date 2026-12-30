from __future__ import annotations

import math
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.answer import names, same
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables
from mycel.skills.geography import distance

from .check import check

MOST = 1000
EXACT = 20_000  # pairs of place and site up to which the whole problem goes to the optimizer
YES = {"yes": True, "true": True, "1": True, "open": True, "no": False, "false": False, "0": False, "": False}


class Params(Strict):
    unit: str = Field("km", max_length=20, description="The unit of the distances, for the text")
    near: float | None = Field(None, gt=0, description="A way that counts as near. Adds the share of people within it")


def yes(raw: str) -> bool:
    if raw.lower() not in YES:
        raise ValueError(f"{raw!r} is not yes or no")
    return YES[raw.lower()]


def straight(a: tuple[str, float, float], b: tuple[str, float, float]) -> float:
    if a[0] == "plane":
        return math.hypot(a[1] - b[1], a[2] - b[2])
    return distance(a[1:], b[1:])


def position(row: Any, name: str) -> tuple[str, float, float]:
    if row["lat"] is not None and row["lon"] is not None:
        if abs(row["lat"]) > 90 or abs(row["lon"]) > 180:
            raise NeedsInput(f"{name} has lat {row['lat']:g} and lon {row['lon']:g}, which is not on Earth.")
        return "earth", row["lat"], row["lon"]
    if row["x"] is not None and row["y"] is not None:
        return "plane", row["x"], row["y"]
    raise NeedsInput(f"{name} has no position. Give lat and lon, or x and y, or a distances file.")


class Data:
    def __init__(self, problem: Problem, params: Params):
        import numpy as np

        from . import model

        spot = {"lat": tables.number, "lon": tables.number, "x": tables.number, "y": tables.number}
        self.params = params
        self.places = tables.read(problem.datasets["places"], {"place": tables.text, "people": tables.positive}, {**spot, "group": tables.text})
        self.sites = tables.read(problem.datasets["sites"], {"site": tables.text}, {**spot, "cost": tables.positive, "open": yes})
        if len(self.places) > MOST or len(self.sites) > MOST:
            raise TooLarge(f"There are {len(self.places)} places and {len(self.sites)} sites, and this solver takes {MOST} of each. Join small places that lie together.")
        rows = {r["place"]: i for i, r in enumerate(self.places)}
        columns = {r["site"]: j for j, r in enumerate(self.sites)}
        if len(rows) != len(self.places) or len(columns) != len(self.sites):
            raise NeedsInput("Every place and every site needs its own name.")
        self.people = np.array([r["people"] for r in self.places])
        if self.people.sum() <= 0:
            raise NeedsInput("Nobody lives in these places. Fill in `people`.")
        way = np.full((len(rows), len(columns)), model.FAR)
        if "distances" in problem.datasets:
            for r in tables.read(problem.datasets["distances"], {"place": tables.text, "site": tables.text, "distance": tables.positive}):
                if r["place"] not in rows or r["site"] not in columns:
                    raise NeedsInput(f"Line {r.line} of distances names {r['place']} and {r['site']}, and one of them is not in the other files.")
                way[rows[r["place"]], columns[r["site"]]] = r["distance"]
        else:
            a, b = [position(r, r["place"]) for r in self.places], [position(r, r["site"]) for r in self.sites]
            if len({k for k, _, _ in a + b}) > 1:
                raise NeedsInput("Some positions are in degrees and some in kilometers. Use one kind.")
            for i, p in enumerate(a):
                way[i] = [straight(p, q) for q in b]
        self.real = way.copy()
        limits = constraints.at_most(problem)
        if "sites" not in limits and "budget" not in limits:
            raise NeedsInput("Say how many sites may be open, as `sites <= number`, or what may be spent, as `budget <= number`.")
        if "budget" in limits and any(r["cost"] is None and not r["open"] for r in self.sites):
            raise NeedsInput("With a budget, every site that is not open yet needs a cost.")
        self.farthest = limits.get("farthest")
        if self.farthest is not None:
            way[way > self.farthest + 1e-9] = model.FAR
        fixed = np.array([bool(r["open"]) for r in self.sites])
        cost = np.array([0.0 if r["open"] else r["cost"] or 0.0 for r in self.sites])
        self.town = model.Town(way, self.people, cost, fixed, int(min(limits.get("sites", len(columns)), len(columns))), limits.get("budget", math.inf))
        if self.town.most < max(1, fixed.sum()):
            raise NeedsInput(f"{int(fixed.sum())} sites are open already, and the limit is {self.town.most}.")


class SitePlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, chosen: list[int], bound: float | None = None) -> Candidate:
        t, people = data.town, float(data.people.sum())
        ways = data.real[:, chosen]
        nearest = ways.argmin(axis=1)
        way = ways.min(axis=1)
        total = float((way * data.people).sum())
        new = [j for j in chosen if not t.fixed[j]]
        rows = [{"place": r["place"], "people": r["people"], "site": data.sites[chosen[k]]["site"], "distance": round(float(d), 4)} for r, k, d in zip(data.places, nearest, way)]
        served = [{"site": data.sites[j]["site"], "new": not bool(t.fixed[j]), "cost": float(t.cost[j]), "people": float(data.people[nearest == k].sum())} for k, j in enumerate(chosen)]
        groups: dict[str, list[float]] = {}
        for r, d in zip(data.places, way):
            g = groups.setdefault(r["group"] or "", [0.0, 0.0, 0.0])
            g[0] += r["people"]
            g[1] += r["people"] * float(d)
            g[2] = max(g[2], float(d)) if r["people"] else g[2]
        spots = {"places": [], "sites": []}
        if all(r["lat"] is not None or r["x"] is not None for r in [*data.places, *data.sites]):
            xy = lambda r: [r["lon"], r["lat"]] if r["lat"] is not None else [r["x"], r["y"]]  # noqa: E731
            spots = {"places": [xy(r) for r in data.places], "sites": [{"site": r["site"], "at": xy(r), "open": j in chosen, "new": j in new} for j, r in enumerate(data.sites)]}
        solution: dict[str, Any] = {
            "open": served, "places": rows, "map": spots, "unit": data.params.unit,
            "groups": [{"group": g, "people": n, "average": round(s / n, 4) if n else None, "farthest": round(f, 4)} for g, (n, s, f) in groups.items() if g],
            "totals": {"total_distance": total, "average": total / people, "farthest": float(way[data.people > 0].max()), "cost": float(t.cost[chosen].sum())},
        }
        metrics: dict[str, Any] = {"average_distance": round(total / people, 4), "farthest": round(solution["totals"]["farthest"], 4), "sites_opened": len(new), "cost": round(solution["totals"]["cost"], 2)}
        if data.params.near is not None:
            metrics["share_near"] = round(float(data.people[way <= data.params.near + 1e-9].sum()) / people, 4)
        if bound is not None:
            metrics["gap"] = round(max(0.0, total - bound) / total, 6) if total else 0.0
        return Candidate(name=name, solution=solution, metrics=metrics, score=total)

    answer = ({"site": tables.text}, {})

    def outside(self, data: Data, rows: list[tables.Row]) -> tuple[Candidate, list[Check]]:
        at = {same(r["site"]): j for j, r in enumerate(data.sites)}
        strange = [f"{r['site']} is not in sites" for r in rows if same(r["site"]) not in at]
        # Sites that run already stay open, whether the answer lists them or not.
        chosen = {at[same(r["site"])] for r in rows if same(r["site"]) in at} | {j for j, open_ in enumerate(data.town.fixed) if open_}
        if not chosen:
            raise NeedsInput([f"None of the sites in the answer is in your files. {s}." for s in strange[:3]])
        return self._candidate(data, "the answer", sorted(chosen)), [names(list(dict.fromkeys(strange)))]

    def baseline(self, data: Data) -> Candidate:
        """Opening near the largest places first, while the limits allow it."""
        import numpy as np

        t = data.town
        chosen, spent = [int(j) for j in np.flatnonzero(t.fixed)], 0.0
        for i in np.argsort(-data.people, kind="stable"):
            for j in np.argsort(data.real[i], kind="stable")[:1]:
                if int(j) not in chosen and len(chosen) < t.most and spent + t.cost[j] <= t.budget + 1e-9:
                    chosen.append(int(j))
                    spent += float(t.cost[j])
        return self._candidate(data, "next to the largest places", chosen or [int(t.cost.argmin())])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from . import model

        t = data.town
        found = model.plan(t, seconds * 0.4)
        if found is None:
            self._explain(data, seconds * 0.5)
            return []
        chosen, proven = found.open, found.total - found.bound <= 1e-6 * max(1.0, found.total)
        if not proven and t.way.size <= EXACT:
            proven, other = model.exact(t, seconds * 0.3, found.total)
            if other and model.total(t, other) < found.total:
                chosen = other
        best = self._candidate(data, "shortest ways", chosen, found.bound)
        best.metrics["proven_optimal"] = proven
        best.solution |= {"prices": [float(p) for p in found.prices], "bound": found.bound, "scenarios": self._scenarios(data, chosen, seconds * 0.15)}
        best.time_limited = not proven
        out = [best]
        fair = self._fair(data, best.solution["totals"]["farthest"], seconds * 0.15)
        if fair and sorted(fair) != sorted(chosen):
            out.append(self._candidate(data, "nobody far away", fair))
        return out

    def _scenarios(self, data: Data, chosen: list[int], seconds: float) -> list[dict[str, Any]]:
        """What less and more would buy."""
        from . import model

        t, rows = data.town, []
        if math.isfinite(t.budget):
            tries = [(share, t.most, t.budget * share) for share in (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0)]
        else:
            low = max(1, int(t.fixed.sum()))
            tries = [(n, n, math.inf) for n in range(max(low, t.most - 4), min(len(t.cost), t.most + 4) + 1)]
        plans = [chosen]
        for _, most, budget in tries:
            other = model.Town(t.way, t.people, t.cost, t.fixed, most, budget)
            if found := model.plan(other, seconds / len(tries) / 2):
                plans.append(found.open)
                if t.way.size <= EXACT:
                    proven, better = model.exact(other, seconds / len(tries) / 2, found.total)
                    plans += [better] if proven else []
            # A plan found for one limit may also be the best for a wider one.
            if fit := [p for p in plans if len(p) <= most and float(t.cost[p].sum()) <= budget + 1e-9]:
                found = min(fit, key=lambda p: model.total(t, p))
                c = self._candidate(data, "", found).metrics
                rows.append({"limit": budget if math.isfinite(budget) else most, "kind": "budget" if math.isfinite(budget) else "sites", "open": len(found), **{k: c[k] for k in ("average_distance", "farthest", "cost")}})
        return rows

    def _fair(self, data: Data, reach: float, seconds: float) -> list[int] | None:
        """The plan with the shortest farthest way, by asking for shorter ones until none is left."""
        import numpy as np

        from . import model

        t, best = data.town, None
        ways = np.unique(t.way[(t.way < reach - 1e-9) & (data.people[:, None] > 0)])
        low, high = 0, len(ways) - 1
        while low <= high:
            middle = (low + high) // 2
            way = np.where(t.way <= ways[middle] + 1e-12, t.way, model.FAR)
            way[data.people == 0] = 0.0
            status, chosen = model.cover(model.Town(way, t.people, t.cost, t.fixed, t.most, t.budget), seconds / 12)
            if chosen:
                best, high = (way, chosen), middle - 1
            elif status == "infeasible":
                low = middle + 1
            else:
                break
        if best is None:
            return None
        found = model.plan(model.Town(best[0], t.people, t.cost, t.fixed, t.most, t.budget), seconds / 4)
        return found.open if found else best[1]

    def _explain(self, data: Data, seconds: float) -> None:
        from . import model

        t, away = data.town, [r["place"] for r, row in zip(data.places, data.town.way) if row.min() >= model.FAR]
        limit = f"within {data.farthest:g} {data.params.unit}" if data.farthest is not None else "at all"
        if away:
            raise Infeasible([f"{', '.join(away[:5])}{f' and {len(away) - 5} more' if len(away) > 5 else ''} can reach no site {limit}, whichever is opened."], [Check(name="infeasible", kind="constraint", passed=True, detail="read from the distances")])
        status, _ = model.cover(t, seconds)
        if status == "infeasible":
            reasons = [f"No set of sites within the limits reaches everyone {limit}."]
            _, more = model.cover(model.Town(t.way, t.people, t.cost * 0, t.fixed, len(t.cost), math.inf), seconds)
            if more:
                reasons.append(f"With no limit on number and money, {len(more)} open sites would.")
            other = compute.second("highs", ("scip", "z3"))  # CP-SAT takes whole numbers only
            said = model.cover(t, seconds, other)[0] if other else ""
            detail = f"{other} separately finds the problem {said}" if other else "HiGHS proved it; no second engine is installed"
            raise Infeasible(reasons, [Check(name="infeasible", kind="cross_solver", passed={"infeasible": True, "optimal": False, "feasible": False}.get(said), detail=detail)])

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s, unit = best.metrics, baseline.metrics, best.solution, data.params.unit
        findings = [Finding(status="verified", text=f"Opening next to the largest places gives an average way of {b['average_distance']:.3g} {unit}, against {m['average_distance']:.3g} here.")]
        findings.append(Finding(status="verified", text="No other choice within the limits has a shorter average way." if m["gap"] < 1e-6 else f"No plan within the limits can shorten the average way by more than {m['gap']:.2%}."))
        if m["proven_optimal"] and m["gap"] >= 1e-6:
            findings.append(Finding(status="estimate", text="The optimizer reports that none can shorten it at all."))
        last = max((r for r in s["places"] if r["people"]), key=lambda r: r["distance"])
        findings.append(Finding(status="verified", text=f"The longest way is from {last['place']}: {last['distance']:.3g} {unit}."))
        if len(s["groups"]) > 1:
            g = sorted(s["groups"], key=lambda g: g["average"] or 0)
            findings.append(Finding(status="verified", text=f"{g[-1]['group']} has the longest average way, {g[-1]['average']:.3g} {unit}. {g[0]['group']} has the shortest, {g[0]['average']:.3g}."))
        more = [r for r in s["scenarios"] if r["limit"] > (data.town.budget if math.isfinite(data.town.budget) else data.town.most)]
        if more:
            r = more[0]
            what = f"A budget of {r['limit']:,.0f}" if r["kind"] == "budget" else f"{r['limit']} open sites"
            findings.append(Finding(status="estimate", text=f"{what} would bring the average way to {r['average_distance']:.3g} {unit}."))
        far = int(((data.real >= 1e14).all(axis=1)).sum())
        if far:
            findings.append(Finding(status="uncertain", text=f"{far} places have no way to any site in the file."))
        findings.append(Finding(status="assumption", text="People go to the nearest open site, and it has room for all of them."))
        if "x" in data.places[0].raw or "lat" in data.places[0].raw:
            findings.append(Finding(status="assumption", text="Distances are straight lines unless a distances file was given. Roads are longer."))
        new = [r["site"] for r in s["open"] if r["new"]]
        names = ", ".join(new[:6]) + (f" and {len(new) - 6} more" if len(new) > 6 else "")
        return (f"Open {names}. The average way is then {m['average_distance']:.3g} {unit}." if new else f"Open nothing new. The average way stays {m['average_distance']:.3g} {unit}."), findings
