"""Judges a plan from the input files. It imports nothing from `model`, reads
the files itself and walks through the project day by day."""

from __future__ import annotations

import csv
import datetime as dt
from collections import Counter
from decimal import Decimal
from functools import lru_cache
from typing import Any

from mycel.core import Check, Problem


def _csv(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _amount(raw: str | None) -> Decimal:
    return Decimal(raw.replace(",", "").strip("$£€ ")) if raw else Decimal(0)


def _list(raw: str | None) -> list[str]:
    return [p.strip() for p in (raw or "").split(";") if p.strip()]


def _check(name: str, broken: list[str], fine: str, kind: str = "constraint") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _longest(after: dict[str, list[str]], days: dict[str, int], first: dict[str, int]) -> int:
    """The end of the longest chain, found from each task backwards."""
    ends: dict[str, int] = {}
    stack = list(after)
    while stack:
        t = stack[-1]
        wait = [a for a in after[t] if a not in ends]
        if t in ends or not wait:
            ends[t] = max([first.get(t, 0), *(ends[a] for a in after[t])]) + days[t]
            stack.pop()
        else:
            stack += wait
    return max(ends.values())


def _core(rows: list[dict[str, Any]], after: dict[str, list[str]], days: dict[str, int], needs: dict[str, dict[str, int]], room: dict[str, int], chain: int, said: int) -> list[Check]:
    """What a benchmark instance and a real project have in common."""
    seen = Counter(r["task"] for r in rows)
    broken = [f"{t} is not planned" for t in after if t not in seen] + [f"{t} is planned {n} times" for t, n in seen.items() if n > 1] + [f"{t} is not a task" for t in seen if t not in after]
    checks = [_check("every_task", broken, f"all {len(after)} tasks are planned once")]
    if broken:
        return checks
    begin = {r["task"]: r["first_day"] for r in rows}
    stop = {r["task"]: r["first_day"] + days[r["task"]] - 1 for r in rows}  # the last day it runs
    broken = [f"{t} is planned for {r['days']} days and takes {days[t]}" for r in rows for t in [r["task"]] if r["days"] != days[t] or r["last_day"] != max(stop[t], begin[t]) or begin[t] < 1]
    checks.append(_check("lengths", broken, "every task gets the days it takes"))
    broken = [f"{t} starts on day {begin[t]}, before {a} ends on day {stop[a]}" for t, before in after.items() for a in before if begin[t] <= stop[a]]
    checks.append(_check("order", broken, "no task starts before the ones it depends on have ended"))
    broken, end = [], max(stop.values())
    for day in range(1, end + 1):
        used = Counter()
        for t in after:
            if begin[t] <= day <= stop[t]:
                used.update(needs[t])
        broken += [f"day {day} uses {n} of {r}, and there are {room[r]}" for r, n in used.items() if n > room[r]]
    checks.append(_check("resources", broken, "no crew or machine is used beyond its number on any day"))
    checks.append(_check("finish", [] if end == said and end >= chain else [f"the last task ends on day {end}, and the plan says {said}"], f"the last task ends on day {end}; the longest chain alone takes {chain}", "independent"))
    return checks


def check_plan(problem: Problem, start: dt.date | None, weekends: bool, overhead: float, solution: dict[str, Any]) -> list[Check]:
    files, rows, said = problem.datasets, solution["tasks"], solution["totals"]
    tasks = {r["task"]: r for r in _csv(files["tasks"])}
    room = {r["resource"]: r for r in _csv(files["resources"])} if "resources" in files else {}
    offers: dict[str, dict[str, list[dict[str, str]]]] = {}
    for q in _csv(files["quotes"]) if "quotes" in files else []:
        offers.setdefault(q["task"], {}).setdefault(q["supplier"], []).append(q)
    needs = {t: {p.partition(":")[0].strip(): int(_amount(p.partition(":")[2].strip() or "1")) for p in _list(r.get("needs"))} for t, r in tasks.items()}
    after = {t: _list(r.get("depends_on")) for t, r in tasks.items()}

    @lru_cache(maxsize=None)
    def date_of(day: int) -> dt.date:
        """Walks the calendar one day at a time."""
        at = start
        while not weekends and at.weekday() > 4:
            at += dt.timedelta(1)
        for _ in range(day - 1):
            at += dt.timedelta(1)
            while not weekends and at.weekday() > 4:
                at += dt.timedelta(1)
        return at

    days, spent, wrong = {}, Decimal(0), []
    chosen = {r["task"]: r for r in rows if r["task"] in tasks}
    for t, r in tasks.items():
        row = chosen.get(t, {})
        if t in offers:
            fits = [q for q in offers[t].get(row.get("supplier", ""), []) if int(_amount(q["days"])) == row["days"] and _amount(q["amount"]) == Decimal(str(row["amount"]))]
            if not fits:
                wrong.append(f"no offer for {t} matches the supplier, days and amount in the plan")
                days[t] = row.get("days", 0)
                continue
            days[t], amount = int(_amount(fits[0]["days"])), _amount(fits[0]["amount"])
        else:
            days[t], amount = int(_amount(r["days"])), _amount(r.get("cost"))
            if row and Decimal(str(row["amount"])) != amount.quantize(Decimal("0.01")):
                wrong.append(f"{t} costs {amount}, and the plan says {row['amount']}")
        spent += amount + days[t] * sum(n * _amount(room[k].get("cost_per_day")) for k, n in needs[t].items())
    quickest = {t: min(int(_amount(q["days"])) for qs in offers[t].values() for q in qs) if t in offers else days[t] for t in tasks}
    first = {}
    if start:
        for t, r in tasks.items():
            if r.get("not_before"):
                first[t] = next(d for d in range(1, 4000) if date_of(d) >= dt.date.fromisoformat(r["not_before"][:10])) - 1
    checks = _core(rows, after, days, needs, {k: int(_amount(r["capacity"])) for k, r in room.items()}, _longest(after, quickest, first), said["finish_days"])
    if len(checks) == 1:
        return checks
    if start:
        broken = [f"{r['task']} starts on {r['starts']}, before {tasks[r['task']]['not_before']}" for r in rows if tasks[r["task"]].get("not_before") and r["starts"] < tasks[r["task"]]["not_before"][:10]]
        broken += [f"day {r['first_day']} is {date_of(r['first_day'])}, not {r['starts']}" for r in rows if r["starts"] != date_of(r["first_day"]).isoformat() or r["ends"] != date_of(r["last_day"]).isoformat()]
        checks.append(_check("dates", broken, "every date was counted out on the calendar"))
    spent += Decimal(str(overhead)) * said["finish_days"]
    if abs(spent - Decimal(str(said["cost"]))) > Decimal("0.01") * len(tasks):
        wrong.append(f"the tasks add up to {spent:.2f}, and the plan says {said['cost']}")
    checks.append(_check("cost", wrong, f"recomputed a cost of {spent:,.2f}, one offer per task", "independent"))
    for limit in problem.limits():
        value = said["finish_days"] if limit.name == "deadline_days" else float(spent)
        checks.append(_check(limit.name, [] if value <= limit.value + 1e-6 else [f"{value:g} is over {limit.value:g}"], f"{value:,.10g} is within {limit.value:,.10g}"))
    checks.append(_check("can_slip", _slips(rows, after, days, needs, room, said["finish_days"]), "each task was moved as far as the plan says it can, and one day further", "independent"))
    if "simulated" in solution:
        rates = {t: float(sum(n * _amount(room[k].get("cost_per_day")) for k, n in needs[t].items())) for t in tasks}
        loose = {t: (int(_amount(r["min_days"])), int(_amount(r["max_days"]))) for t, r in tasks.items() if t not in offers and r.get("max_days")}
        checks.append(_check("overruns", _overruns(solution, days, loose, rates, overhead, float(spent)), f"what {len(solution['overruns'])} tasks add at their longest was priced again, and no simulated cost lies outside of what is possible", "independent"))
    return checks


def _overruns(solution: dict[str, Any], days: dict[str, int], loose: dict[str, tuple[int, int]], rates: dict[str, float], overhead: float, spent: float) -> list[str]:
    wrong = []
    longer = {t: high - days[t] for t, (_, high) in loose.items() if high > days[t]}
    if {o["task"]: o["extra_days"] for o in solution["overruns"]} != longer:
        wrong.append("the tasks that can take longer are not as told")
    for o in solution["overruns"]:
        due = o["extra_days"] * rates.get(o["task"], 0.0) + overhead * o["later_finish_days"]
        if abs(due - o["extra_cost"]) > 0.02 + overhead * 1e-4:
            wrong.append(f"{o['task']} adds {due:,.2f} at its longest, not {o['extra_cost']:,.2f}")
        if o["later_finish_days"] > sum(longer.values()):
            wrong.append(f"{o['task']} moves the finish by more days than all tasks together can")
    # Work alone, and the day costs of the whole project for as long as every task end to end.
    work = spent - overhead * solution["totals"]["finish_days"]
    low = work - sum((days[t] - least) * rates[t] for t, (least, _) in loose.items())
    waits = max(r["last_day"] for r in solution["tasks"])
    high = work + sum(n * rates[t] for t, n in longer.items()) + overhead * (waits + sum(days.values()) + sum(longer.values()))
    costs = [r["cost"] for r in solution["simulated"]]
    if costs != sorted(costs) or any(not low - 0.01 <= c <= high + 0.01 for c in costs):
        wrong.append(f"a simulated cost lies outside of {low:,.2f} to {high:,.2f}")
    return wrong


def _slips(rows: list, after: dict, days: dict, needs: dict, room: dict, end: int) -> list[str]:
    begin = {r["task"]: r["first_day"] for r in rows}
    use = {k: Counter() for k in room}
    for t, first in begin.items():
        for k, n in needs[t].items():
            for d in range(first, first + days[t]):
                use[k][d] += n

    def fits(t: str, by: int) -> bool:
        first = begin[t] + by
        if first + days[t] - 1 > end or any(t in before and begin[later] < first + days[t] for later, before in after.items()):
            return False
        mine = range(begin[t], begin[t] + days[t])
        return all(use[k][d] - (n if d in mine else 0) + n <= int(_amount(room[k]["capacity"])) for k, n in needs[t].items() for d in range(first, first + days[t]))

    return [f"{r['task']} cannot slip {r['can_slip_days']} days, or can slip further" for r in rows if not all(fits(r["task"], b) for b in range(r["can_slip_days"] + 1)) or fits(r["task"], r["can_slip_days"] + 1)]


def check_instance(path: str, solution: dict[str, Any]) -> list[Check]:
    lines = [[int(w) for w in line.split()] for line in open(path, encoding="utf-8") if line.strip()]
    numbers = iter([n for line in lines for n in line])
    count, kinds = next(numbers), next(numbers)
    room = {f"R{k}": next(numbers) for k in range(1, kinds + 1)}
    after, days, needs = {str(t): [] for t in range(1, count + 1)}, {}, {}
    for t in list(after):
        days[t] = next(numbers)
        needs[t] = {f"R{k}": next(numbers) for k in range(1, kinds + 1)}
        for _ in range(next(numbers)):
            after[str(next(numbers))].append(t)
    return _core(solution["tasks"], after, days, needs, room, _longest(after, days, {}), solution["totals"]["finish_days"])
