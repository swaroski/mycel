"""Reads the inputs into one structure and states the roster as a linear model."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from mycel.compute import INF, LinearModel, Outcome
from mycel.core import NeedsInput, Problem, TooLarge
from mycel.skills import tables

MAX_CHOICES = 400_000
# Rules that can be switched off one at a time to find which of them clash.
RULES = {
    "min_hours": "minimum hours",
    "max_hours": "maximum hours",
    "max_run": "the limit on consecutive working days",
    "min_run": "the minimum run of working days",
    "min_off": "the minimum run of days off",
    "weekends": "the limit on weekends",
    "rest": "rest between shifts",
    "unavailable": "days marked unavailable",
    "budget": "the labor cost limit",
}


@dataclass
class Person:
    name: str
    skills: frozenset[str] = frozenset()
    cents_per_hour: int = 0
    min_minutes: int = 0
    max_minutes: int | None = None
    max_weekly_minutes: int | None = None
    max_run: int | None = None
    min_run: int = 1
    min_off: int = 1
    max_weekends: int | None = None
    max_of_kind: dict[str, int] = field(default_factory=dict)


@dataclass
class Kind:
    """One kind of place to fill: a shift, and the skill it asks for if any."""

    shift: str
    skill: str
    minutes: int
    unpopular: bool = False


@dataclass
class Roster:
    days: int
    people: list[Person]
    kinds: dict[str, Kind]
    # Kinds that may not follow a kind on the next day.
    clash: dict[str, set[str]]
    # (day, kind) -> needed, penalty per place short, penalty per place over
    cover: dict[tuple[int, str], tuple[int, int, int]]
    away: set[tuple[str, int]]
    # name, day, shift ("" for any), wants it, weight
    requests: list[tuple[str, int, str, bool, int]]
    weekend_days: list[tuple[int, ...]]
    start: dt.date | None = None
    coverage: float = 1.0
    budget_cents: int | None = None
    benchmark: bool = False
    # The roster in force, for a new one that changes little of it.
    current: dict[tuple[str, int], str] | None = None

    def changes(self, chosen: dict[tuple[str, int], str]) -> int:
        """On how many days somebody works otherwise than in the roster in force."""
        now = self.current or {}
        return sum(now.get(at) != chosen.get(at) for at in now.keys() | chosen.keys())

    def cents(self, person: Person, kind: str) -> int:
        return round(person.cents_per_hour * self.kinds[kind].minutes / 60)


def _want(raw: str) -> str:
    if raw.lower() not in ("on", "off", "unavailable"):
        raise ValueError(f"{raw!r} is not on, off or unavailable")
    return raw.lower()


def read(problem: Problem) -> Roster:
    if "nrp" in problem.datasets:
        if len(problem.datasets) > 1 or problem.constraints:
            raise NeedsInput("A benchmark instance holds its own staff, demand and rules. Give it alone.")
        return read_nrp(Path(problem.datasets["nrp"]))
    absent = [r for r in ("staff", "shifts", "demand") if r not in problem.datasets]
    if absent:
        raise NeedsInput([f"Add a {r} dataset." for r in absent])

    ask: list[str] = []
    staff = tables.read(problem.datasets["staff"], {"name": tables.text}, {
        "skills": tables.text, "hourly_cost": tables.positive, "min_hours": tables.positive, "max_hours": tables.positive,
        "max_weekly_hours": tables.positive, "max_consecutive_days": tables.whole, "min_consecutive_days": tables.whole,
        "min_days_off": tables.whole, "max_weekends": tables.whole,
    })
    shifts = tables.read(problem.datasets["shifts"], {"shift": tables.text, "start": tables.clock, "end": tables.clock})
    demand = tables.read(problem.datasets["demand"], {"date": tables.date, "shift": tables.text, "needed": tables.whole}, {"skill": tables.text})
    wishes = tables.read(problem.datasets["requests"], {"name": tables.text, "date": tables.date, "want": _want}, {"shift": tables.text, "weight": tables.whole}) if "requests" in problem.datasets else []

    names = [r["name"] for r in staff]
    ask += [f"staff.csv lists {n} more than once." for n in sorted({n for n in names if names.count(n) > 1})]
    times = {r["shift"]: (r["start"], r["end"] + (24 * 60 if r["end"] <= r["start"] else 0)) for r in shifts}
    ask += [f"demand line {r.line} asks for the shift {r['shift']!r}, which shifts does not list." for r in demand if r["shift"] not in times]
    ask += [f"demand line {r.line} needs fewer than zero people." for r in demand if r["needed"] < 0]
    ask += [f"requests line {r.line} names {r['name']!r}, who is not in staff." for r in wishes if r["name"] not in names]
    ask += [f"requests line {r.line} names the shift {r['shift']!r}, which shifts does not list." for r in wishes if r["shift"] and r["shift"] not in times]
    held = {s.strip().lower() for r in staff for s in (r["skills"] or "").split("|") if s.strip()}
    ask += [f"demand line {r.line} needs the skill {r['skill']!r}, which nobody has." for r in demand if r["skill"] and r["skill"].lower() not in held]
    limits = {c.name: c for c in problem.limits()}
    for name, op in {"coverage": ">=", "labor_cost": "<=", "min_rest_hours": ">=", "max_consecutive_days": "<="}.items():
        if name in limits and limits[name].op != op:
            ask.append(f"{name} takes {op}, not {limits[name].op}.")
    if "labor_cost" in limits and any(r["hourly_cost"] is None for r in staff):
        ask.append("A labor_cost limit needs an hourly_cost for every person.")
    if ask:
        raise NeedsInput(ask[:10])

    start = min(r["date"] for r in demand)
    days = (max(r["date"] for r in demand) - start).days + 1
    if days > 366:
        raise TooLarge(f"The demand spans {days} days. One roster can be at most 366.")
    rest = limits["min_rest_hours"].value * 60 if "min_rest_hours" in limits else 11 * 60
    cap = int(limits["max_consecutive_days"].value) if "max_consecutive_days" in limits else None
    kinds, cover = {}, {}
    for r in demand:
        skill = (r["skill"] or "").lower()
        key = f"{r['shift']}/{skill}"
        begin, end = times[r["shift"]]
        kinds[key] = Kind(r["shift"], skill, end - begin, unpopular=end > 23 * 60 or begin < 6 * 60)
        at = ((r["date"] - start).days, key)
        cover[at] = (cover.get(at, (0, 0, 0))[0] + r["needed"], 0, 0)
    clash = {a: {b for b in kinds if times[kinds[b].shift][0] + 24 * 60 - times[kinds[a].shift][1] < rest} for a in kinds}
    minutes = lambda h: None if h is None else round(h * 60)  # noqa: E731
    people = []
    for r in staff:
        own = r["max_consecutive_days"]
        people.append(Person(
            name=r["name"], skills=frozenset(s.strip().lower() for s in (r["skills"] or "").split("|") if s.strip()),
            cents_per_hour=round((r["hourly_cost"] or 0) * 100), min_minutes=minutes(r["min_hours"]) or 0, max_minutes=minutes(r["max_hours"]),
            max_weekly_minutes=minutes(r["max_weekly_hours"]), max_run=min((v for v in (own, cap) if v is not None), default=None),
            min_run=r["min_consecutive_days"] or 1, min_off=r["min_days_off"] or 1, max_weekends=r["max_weekends"],
        ))
    inside = [r for r in wishes if 0 <= (r["date"] - start).days < days]
    weekends: dict[tuple[int, int], list[int]] = {}
    for d in range(days):
        day = start + dt.timedelta(d)
        if day.weekday() >= 5:
            weekends.setdefault(day.isocalendar()[:2], []).append(d)
    roster = Roster(
        days=days, people=people, kinds=kinds, clash=clash, cover=cover,
        away={(r["name"], (r["date"] - start).days) for r in inside if r["want"] == "unavailable"},
        requests=[(r["name"], (r["date"] - start).days, r["shift"] or "", r["want"] == "on", 1 if r["weight"] is None else r["weight"]) for r in inside if r["want"] != "unavailable"],
        weekend_days=[tuple(d) for d in weekends.values()], start=start,
        coverage=limits["coverage"].value if "coverage" in limits else 1.0,
        budget_cents=round(limits["labor_cost"].value * 100) if "labor_cost" in limits else None,
    )
    if "current" in problem.datasets:
        rows = tables.read(problem.datasets["current"], {"name": tables.text, "date": tables.date, "shift": tables.text}, {"skill": tables.text})
        # A shift nobody needs any more keeps its name, and counts as one that changes.
        roster.current = {(r["name"], (r["date"] - start).days): f"{r['shift']}/{(r['skill'] or '').lower()}" for r in rows if r["name"] in names and 0 <= (r["date"] - start).days < days}
    return _sized(roster)


def _sized(roster: Roster) -> Roster:
    choices = len(roster.people) * roster.days * len(roster.kinds)
    if choices > MAX_CHOICES:
        raise TooLarge(f"{len(roster.people)} people over {roster.days} days with {len(roster.kinds)} kinds of shift is {choices:,} choices. The limit is {MAX_CHOICES:,}; split the roster by team or period.")
    return roster


def read_nrp(path: Path) -> Roster:
    sections: dict[str, list[list[str]]] = {}
    current: list[list[str]] = []
    for line in path.read_text("utf-8").splitlines():
        line = line.strip()
        if line.startswith("SECTION_"):
            current = sections.setdefault(line, [])
        elif line and not line.startswith("#"):
            current.append(line.split(","))
    try:
        days = int(sections["SECTION_HORIZON"][0][0])
        kinds = {r[0]: Kind(r[0], "", int(r[1])) for r in sections["SECTION_SHIFTS"]}
        clash = {r[0]: {s for s in r[2].split("|") if s} for r in sections["SECTION_SHIFTS"]}
        people = [Person(
            name=r[0], max_of_kind={k: int(v) for k, v in (p.split("=") for p in r[1].split("|"))}, max_minutes=int(r[2]), min_minutes=int(r[3]),
            max_run=int(r[4]), min_run=int(r[5]), min_off=int(r[6]), max_weekends=int(r[7]),
        ) for r in sections["SECTION_STAFF"]]
        return _sized(Roster(
            days=days, people=people, kinds=kinds, clash=clash,
            cover={(int(r[0]), r[1]): (int(r[2]), int(r[3]), int(r[4])) for r in sections["SECTION_COVER"]},
            away={(r[0], int(d)) for r in sections["SECTION_DAYS_OFF"] for d in r[1:]},
            requests=[(r[0], int(r[1]), r[2], on, int(r[3])) for on, s in ((True, "SECTION_SHIFT_ON_REQUESTS"), (False, "SECTION_SHIFT_OFF_REQUESTS")) for r in sections.get(s, [])],
            weekend_days=[(d, d + 1) for d in range(5, days - 1, 7)], benchmark=True,
        ))
    except (KeyError, IndexError, ValueError) as e:
        raise NeedsInput(f"{path.name} is not an instance file from schedulingbenchmarks.org ({e!r}).") from e


@dataclass
class Weights:
    cost: int
    requests: int
    spread: int


def solve(roster: Roster, weights: Weights, engine: str, seconds: float, seed: int = 0, without: str = "", count_short: bool = False, most_changes: int | None = None, count_changes: bool = False) -> tuple[Outcome, dict[tuple[str, int], str], int]:
    """The best roster as (person, day) -> kind, and how many places it leaves
    empty. `without` leaves one of RULES out. `count_short` lets places stay
    empty and minimizes only how many do. `count_changes` minimizes only what
    differs from the roster in force, and `most_changes` limits that."""
    m, on = LinearModel(), lambda rule: without != rule
    x: dict[tuple[str, int, str], int] = {}
    price = Weights(0, 0, 0) if count_short else weights
    penalty: dict[tuple[str, int, str], int] = {}
    constant = 0
    for name, day, shift, wanted, weight in roster.requests:
        # Wanting any shift that day is broken by none, wanting one by any other.
        for key, kind in roster.kinds.items():
            if shift in ("", kind.shift):
                penalty[name, day, key] = penalty.get((name, day, key), 0) + (-weight if wanted else weight)
        constant += weight * price.requests if wanted else 0

    for p in roster.people:
        for d in range(roster.days):
            free = not (on("unavailable") and (p.name, d) in roster.away)
            for key, kind in roster.kinds.items():
                if free and (roster.benchmark or (d, key) in roster.cover) and (not kind.skill or kind.skill in p.skills):
                    x[p.name, d, key] = m.var(cost=price.cost * roster.cents(p, key) + price.requests * penalty.get((p.name, d, key), 0))

    now = roster.current or {}
    differs = {v: -1 if now.get((n, d)) == k else 1 for (n, d, k), v in x.items() if now.get((n, d)) == k or (n, d) not in now}
    if count_changes:
        m.cost = [differs.get(v, 0) for v in range(len(m.cost))]
        constant = len(now)
    if most_changes is not None:
        m.add(differs, high=most_changes - len(now))

    top, bottom = (m.var(high=roster.days, cost=price.spread), m.var(high=roster.days, cost=-price.spread)) if price.spread else (None, None)
    for p in roster.people:
        mine = {(d, k): x[p.name, d, k] for d in range(roster.days) for k in roster.kinds if (p.name, d, k) in x}
        work = [[v for (day, _), v in mine.items() if day == d] for d in range(roster.days)]
        for day in work:
            if len(day) > 1:
                m.add({v: 1 for v in day}, high=1)
        if on("rest"):
            for (d, k), v in mine.items():
                after = [mine[d + 1, other] for other in roster.clash[k] if (d + 1, other) in mine]
                if after:
                    m.add({v: 1, **{a: 1 for a in after}}, high=1)
        for k, most in p.max_of_kind.items():
            m.add({v: 1 for (_, kind), v in mine.items() if kind == k}, high=most)
        time = {v: roster.kinds[k].minutes for (_, k), v in mine.items()}
        if on("max_hours") and p.max_minutes is not None:
            m.add(time, high=p.max_minutes)
        if on("min_hours") and p.min_minutes:
            m.add(time, low=p.min_minutes)
        if on("max_hours") and p.max_weekly_minutes is not None:
            for first in range(0, roster.days, 7):
                m.add({v: roster.kinds[k].minutes for (d, k), v in mine.items() if first <= d < first + 7}, high=p.max_weekly_minutes)
        if on("max_run") and p.max_run is not None:
            for d in range(roster.days - p.max_run):
                m.add({v: 1 for day in work[d : d + p.max_run + 1] for v in day}, high=p.max_run)
        # No run of exactly c days worked (or off) between two of the other kind.
        # Runs touching either end of the period may be shorter.
        for rule, least, sign in (("min_run", p.min_run, 1), ("min_off", p.min_off, -1)):
            for c in range(1, least) if on(rule) else ():
                for d in range(roster.days - c - 1):
                    terms = {v: sign for day in (work[d], work[d + c + 1]) for v in day}
                    terms |= {v: -sign for day in work[d + 1 : d + c + 1] for v in day}
                    m.add(terms, low=1 - c if sign == 1 else -1)
        if on("weekends") and p.max_weekends is not None and roster.weekend_days:
            worked = []
            for weekend in roster.weekend_days:
                w = m.var()
                worked.append(w)
                for d in weekend:
                    if work[d]:
                        m.add({w: 1, **{v: -1 for v in work[d]}}, low=0)
            m.add({w: 1 for w in worked}, high=p.max_weekends)
        if top is not None and bottom is not None:
            hard = {v: -1 for (d, k), v in mine.items() if unpopular(roster, d, k)}
            m.add({top: 1, **hard}, low=0)
            m.add({bottom: 1, **hard}, high=0)

    # An empty place costs more than anything filling it could, so places are
    # left empty only where coverage allows it and the rules demand it.
    dearest = max((abs(c) for c in m.cost), default=0) + price.spread + 1
    short_vars = []
    for (d, key), (needed, under, over) in roster.cover.items():
        placed = {x[p.name, d, key]: 1 for p in roster.people if (p.name, d, key) in x}
        if count_short:
            under, over = 1, 0
        elif not roster.benchmark:
            under, over = 10 * dearest, dearest
        short = m.var(high=needed, cost=under)
        spare = m.var(high=len(roster.people), cost=over)
        short_vars.append(short)
        m.add({**placed, short: 1, spare: -1}, low=needed, high=needed)
    if not roster.benchmark and not count_short:
        total = sum(c[0] for c in roster.cover.values())
        m.add({v: 1 for v in short_vars}, high=total - _ceil(roster.coverage * total))
    if on("budget") and roster.budget_cents is not None:
        by_name = {p.name: p for p in roster.people}
        m.add({v: roster.cents(by_name[n], k) for (n, _, k), v in x.items()}, high=roster.budget_cents)

    found = m.solve(engine, seconds, seed)
    if found.objective is None:
        return found, {}, 0
    found.objective += constant
    found.bound = None if found.bound is None else found.bound + constant
    chosen = {(n, d): k for (n, d, k), v in x.items() if found.values[v] > 0.5}
    return found, chosen, int(sum(found.values[v] for v in short_vars))


def _ceil(value: float) -> int:
    return -int(-(value - 1e-9) // 1)


def unpopular(roster: Roster, day: int, kind: str) -> bool:
    return roster.kinds[kind].unpopular or any(day in w for w in roster.weekend_days)


__all__ = ["INF", "RULES", "Kind", "Person", "Roster", "Weights", "read", "read_nrp", "solve", "unpopular"]
