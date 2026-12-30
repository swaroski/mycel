"""Reads the inputs into one project, schedules it with CP-SAT and simulates it."""

from __future__ import annotations

import datetime as dt
import heapq
import random
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mycel.compute import LinearModel
from mycel.core import NeedsInput, Problem, TooLarge
from mycel.skills import constraints, tables

MAX_TASKS = 500


@dataclass
class Way:
    """One way to do a task: a supplier's offer, or the only one there is."""

    supplier: str
    days: int
    cents: int


@dataclass
class Task:
    name: str
    ways: list[Way]
    after: list[int] = field(default_factory=list)
    needs: dict[str, int] = field(default_factory=dict)
    not_before: int = 0
    spread: tuple[int, int] | None = None  # shortest and longest, in days


@dataclass
class Project:
    tasks: list[Task]
    capacity: dict[str, int]
    day_cents: dict[str, int]
    overhead: int = 0  # cents per day the project runs
    deadline: int | None = None
    budget: int | None = None
    benchmark: bool = False


@dataclass
class Plan:
    status: str  # optimal, feasible, infeasible or unknown
    starts: list[int] = field(default_factory=list)
    ways: list[int] = field(default_factory=list)
    bound: float = 0
    raced: bool = False  # another run may give a different plan of the same length


def _days(raw: str) -> int:
    value = tables.whole(raw)
    if not 0 <= value <= 3650:
        raise ValueError(f"{raw!r} is not between 0 and 3650")
    return value


def _names(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(";") if p.strip()]


def _needs(raw: str) -> dict[str, int]:
    out = {}
    for part in _names(raw):
        name, _, amount = part.partition(":")
        out[name.strip()] = _days(amount.strip() or "1")
    return out


def _cents(raw: str) -> int:
    return round(tables.positive(raw) * 100)


def workday(start: dt.date, number: int, weekends: bool) -> dt.date:
    """The date of working day `number`, counted from 0."""
    if weekends:
        return start + dt.timedelta(number)
    first = start + dt.timedelta((7 - start.weekday()) % 7 if start.weekday() > 4 else 0)
    at = first.weekday() + number
    return first - dt.timedelta(first.weekday()) + dt.timedelta(at // 5 * 7 + at % 5)


def read(problem: Problem, start: dt.date | None, weekends: bool, overhead: float) -> Project:
    files = problem.datasets
    if "rcp" in files:
        if len(files) > 1 or problem.constraints:
            raise NeedsInput("An rcp instance is used on its own, without other files or constraints.")
        return read_rcp(files["rcp"])
    if "tasks" not in files:
        raise NeedsInput("Add a tasks dataset.")
    rows = tables.read(files["tasks"], {"task": tables.text}, {"days": _days, "depends_on": _names, "needs": _needs, "cost": _cents, "min_days": _days, "max_days": _days, "not_before": tables.date})
    if len(rows) > MAX_TASKS:
        raise TooLarge(f"There are {len(rows)} tasks, and this solver takes {MAX_TASKS}.")
    at = {r["task"]: i for i, r in enumerate(rows)}
    resources = tables.read(files["resources"], {"resource": tables.text, "capacity": _days}, {"cost_per_day": _cents}) if "resources" in files else []
    capacity = {r["resource"]: r["capacity"] for r in resources}
    ask = [f"tasks line {r.line}: {r['task']} is there twice." for i, r in enumerate(rows) if at[r["task"]] != i]
    if len(capacity) != len(resources):
        ask.append("resources names one of them twice.")
    offers: dict[str, list[Way]] = {}
    for q in tables.read(files["quotes"], {"task": tables.text, "supplier": tables.text, "amount": _cents, "days": _days}) if "quotes" in files else []:
        if q["task"] not in at:
            ask.append(f"quotes line {q.line}: there is no task called {q['task']}.")
        offers.setdefault(q["task"], []).append(Way(q["supplier"], q["days"], q["amount"]))
    out = []
    for r in rows:
        if r["days"] is None and r["task"] not in offers:
            ask.append(f"tasks line {r.line}: {r['task']} needs days, or a quote.")
        ask += [f"tasks line {r.line}: {r['task']} depends on {d}, which is not a task." for d in r["depends_on"] or [] if d not in at]
        ask += [f"tasks line {r.line}: {r['task']} needs {n}, which resources does not list." for n in r["needs"] or {} if n not in capacity]
        if r["not_before"] and start is None:
            ask.append("Give the start date as a parameter, because tasks has not_before dates.")
        spread = (r["min_days"], r["max_days"])
        if spread != (None, None) and (None in spread or r["days"] is None or not spread[0] <= r["days"] <= spread[1]):
            ask.append(f"tasks line {r.line}: give min_days, days and max_days together, in rising order.")
        first = 0
        while start and r["not_before"] and workday(start, first, weekends) < r["not_before"]:
            first += 1
            if first > 3650:
                raise NeedsInput(f"tasks line {r.line}: not_before is more than ten years after the start.")
        out.append(Task(r["task"], offers.get(r["task"]) or [Way("", r["days"] or 0, r["cost"] or 0)], [at[d] for d in r["depends_on"] or [] if d in at], r["needs"] or {}, first, spread if None not in spread else None))
    if ask:
        raise NeedsInput(list(dict.fromkeys(ask))[:6])
    loop = _loop(out)
    if loop:
        raise NeedsInput(f"These tasks wait for each other, so none can start: {' after '.join(loop)}.")
    limits = constraints.at_most(problem)
    return Project(
        out, capacity, {r["resource"]: r["cost_per_day"] or 0 for r in resources}, round(overhead * 100),
        int(limits["deadline_days"]) if "deadline_days" in limits else None, round(limits["budget"] * 100) if "budget" in limits else None,
    )


def read_rcp(path: str) -> Project:
    try:
        numbers = [int(w) for w in Path(path).read_text("utf-8").split()]
        count, kinds = numbers[:2]
        if not 0 < count <= MAX_TASKS or not 0 <= kinds <= 20:
            raise ValueError("its first line is not a number of tasks and resources")
        names = [f"R{k + 1}" for k in range(kinds)]
        capacity, k = dict(zip(names, numbers[2:])), 2 + kinds
        tasks = [Task(str(i + 1), []) for i in range(count)]
        for i in range(count):
            tasks[i].ways = [Way("", numbers[k], 0)]
            tasks[i].needs = {n: v for n, v in zip(names, numbers[k + 1:]) if v}
            for s in numbers[k + 2 + kinds : k + 2 + kinds + numbers[k + 1 + kinds]]:
                tasks[s - 1].after.append(i)
            k += 2 + kinds + numbers[k + 1 + kinds]
        if k != len(numbers):
            raise ValueError("it has more numbers than its tasks need")
    except (ValueError, IndexError, UnicodeDecodeError) as e:
        raise NeedsInput(f"{Path(path).name} is not an instance in the Patterson format: {e}") from e
    return Project(tasks, capacity, dict.fromkeys(names, 0), benchmark=True)


def _loop(tasks: list[Task]) -> list[str]:
    left = {i: set(t.after) for i, t in enumerate(tasks)}
    while free := [i for i, before in left.items() if not before & left.keys()]:
        for i in free:
            del left[i]
    if not left:
        return []
    path = [min(left)]
    while (step := min(left[path[-1]] & left.keys())) not in path:
        path.append(step)
    return [tasks[i].name for i in [*path[path.index(step):], step]]


def order(tasks: list[Task]) -> list[int]:
    """Every task after those it depends on."""
    done: dict[int, None] = {}
    while len(done) < len(tasks):
        done |= {i: None for i, t in enumerate(tasks) if i not in done and all(a in done for a in t.after)}
    return list(done)


def critical_path(project: Project) -> tuple[int, list[int]]:
    """The finish with endless crews and the quickest offers, and what still follows each task."""
    tasks, ends = project.tasks, [0] * len(project.tasks)
    for i in order(tasks):
        ends[i] = max([tasks[i].not_before, *(ends[a] for a in tasks[i].after)]) + min(w.days for w in tasks[i].ways)
    tail = [0] * len(tasks)
    for i in reversed(order(tasks)):
        for a in tasks[i].after:
            tail[a] = max(tail[a], tail[i] + min(w.days for w in tasks[i].ways))
    return max(ends), tail


def cost(project: Project, starts: list[int], ways: list[int]) -> int:
    total = project.overhead * finish(project, starts, ways)
    for t, w in zip(project.tasks, ways):
        total += t.ways[w].cents + t.ways[w].days * sum(n * project.day_cents[r] for r, n in t.needs.items())
    return total


def finish(project: Project, starts: list[int], ways: list[int]) -> int:
    return max(s + t.ways[w].days for s, t, w in zip(starts, project.tasks, ways))


def by_rule(project: Project, ways: list[int]) -> list[int]:
    """The planner's usual way: whenever a crew is free, start the task with the longest chain behind it."""
    tasks, tail = project.tasks, critical_path(project)[1]
    used: dict[str, dict[int, int]] = {r: {} for r in project.capacity}
    starts: dict[int, int] = {}
    while len(starts) < len(tasks):
        i = min((i for i, t in enumerate(tasks) if i not in starts and all(a in starts for a in t.after)), key=lambda i: (-tail[i] - tasks[i].ways[ways[i]].days, i))
        t, days = tasks[i], tasks[i].ways[ways[i]].days
        s = max([t.not_before, *(starts[a] + tasks[a].ways[ways[a]].days for a in t.after)])
        while any(used[r].get(d, 0) + n > project.capacity[r] for r, n in t.needs.items() for d in range(s, s + days)):
            s += 1
        starts[i] = s
        for r, n in t.needs.items():
            for d in range(s, s + days):
                used[r][d] = used[r].get(d, 0) + n
    return [starts[i] for i in range(len(tasks))]


def schedule(project: Project, cheapest: bool, seconds: float, seed: int, limits: bool = True) -> Plan:
    from ortools.sat.python import cp_model

    tasks, m = project.tasks, cp_model.CpModel()
    horizon = max(t.not_before for t in tasks) + sum(max(w.days for w in t.ways) for t in tasks)
    if limits and project.deadline is not None:
        horizon = min(horizon, project.deadline)
    end = m.new_int_var(0, horizon, "")
    starts, chosen, spans, costs = [], [], [], [project.overhead * end]
    for t in tasks:
        s, e = m.new_int_var(min(t.not_before, horizon), horizon, ""), m.new_int_var(0, horizon, "")
        rate = sum(n * project.day_cents[r] for r, n in t.needs.items())
        if len(t.ways) == 1:
            pick, days = [1], t.ways[0].days
        else:
            pick = [m.new_bool_var("") for _ in t.ways]
            m.add_exactly_one(pick)
            days = m.new_int_var(0, max(w.days for w in t.ways), "")
            m.add(days == sum(p * w.days for p, w in zip(pick, t.ways)))
        costs.append(sum(p * (w.cents + w.days * rate) for p, w in zip(pick, t.ways)))
        starts.append(s)
        chosen.append(pick)
        spans.append((m.new_interval_var(s, days, e, ""), e))
        m.add(e <= end)
    for i, t in enumerate(tasks):
        for a in t.after:
            m.add(spans[a][1] <= starts[i])
    for r, room in project.capacity.items():
        using = [(spans[i][0], t.needs[r]) for i, t in enumerate(tasks) if t.needs.get(r)]
        if using:
            m.add_cumulative([u[0] for u in using], [u[1] for u in using], room)
    total = sum(costs)
    if limits and project.budget is not None:
        m.add(total <= project.budget)
    # The second aim only settles ties of the first.
    most = project.overhead * horizon + sum(max(w.cents + w.days * sum(n * project.day_cents[r] for r, n in t.needs.items()) for w in t.ways) for t in tasks) + 1
    m.minimize(total * (horizon + 1) + end if cheapest else end * most + total)
    if all(len(t.ways) == 1 for t in tasks):
        for s, first in zip(starts, by_rule(project, [0] * len(tasks))):
            m.add_hint(s, first)
    solver = cp_model.CpSolver()
    p = solver.parameters
    p.random_seed, p.num_workers = seed, 8
    # Workers that take turns repeat exactly when they finish. Ones that race are
    # faster and do not, so they only get what the first could not prove.
    quick = min(5.0, seconds / 4)
    for racing in (False, True):
        p.interleave_search, p.max_time_in_seconds = not racing, seconds - quick if racing else quick
        code = solver.solve(m)
        if code in (cp_model.OPTIMAL, cp_model.INFEASIBLE):
            break
        if code == cp_model.FEASIBLE and not racing:
            m.clear_hints()
            for v in [end, *starts, *(b for c in chosen if len(c) > 1 for b in c)]:
                m.add_hint(v, solver.value(v))
    status = {cp_model.OPTIMAL: "optimal", cp_model.FEASIBLE: "feasible", cp_model.INFEASIBLE: "infeasible"}.get(code, "unknown")
    if status in ("infeasible", "unknown"):
        return Plan(status)
    ways = [0 if len(c) == 1 else next(n for n, b in enumerate(c) if solver.value(b)) for c in chosen]
    bound = solver.best_objective_bound / (horizon + 1 if cheapest else most)
    return Plan(status, [solver.value(s) for s in starts], ways, bound, racing)


def by_day(p: Project) -> LinearModel | None:
    """The limits alone, with a yes or no for every task, offer and first day:
    another way to write the problem than `schedule`, for another engine."""
    last = sum(max(w.days for w in t.ways) for t in p.tasks) + max(t.not_before for t in p.tasks)
    last = last if p.deadline is None else min(last, p.deadline)
    if sum(len(t.ways) for t in p.tasks) * last > 30_000:
        return None
    m = LinearModel()
    end = m.var(high=last)
    spent, used, x = {end: p.overhead}, defaultdict(dict), []
    for t in p.tasks:
        mine = {}
        for w, way in enumerate(t.ways):
            for day in range(t.not_before, last - way.days + 1):
                v = m.var()
                mine[v] = (day, day + way.days)
                spent[v] = way.cents + way.days * sum(n * p.day_cents[r] for r, n in t.needs.items())
                for r, n in t.needs.items():
                    for d in range(day, day + way.days):
                        used[r, d][v] = n
        m.add({v: 1 for v in mine}, low=1, high=1)
        m.add({end: 1, **{v: -stop for v, (_, stop) in mine.items()}}, low=0)
        x.append(mine)
    for t, mine in zip(p.tasks, x):
        for a in t.after:
            m.add({**{v: day for v, (day, _) in mine.items()}, **{v: -stop for v, (_, stop) in x[a].items()}}, low=0)
    for (r, _), terms in used.items():
        m.add(terms, high=p.capacity[r])
    if p.budget is not None:
        m.add(spent, high=p.budget)
    return m


def carry_out(project: Project, starts: list[int], ways: list[int], length: list[float]) -> tuple[float, float]:
    """The finish day and the cost in cents when tasks take these lengths. They
    begin in the planned order, as soon as what they wait for is done and their
    crew is free. A crew is paid for as long as it works."""
    tasks = project.tasks
    free, now, ends, running = dict(project.capacity), 0.0, {}, []
    done: set[int] = set()
    waiting = sorted(range(len(tasks)), key=lambda i: (starts[i], i))
    while waiting:
        for i in waiting[:]:
            t = tasks[i]
            if t.not_before <= now and done.issuperset(t.after) and all(free[k] >= n for k, n in t.needs.items()):
                for k, n in t.needs.items():
                    free[k] -= n
                ends[i] = now + length[i]
                heapq.heappush(running, (ends[i], i))
                waiting.remove(i)
        later = [tasks[i].not_before for i in waiting if tasks[i].not_before > now]
        now = min([running[0][0]] * bool(running) + later) if running or later else now
        while running and running[0][0] <= now:
            _, i = heapq.heappop(running)
            done.add(i)
            for k, n in tasks[i].needs.items():
                free[k] += n
    end = max(ends.values())
    work = sum(t.ways[w].cents + d * sum(n * project.day_cents[k] for k, n in t.needs.items()) for t, w, d in zip(tasks, ways, length))
    return end, work + project.overhead * end


def varies(t: Task) -> bool:
    return bool(t.spread) and len(t.ways) == 1


def simulate(project: Project, starts: list[int], ways: list[int], runs: int, seed: int) -> list[tuple[float, float]]:
    """Finish days and costs when lengths vary between the shortest and the longest."""
    r = random.Random(seed)
    return [carry_out(project, starts, ways, [r.triangular(*t.spread, t.ways[w].days) if varies(t) else t.ways[w].days for t, w in zip(project.tasks, ways)]) for _ in range(runs)]


def overruns(project: Project, starts: list[int], ways: list[int]) -> list[dict[str, Any]]:
    """What each task alone would add if it took its longest."""
    planned = [t.ways[w].days for t, w in zip(project.tasks, ways)]
    end, cents = carry_out(project, starts, ways, planned)
    out = []
    for i, t in enumerate(project.tasks):
        if varies(t) and t.spread[1] > planned[i]:
            late, dear = carry_out(project, starts, ways, [*planned[:i], t.spread[1], *planned[i + 1:]])
            out.append({"task": t.name, "extra_days": t.spread[1] - planned[i], "later_finish_days": round(late - end, 4), "extra_cost": round((dear - cents) / 100, 2)})
    return sorted(out, key=lambda x: (-x["extra_cost"], -x["later_finish_days"], x["task"]))
