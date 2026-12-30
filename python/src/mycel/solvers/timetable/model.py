"""Reads a school's week, and places its lessons. CP-SAT finds the periods, with
enough fitting rooms in each, and then the rooms. From there it solves a small
school whole. A large one is improved in two ways at once, by annealing and by
CP-SAT a few subjects at a time, and the better of the two is taken further."""

from __future__ import annotations

import json
import random
import subprocess
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from mycel.compute import LinearModel
from mycel.core import NeedsInput, Problem, TooLarge
from mycel.skills import tables

MAX_COURSES, MAX_ROOMS, MAX_PERIODS = 400, 60, 80
CORES = 8
ANNEAL = 0.75  # its share of the time left once every lesson has a place


@dataclass
class Course:
    """The lessons of one subject for one class, or for several taught together."""

    name: str
    classes: list[str]
    teacher: str
    lessons: int
    min_days: int
    students: int = 0
    kind: str = ""


@dataclass
class Room:
    name: str
    seats: int
    kind: str = ""


@dataclass
class Weights:
    class_gap: int = 5
    teacher_gap: int = 1
    day_short: int = 3
    room_change: int = 1
    alone: int = 0  # a lesson with no other lesson of its class right before or after it
    seat_short: int = 0  # 0 means that a room must be large enough


@dataclass
class School:
    courses: list[Course]
    rooms: list[Room]
    days: list[str]
    periods: int  # in a day
    weights: Weights
    closed: dict[int, set[int]] = field(default_factory=dict)  # course -> periods of the week it cannot have
    shut: dict[int, set[int]] = field(default_factory=dict)  # room -> the same
    per_day: int | None = None  # lessons of one subject on one day
    benchmark: bool = False

    @property
    def week(self) -> int:
        return len(self.days) * self.periods

    def groups(self, teachers: bool) -> dict[str, list[int]]:
        out = defaultdict(list)
        for i, c in enumerate(self.courses):
            for who in [c.teacher] if teachers else c.classes:
                out[who].append(i)
        return out


@dataclass
class Placed:
    status: str
    at: list[list[tuple[int, int]]] = field(default_factory=list)  # per course: (period of the week, room)
    proven: bool = False
    bound: float = 0


def _classes(raw: str) -> list[str]:
    return list(dict.fromkeys(p.strip() for p in raw.split(";") if p.strip()))


def _count(raw: str) -> int:
    value = tables.whole(raw)
    if not 0 < value <= 10_000:
        raise ValueError(f"{raw!r} is not a number above 0")
    return value


def read(problem: Problem, days: list[str], periods: int, per_day: int, weights: Weights) -> School:
    files = problem.datasets
    if "ectt" in files:
        if len(files) > 1:
            raise NeedsInput("An ectt instance is used on its own.")
        return read_ectt(files["ectt"])
    if missing := [r for r in ("lessons", "rooms") if r not in files]:
        raise NeedsInput(f"Add the {' and the '.join(missing)}.")
    rows = tables.read(files["lessons"], {"class": _classes, "subject": tables.text, "teacher": tables.text, "per_week": _count}, {"students": _count, "room_kind": tables.text, "min_days": _count})
    courses = [Course(r["subject"], r["class"], r["teacher"], r["per_week"], r["min_days"] or min(r["per_week"], len(days)), r["students"] or 0, r["room_kind"] or "") for r in rows]
    rooms = [Room(r["room"], 10_000 if r["seats"] is None else r["seats"], r["kind"] or "") for r in tables.read(files["rooms"], {"room": tables.text}, {"seats": _count, "kind": tables.text})]
    _size(courses, rooms, len(days) * periods)
    ask = [f"rooms names {n} twice." for n, k in Counter(r.name for r in rooms).items() if k > 1]
    for (who, subject), k in Counter((w, c.name) for c in courses for w in c.classes).items():
        if k > 1:
            ask.append(f"lessons has {subject} for {who} on more than one row.")
    ask += [f"No room has the kind {k}, which lessons asks for." for k in dict.fromkeys(c.kind for c in courses) if k not in {r.kind for r in rooms} and k]
    if any(not c.kind for c in courses) and all(r.kind for r in rooms):
        ask.append("Every room has a kind, so lessons without a room_kind have nowhere to go.")
    for c in courses:
        if c.min_days > min(c.lessons, len(days)):
            ask.append(f"{c.name} of {', '.join(c.classes)} cannot be spread over {c.min_days} days.")
    closed, shut = defaultdict(set), defaultdict(set)
    names = {d.lower(): i for i, d in enumerate(days)}
    for r in tables.read(files["unavailable"], {"who": tables.text, "day": tables.text}, {"period": _count}) if "unavailable" in files else []:
        day = names.get(r["day"].lower())
        if day is None or (r["period"] or 1) > periods:
            ask.append(f"unavailable line {r.line}: the week has {', '.join(days)} with {periods} periods each.")
            continue
        when = {day * periods + p for p in ([r["period"] - 1] if r["period"] else range(periods))}
        its = [i for i, c in enumerate(courses) if r["who"] == c.teacher or r["who"] in c.classes]
        room = [k for k, x in enumerate(rooms) if x.name == r["who"]]
        if not its and not room:
            ask.append(f"unavailable line {r.line}: {r['who']} is not a teacher, class or room.")
        for i in its:
            closed[i] |= when
        for k in room:
            shut[k] |= when
    if ask:
        raise NeedsInput(ask[:6])
    return School(courses, rooms, days, periods, weights, dict(closed), dict(shut), per_day)


def _size(courses: list, rooms: list, week: int) -> None:
    if len(courses) > MAX_COURSES or len(rooms) > MAX_ROOMS or week > MAX_PERIODS:
        raise TooLarge(f"This solver takes {MAX_COURSES} rows of lessons, {MAX_ROOMS} rooms and {MAX_PERIODS} periods a week, and there are {len(courses)}, {len(rooms)} and {week}.")


def read_ectt(path: str) -> School:
    """The competition's rules, known as UD2. Its room wishes and double lessons belong to other variants."""
    try:
        parts: dict[str, list[list[str]]] = {"": []}
        name = ""
        for line in Path(path).read_text("utf-8").splitlines():
            words = line.split()
            if len(words) == 1 and words[0].endswith(":"):
                name = words[0][:-1]
                parts[name] = []
            elif words and words[0] != "END.":
                parts[name].append(words)
        head = {w[0][:-1]: w[1] for w in parts[""]}
        days, periods = int(head["Days"]), int(head["Periods_per_day"])
        courses = [Course(c[0], [], c[1], int(c[2]), int(c[3]), int(c[4])) for c in parts["COURSES"]]
        at = {c.name: i for i, c in enumerate(courses)}
        for group, _, *members in parts["CURRICULA"]:
            for m in members:
                courses[at[m]].classes.append(group)
        closed = defaultdict(set)
        for name, day, period in parts["UNAVAILABILITY_CONSTRAINTS"]:
            closed[at[name]].add(int(day) * periods + int(period))
        rooms = [Room(r[0], int(r[1])) for r in parts["ROOMS"]]
    except (ValueError, KeyError, IndexError, UnicodeDecodeError) as e:
        raise NeedsInput(f"{Path(path).name} is not an instance in the ECTT format: {e!r}") from e
    _size(courses, rooms, days * periods)
    return School(courses, rooms, [str(d) for d in range(days)], periods, Weights(0, 0, 5, 1, 2, 1), dict(closed), benchmark=True)


def crowded(s: School) -> list[str]:
    """What counting alone shows to be impossible."""
    out = []
    for teachers in (False, True):
        for who, its in s.groups(teachers).items():
            free = s.week - len(set.intersection(*(s.closed.get(i, set()) for i in its)))
            need = sum(s.courses[i].lessons for i in its)
            if need > free:
                out.append(f"{who} has {need} lessons and can be there in {free} periods.")
    for i, c in enumerate(s.courses):
        fits = [k for k, r in enumerate(s.rooms) if r.kind == c.kind and (r.seats >= c.students or s.weights.seat_short)]
        if not fits:
            out.append(f"No {c.kind or 'ordinary'} room has {c.students} seats for {c.name} of {', '.join(c.classes)}.")
    for kind in dict.fromkeys(c.kind for c in s.courses):
        need = sum(c.lessons for c in s.courses if c.kind == kind)
        room = sum(s.week - len(s.shut.get(k, ())) for k, r in enumerate(s.rooms) if r.kind == kind)
        if need > room:
            out.append(f"There are {need} lessons for {kind or 'ordinary'} rooms, and those have {room} periods.")
    return out


def _solver(seconds: float, seed: int, workers: int = CORES):
    from ortools.sat.python import cp_model

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds, solver.parameters.random_seed, solver.parameters.num_workers = seconds, seed, workers
    return solver


def place(s: School, seconds: float, seed: int, start: list[list[tuple[int, int]]]) -> Placed:
    """`start` need not hold every lesson."""
    began = time.monotonic()
    first = _place(s, seconds * 0.3, seed, start, False)
    if first.status != "solved" or first.proven:
        return first
    small = len(s.courses) * s.week * len(s.rooms) <= 6000
    left = seconds - (time.monotonic() - began)
    searches = [] if small else _anneal(s, max(1.0, left * ANNEAL), seed, first)
    try:
        return _improve(s, began + seconds, seed, first, small, searches)
    finally:
        for one in searches:
            one.kill()
            one.wait()
            one.stdout.close()


def _improve(s: School, end: float, seed: int, first: Placed, small: bool, searches: list[subprocess.Popen]) -> Placed:
    """A small school is solved whole. In a large one, a few related subjects at a time are placed anew."""
    r, size, count = random.Random(seed), 12, len(s.courses)
    at, best, bound = first.at, penalty(s, first.at)["penalty"], first.bound
    groups = [g for teachers in (False, True) for g in s.groups(teachers).values()]
    while (left := end - time.monotonic()) > 2 and best > bound + 1e-6:
        if searches and all(one.poll() is not None for one in searches):
            at = min([at, *_annealed(searches)], key=lambda a: penalty(s, a)["penalty"])
            best, searches = penalty(s, at)["penalty"], []
            continue
        if not searches and (size >= count or small):
            whole = _place(s, left, seed, at, True)
            if whole.status == "solved" and penalty(s, whole.at)["penalty"] <= best:
                at, best = whole.at, penalty(s, whole.at)["penalty"]
            return Placed("solved", at, whole.proven, max(bound, whole.bound))
        free = set(r.choice(groups))
        while len(free) < size:
            # Subjects that share a class, a teacher or a period with the ones already free.
            i = r.choice(sorted(free))
            near = [g for g in groups if i in g] + [[j for j in range(count) if {p for p, _ in at[j]} & {p for p, _ in at[i]}]]
            free |= set(r.sample(more, min(3, len(more)))) if (more := sorted(set(r.choice(near)) - free)) else {r.randrange(count)}
        round_began = time.monotonic()
        got = _place(s, min(left, 4.0), r.randrange(1 << 30), at, True, free, CORES // 2 if searches else CORES)
        if got.status == "solved" and penalty(s, got.at)["penalty"] <= best:
            at, best = got.at, penalty(s, got.at)["penalty"]
        # A few large rounds did better than many small ones.
        if not got.proven:
            size = max(6, size - 3)
        elif time.monotonic() - round_began < 1.5:
            size = min(size + 2, count)
    if searches and best > bound + 1e-6:
        at = min([at, *_annealed(searches)], key=lambda a: penalty(s, a)["penalty"])
        best = penalty(s, at)["penalty"]
    return Placed("solved", at, best <= bound + 1e-6, bound)


def _plain(s: School, at: list[list[tuple[int, int]]], bound: float) -> dict:
    """A school as `anneal.py` reads it."""
    w, rooms = s.weights, range(len(s.rooms))
    return {
        "periods": s.periods, "at": at, "bound": bound, "penalty": penalty(s, at)["penalty"],
        "day_short": w.day_short, "room_change": w.room_change, "min_days": [c.min_days for c in s.courses], "per_day": s.per_day or s.periods,
        "kinds": [(w.class_gap, w.alone), (w.teacher_gap, 0)],
        "groups": [(its, int(teachers)) for teachers in (False, True) for its in s.groups(teachers).values()],
        "seat": [[w.seat_short * max(0, c.students - r.seats) if r.kind == c.kind and (w.seat_short or r.seats >= c.students) else None for r in s.rooms] for c in s.courses],
        "can": [[p not in s.closed.get(i, ()) for p in range(s.week)] for i in range(len(s.courses))],
        "open": [[p not in s.shut.get(k, ()) for k in rooms] for p in range(s.week)],
    }


def _anneal(s: School, seconds: float, seed: int, first: Placed) -> list[subprocess.Popen]:
    """Starts searches that differ in their random numbers, each in a process of its own."""
    school = json.dumps(_plain(s, first.at, first.bound)).encode()
    program = [sys.executable, "-I", str(Path(__file__).with_name("anneal.py")), str(seconds)]
    running = [subprocess.Popen([*program, str(seed * 100 + n)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) for n in range(CORES // 2)]
    for one in running:
        one.stdin.write(school)
        one.stdin.close()
    return running


def _annealed(searches: list[subprocess.Popen]) -> list[list[list[tuple[int, int]]]]:
    """What the searches found, once they are done."""
    out = []
    for one in searches:
        text = one.stdout.read()
        if one.wait():
            raise RuntimeError("The annealing search stopped with an error.")
        out.append([[(p, k) for p, k in its] for its in json.loads(text)])
    return out


def _place(s: School, seconds: float, seed: int, start: list[list[tuple[int, int]]], together: bool, free: set[int] | None = None, workers: int = CORES) -> Placed:
    from ortools.sat.python import cp_model

    m, w, cost = cp_model.CpModel(), s.weights, []
    fixed = {i for i in range(len(s.courses)) if free is not None and i not in free}
    x = [{p: m.new_constant(1) for p, _ in start[i]} if i in fixed else {p: m.new_bool_var("") for p in range(s.week) if p not in s.closed.get(i, ())} for i in range(len(s.courses))]
    for i, c in enumerate(s.courses):
        if i in fixed:
            continue
        m.add(sum(x[i].values()) == c.lessons)
        used = []
        for d in range(len(s.days)):
            today = [v for p, v in x[i].items() if p // s.periods == d]
            if not today:
                continue
            if s.per_day is not None:
                m.add(sum(today) <= s.per_day)
            on = m.new_bool_var("")
            m.add(on <= sum(today))
            used.append(on)
        if c.min_days > 1 and w.day_short:
            short = m.new_int_var(0, c.min_days, "")
            m.add(short >= c.min_days - sum(used))
            cost.append(w.day_short * short)
    for teachers in (False, True):
        for its in s.groups(teachers).values():
            if fixed.issuperset(its):
                continue
            busy = [sum(x[i][p] for i in its if p in x[i]) for p in range(s.week)]
            for p in range(s.week):
                if len(its) > 1:
                    m.add(busy[p] <= 1)
            gap = w.teacher_gap if teachers else w.class_gap
            for d in range(len(s.days)):
                day = busy[d * s.periods : (d + 1) * s.periods]
                if gap:
                    # Before the first lesson, or after the last, a free period is no gap.
                    begun, going = [[m.new_bool_var("") for _ in day] for _ in range(2)]
                    for k in range(len(day)):
                        m.add(begun[k] >= day[k])
                        m.add(going[k] >= day[k])
                        if k:
                            m.add(begun[k] >= begun[k - 1])
                            m.add(going[k - 1] >= going[k])
                        hole = m.new_bool_var("")
                        m.add(hole >= begun[k] + going[k] - 1 - day[k])
                        cost.append(gap * hole)
                if w.alone and not teachers:
                    for k in range(len(day)):
                        lonely = m.new_bool_var("")
                        m.add(lonely >= day[k] - (day[k - 1] if k else 0) - (day[k + 1] if k + 1 < len(day) else 0))
                        cost.append(w.alone * lonely)
    # Enough rooms in every period. Of the lessons with more than `size` students, all but those
    # in rooms with more seats than that sit too tight (Lach and Lübbecke, 2012).
    z = _seat(s, m, x, cost, {i: dict(start[i]) for i in fixed}) if together else {}
    for kind in dict.fromkeys(c.kind for c in s.courses) if not together else ():
        rooms = [k for k, r in enumerate(s.rooms) if r.kind == kind]
        its = [i for i, c in enumerate(s.courses) if c.kind == kind]
        sizes = sorted({s.rooms[k].seats for k in rooms})
        for p in range(s.week):
            open_ = [k for k in rooms if p not in s.shut.get(k, ())]
            here = [i for i in its if p in x[i]]
            m.add(sum(x[i][p] for i in here) <= len(open_))
            tight_before: dict[int, object] = {}
            for size, bigger in zip(sizes, [*sizes[1:], None]):
                large = [i for i in here if s.courses[i].students > size]
                if not large:
                    break
                tight = {}
                if w.seat_short:
                    for i in large:
                        tight[i] = m.new_bool_var("")
                        m.add(tight[i] <= x[i][p])
                        if i in tight_before:
                            m.add(tight[i] >= tight_before[i])
                        more = s.courses[i].students - size if bigger is None else min(s.courses[i].students, bigger) - size
                        # A lesson counted here also counts at every larger size it exceeds, so the steps add up.
                        cost.append(w.seat_short * more * tight[i])
                m.add(sum(x[i][p] for i in large) - sum(tight.values()) <= sum(s.rooms[k].seats > size for k in open_))
                tight_before = tight
    m.minimize(sum(cost))
    for i, its in enumerate(start):
        chosen = {p for p, _ in its}
        for p, v in x[i].items() if i not in fixed else ():
            m.add_hint(v, p in chosen)
    placed = {(i, p, k) for i, its in enumerate(start) for p, k in its}
    for key, v in z.items():
        m.add_hint(v, key in placed)
    solver = _solver(seconds, seed, workers)
    code = solver.solve(m)
    if code == cp_model.MODEL_INVALID:
        raise RuntimeError(f"CP-SAT refused the model: {m.validate()}")
    if code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Placed("infeasible" if code == cp_model.INFEASIBLE else "unknown")
    if together:
        at = [start[i] if i in fixed else its for i, its in enumerate(_read(s, solver, z))]
        return Placed("solved", at, code == cp_model.OPTIMAL, solver.best_objective_bound)
    at = _rooms(s, [[p for p, v in its.items() if solver.value(v)] for its in x], max(2.0, seconds * 0.2), seed)
    if at is None:
        return Placed("unknown")
    # The rooms come after the periods here, so this is only the best when they add nothing.
    done = code == cp_model.OPTIMAL and penalty(s, at)["penalty"] <= solver.objective_value + 1e-6
    return Placed("solved", at, done, solver.best_objective_bound)


def in_rooms(s: School) -> LinearModel | None:
    """The hard rules alone, with a yes or no for every subject, period and room:
    another way to write the problem than `_place`, for another engine."""
    seats = [[k for k, r in enumerate(s.rooms) if r.kind == c.kind and (s.weights.seat_short or r.seats >= c.students)] for c in s.courses]
    if sum(map(len, seats)) * s.week > 30_000:
        return None
    m, x = LinearModel(), []
    for i, c in enumerate(s.courses):
        x.append({(p, k): m.var() for k in seats[i] for p in range(s.week) if p not in s.closed.get(i, ()) and p not in s.shut.get(k, ())})
        m.add({v: 1 for v in x[i].values()}, low=c.lessons, high=c.lessons)
        for p in range(s.week):
            m.add({v: 1 for (q, _), v in x[i].items() if q == p}, high=1)
        for d in range(len(s.days) if s.per_day is not None else 0):
            m.add({v: 1 for (p, _), v in x[i].items() if p // s.periods == d}, high=s.per_day)
    for its in [*s.groups(False).values(), *s.groups(True).values()]:
        for p in range(s.week):
            m.add({v: 1 for i in its for (q, _), v in x[i].items() if q == p}, high=1)
    for p in range(s.week):
        for k in range(len(s.rooms)):
            m.add({x[i][p, k]: 1 for i in range(len(s.courses)) if (p, k) in x[i]}, high=1)
    return m


def _seat(s: School, m, x: list[dict], cost: list, fixed: dict[int, dict[int, int]]) -> dict[tuple[int, int, int], object]:
    """A room for every lesson, in the periods `x` allows."""
    z = {}
    room = defaultdict(list)
    taken = {(p, k) for its in fixed.values() for p, k in its.items()}
    for i, c in enumerate(s.courses):
        if i in fixed:
            continue
        rooms = {k: max(0, c.students - r.seats) for k, r in enumerate(s.rooms) if r.kind == c.kind and (r.seats >= c.students or s.weights.seat_short)}
        used = {k: m.new_bool_var("") for k in rooms}
        for p, v in x[i].items():
            mine = []
            for k, short in rooms.items():
                if p not in s.shut.get(k, ()) and (p, k) not in taken:
                    z[i, p, k] = b = m.new_bool_var("")
                    m.add_implication(b, used[k])
                    mine.append(b)
                    room[p, k].append(b)
                    if short:
                        cost.append(s.weights.seat_short * short * b)
            m.add(sum(mine) == v)
        changes = m.new_int_var(0, len(rooms), "")
        m.add(changes >= sum(used.values()) - 1)
        cost.append(s.weights.room_change * changes)
    for bs in room.values():
        m.add_at_most_one(bs)
    return z


def _read(s: School, solver, z: dict) -> list[list[tuple[int, int]]]:
    out: list[list[tuple[int, int]]] = [[] for _ in s.courses]
    for (i, p, k), v in z.items():
        if solver.value(v):
            out[i].append((p, k))
    return out


def _rooms(s: School, periods: list[list[int]], seconds: float, seed: int) -> list[list[tuple[int, int]]] | None:
    from ortools.sat.python import cp_model

    m, cost = cp_model.CpModel(), []
    z = _seat(s, m, [{p: 1 for p in its} for its in periods], cost, {})
    m.minimize(sum(cost))
    solver = _solver(seconds, seed)
    return _read(s, solver, z) if solver.solve(m) in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None


def by_hand(s: School) -> list[list[tuple[int, int]]]:
    """The usual way: the busiest first, each lesson in the first period and room that fit. Some may stay out."""
    load = Counter()
    for c in s.courses:
        for who in [c.teacher, *c.classes]:
            load[who] += c.lessons
    taken: set[tuple[str, int]] = set()
    rooms: set[tuple[int, int]] = set()
    out: list[list[tuple[int, int]]] = [[] for _ in s.courses]
    for i in sorted(range(len(s.courses)), key=lambda i: (-load[s.courses[i].teacher] - max((load[c] for c in s.courses[i].classes), default=0), i)):
        c = s.courses[i]
        for _ in range(c.lessons):
            on = Counter(p // s.periods for p, _ in out[i])
            for p in sorted(range(s.week), key=lambda p: (on[p // s.periods], p % s.periods, p)):
                if p in s.closed.get(i, ()) or any((who, p) in taken for who in [c.teacher, *c.classes]) or s.per_day is not None and on[p // s.periods] >= s.per_day:
                    continue
                fits = [k for k, r in enumerate(s.rooms) if r.kind == c.kind and (p, k) not in rooms and p not in s.shut.get(k, ()) and (r.seats >= c.students or s.weights.seat_short)]
                if fits:
                    k = min(fits, key=lambda k: (max(0, c.students - s.rooms[k].seats), s.rooms[k].seats))
                    out[i].append((p, k))
                    rooms.add((p, k))
                    taken |= {(who, p) for who in [c.teacher, *c.classes]}
                    break
    return out


def penalty(s: School, at: list[list[tuple[int, int]]]) -> dict[str, int]:
    w = s.weights
    out = dict.fromkeys(("class_gaps", "teacher_gaps", "days_short", "room_changes", "lessons_alone", "seats_short"), 0)
    for i, c in enumerate(s.courses):
        out["days_short"] += max(0, c.min_days - len({p // s.periods for p, _ in at[i]}))
        out["room_changes"] += max(0, len({k for _, k in at[i]}) - 1)
        out["seats_short"] += sum(max(0, c.students - s.rooms[k].seats) for _, k in at[i])
    for teachers in (False, True):
        for its in s.groups(teachers).values():
            busy = {p for i in its for p, _ in at[i]}
            for d in range(len(s.days)):
                today = sorted(p for p in busy if p // s.periods == d)
                if today:
                    out["teacher_gaps" if teachers else "class_gaps"] += today[-1] - today[0] + 1 - len(today)
                if not teachers:
                    out["lessons_alone"] += sum(p - 1 not in today and p + 1 not in today for p in today)
    costs = {"class_gaps": w.class_gap, "teacher_gaps": w.teacher_gap, "days_short": w.day_short, "room_changes": w.room_change, "lessons_alone": w.alone, "seats_short": w.seat_short}
    out["penalty"] = sum(out[k] * v for k, v in costs.items())
    return out
