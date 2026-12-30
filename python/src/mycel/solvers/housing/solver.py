from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MOST = 1500


class Params(Strict):
    rent_share: float = Field(0.3, gt=0, le=1, description="Most of a household's income that rent may take, unless a constraint says otherwise. The US housing department calls households that pay more than 30% cost burdened")
    spare_bedrooms: int = Field(1, ge=0, le=10, description="Bedrooms a home may have beyond what the household needs, unless a constraint says otherwise")


def _words(raw: str) -> frozenset[str]:
    return frozenset(w.strip().lower() for w in raw.split(";") if w.strip())


def _day(raw: str) -> str:
    return date.fromisoformat(raw).isoformat() if raw.strip() else ""


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.people = tables.read(
            problem.datasets["households"],
            {"household": tables.text, "bedrooms": tables.positive, "income": tables.positive, "points": tables.positive},
            {"needs": _words, "areas": _words, "since": _day, "group": tables.text},
        )
        self.homes = tables.read(problem.datasets["homes"], {"home": tables.text, "bedrooms": tables.positive, "rent": tables.positive}, {"features": _words, "area": tables.text})
        ask = []
        for rows, key in ((self.people, "household"), (self.homes, "home")):
            seen: set[str] = set()
            for r in rows:
                if r[key] in seen:
                    ask.append(f"{key}s line {r.line}: {r[key]} is there twice. Give each {key} one row and a name of its own.")
                seen.add(r[key])
                if r["bedrooms"] != int(r["bedrooms"]):
                    ask.append(f"{key}s line {r.line}: bedrooms has to be a whole number.")
        known = {(h["area"] or "").lower() for h in self.homes}
        for r in self.people:
            if r["areas"] and not known & r["areas"]:
                ask.append(f"households line {r.line}: no home is in {', '.join(sorted(r['areas']))}. Write areas as in the homes file, or leave them empty.")
        limits = {c.name: c for c in problem.limits()}
        if any(c.op != "<=" or c.value < 0 for c in limits.values()):
            ask.append("Give limits as `rent_share <= 30%` and `spare_bedrooms <= 1`.")
        if ask:
            raise NeedsInput(ask[:6])
        if max(len(self.people), len(self.homes)) > MOST:
            raise TooLarge(f"There are {len(self.people)} households and {len(self.homes)} homes, and this solver takes {MOST} of each. Split them by area.")
        self.given = "rent_share" in limits
        self.share = limits["rent_share"].value if self.given else params.rent_share
        self.spare = limits["spare_bedrooms"].value if "spare_bedrooms" in limits else params.spare_bedrooms

        size = np.array([p["bedrooms"] for p in self.people])[:, None]
        rooms = np.array([h["bedrooms"] for h in self.homes])[None, :]
        income = np.array([p["income"] for p in self.people])[:, None]
        rent = np.array([h["rent"] for h in self.homes])[None, :]
        # Rent as a share of income. Somebody without income can only take a home that costs nothing.
        self.part = np.divide(rent, income, out=np.where(rent > 0, np.inf, 0.0) * np.ones_like(income), where=income > 0)
        self.rules = {
            "bedrooms": (rooms >= size) & (rooms <= size + self.spare),
            "needs": np.array([[p["needs"] is None or p["needs"] <= (h["features"] or frozenset()) for h in self.homes] for p in self.people]),
            "area": np.array([[not p["areas"] or (h["area"] or "").lower() in p["areas"] for h in self.homes] for p in self.people]),
            "rent": self.part <= self.share + 1e-9,
        }
        self.fits = np.logical_and.reduce(list(self.rules.values()))
        self.near = [np.flatnonzero(row).tolist() for row in self.fits]
        self.spares = rooms - size
        self.unused = np.array([[len((h["features"] or frozenset()) - (p["needs"] or frozenset())) for h in self.homes] for p in self.people])
        # Most points first, then the longest wait. Who has no date comes last.
        self.order = sorted(range(len(self.people)), key=lambda i: (-self.people[i]["points"], self.people[i]["since"] or "9999", i))

    def key(self, i: int) -> tuple[float, str]:
        return -self.people[i]["points"], self.people[i]["since"] or "9999"


def reach(data: Data, i: int, holder: dict[int, int]) -> tuple[dict[int, int], int | None]:
    """The homes a household could get if others moved to another home that fits them, each with the household
    that leads there, and the first of them that is free."""
    came, todo = {}, [i]
    for who in todo:
        for h in data.near[who]:
            if h not in came:
                came[h] = who
                if h not in holder:
                    return came, h
                todo.append(holder[h])
    return came, None


class HousingPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        data = Data(problem, params)
        if not data.fits.any():
            others = data.rules["bedrooms"] & data.rules["needs"] & data.rules["area"]
            least = data.part[others].min() if others.any() else np.inf
            raise Infeasible(
                [f"Every home that is right in size, needs and area costs too much. The first one fits at rent_share <= {np.ceil(least * 1000) / 10:g}%." if np.isfinite(least) else "No home has the bedrooms, the features and the area that any of the households needs."],
                [Check(name="infeasible", kind="constraint", passed=True, detail=f"{len(data.people)} households compared with {len(data.homes)} homes")],
            )
        return data

    def _candidate(self, data: Data, name: str, got: dict[int, int]) -> Candidate:
        """`got` is the home of each household that has one."""
        people, homes, holder = data.people, data.homes, {h: i for i, h in got.items()}
        placed, left = [], []
        for i in data.order:
            p = people[i]
            if i in got:
                h = homes[got[i]]
                placed.append({"household": p["household"], "points": p["points"], "home": h["home"], "rent": h["rent"], "rent_share": round(float(data.part[i, got[i]]), 4), "spare_bedrooms": int(h["bedrooms"] - p["bedrooms"])})
                continue
            fits = int(data.fits[i].sum())
            others = data.rules["bedrooms"][i] & data.rules["needs"][i] & data.rules["area"][i]
            least = float(data.part[i][others].min()) if others.any() else np.inf
            came, free = reach(data, i, holder)
            row = {"household": p["household"], "points": p["points"], "homes_that_fit": fits, "reason": "", "least_rent_share": round(least, 4) if np.isfinite(least) else None, "points_to_beat": None}
            if fits:
                row["reason"] = "a home is free" if free is not None else "others need them more"
                if free is None:
                    row["points_to_beat"] = min(people[holder[h]]["points"] for h in came)
            elif others.any():
                row["reason"] = "rent too high"
            else:
                alone = [n for n in ("bedrooms", "needs", "area") if not data.rules[n][i].any()]
                row["reason"] = {"bedrooms": "no home of that size", "needs": "no home with what they need", "area": "no home in their areas"}[alone[0]] if alone else "no home has it all"
            left.append(row)
        empty = [h["home"] for k, h in enumerate(homes) if k not in holder]
        whole = sum(p["points"] for p in people)
        met = sum(r["points"] for r in placed)
        shares = [r["rent_share"] for r in placed]
        totals = {
            "housed": len(placed),
            "left_out": len(left),
            "points_met": round(met, 3),
            "points_met_share": round(met / whole, 4) if whole else 1.0,
            "mean_rent_share": round(sum(shares) / len(shares), 4) if shares else 0.0,
            "spare_bedrooms": sum(r["spare_bedrooms"] for r in placed),
            "empty_homes": len(empty),
        }
        each = self._cost(data)
        cost = sum(float(each[i, h]) for i, h in got.items())
        return Candidate(name=name, solution={"housed": placed, "left_out": left, "empty_homes": empty, "totals": totals}, metrics=dict(totals), score=round(whole - met + cost / 1e5, 6))

    @staticmethod
    def _cost(data: Data) -> np.ndarray:
        """What decides between plans that house the same households: features nobody there needs, spare bedrooms, rent."""
        return data.unused + data.spares + np.where(data.fits, data.part, 0.0)

    def baseline(self, data: Data) -> Candidate:
        got: dict[int, int] = {}
        taken: set[int] = set()
        for i in data.order:
            free = [h for h in data.near[i] if h not in taken]
            if free:
                got[i] = min(free, key=lambda h: (data.homes[h]["bedrooms"], data.homes[h]["rent"], h))
                taken.add(got[i])
        return self._candidate(data, "in order, the smallest home that fits", got)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from scipy.optimize import linear_sum_assignment

        # In order of need, each household gets a home if those before it can all keep one, moving where they must.
        # Who can be housed together forms a matroid, so this order gives the most points of all plans.
        holder: dict[int, int] = {}
        has: dict[int, int] = {}
        for i in data.order:
            came, h = reach(data, i, holder)
            while h is not None:
                who = came[h]
                before = has.get(who)
                holder[h], has[who], h = who, h, before
        chosen = sorted(holder.values())
        cost = np.where(data.fits, self._cost(data), 1e7)[chosen]
        rows, cols = linear_sum_assignment(cost)
        return [self._candidate(data, "most need met", {chosen[r]: int(c) for r, c in zip(rows, cols)})]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, t, b = best.solution, best.metrics, baseline.metrics
        findings = [
            Finding(status="verified", text=f"Going down the list and giving each household the smallest home that fits houses {b['housed']} with {b['points_met']:g} points, against {t['housed']} with {t['points_met']:g} here."),
            Finding(status="verified", text="Nobody left out has more points than somebody whose home they could have, even if others moved around."),
        ]
        why: dict[str, list[str]] = {}
        for r in s["left_out"]:
            why.setdefault(r["reason"], []).append(r["household"])
        for reason, names in sorted(why.items(), key=lambda x: -len(x[1])):
            findings.append(Finding(status="verified", text=f"Left out, {reason}: {', '.join(names[:6])}" + (f" and {len(names) - 6} more." if len(names) > 6 else ".")))
        near = [r for r in s["left_out"] if r["reason"] == "rent too high" and r["least_rent_share"] is not None]
        if near:
            r = min(near, key=lambda r: r["least_rent_share"])
            findings.append(Finding(status="verified", text=f"The nearest miss on rent is {r['household']}, who would pay {r['least_rent_share']:.1%} of their income for the cheapest home that is otherwise right."))
        row, out = {p["household"]: i for i, p in enumerate(data.people)}, {r["household"] for r in s["left_out"]}
        size: dict[int, int] = {}
        for r in s["left_out"]:
            n = int(data.people[row[r["household"]]]["bedrooms"])
            size[n] = size.get(n, 0) + 1
        if size:
            n = max(size, key=lambda k: (size[k], k))
            findings.append(Finding(status="verified", text=f"Of the {len(out)} left out, {size[n]} need {n} bedroom{'s' if n != 1 else ''}, more than any other size."))
        where = {h["home"]: k for k, h in enumerate(data.homes)}
        holder = {where[r["home"]]: row[r["household"]] for r in s["housed"]}
        tied = [p for p in out if any(data.key(holder[h]) == data.key(row[p]) for h in reach(data, row[p], holder)[0] if h in holder)]
        if tied:
            findings.append(Finding(status="uncertain", text=f"{', '.join(sorted(tied)[:4])} had the same points and date as a household that got a home. The order in the file decided, so settle these by your own rule."))
        groups: dict[str, list[bool]] = {}
        for p in data.people:
            if p["group"]:
                groups.setdefault(p["group"], []).append(p["household"] not in out)
        if len(groups) > 1:
            findings.append(Finding(status="verified", text="Housed by group: " + ", ".join(f"{g} {sum(v)} of {len(v)}" for g, v in sorted(groups.items())) + ". Look into large differences before you use the list."))
        if not data.given:
            findings.append(Finding(status="assumption", text=f"Rent may take up to {data.share:.0%} of income, as no limit was given."))
        findings.append(Finding(status="assumption", text="The points say who needs a home most. They are taken from your file as they are."))
        return f"Houses {t['housed']} of {len(data.people)} households in {len(data.homes)} homes and meets {t['points_met_share']:.0%} of all need points. {t['empty_homes']} homes stay empty.", findings
