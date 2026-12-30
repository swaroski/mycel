"""Judges a plan for GPU jobs from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from typing import Any

from mycel.core import Check, Problem
from mycel.skills.constraints import broken as over


def _rows(path: str, key: str) -> dict[str, dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return {r[key]: r for r in rows if any(r.values())}


def _number(raw: str | None, empty: float = 0.0) -> float:
    return float(raw.replace(",", "").strip("$£€ ")) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, slot: float, solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6)  # noqa: E731
    jobs, servers = _rows(problem.datasets["jobs"], "job"), _rows(problem.datasets["servers"], "server")
    named = [j["job"] for j in solution["jobs"]]
    broken = [f"{j} has no place" for j in jobs if j not in named] + [f"{j} is not in the file" for j in named if j not in jobs]
    if len(set(named)) != len(named):
        broken.append("a job runs twice")
    broken += [f"there is no server called {r['server']}" for r in solution["jobs"] if r["server"] not in servers]
    checks = [_check("jobs", broken, f"each of the {len(jobs)} jobs runs once", "constraint")]
    if broken:
        return checks

    took = lambda job, kind: _number(jobs[job]["hours"]) / _number(servers[kind].get("speed"), 1.0)  # noqa: E731
    suits = lambda job, kind: _number(servers[kind]["gpus"]) >= _number(jobs[job]["gpus"]) and _number(servers[kind]["memory"]) >= _number(jobs[job]["memory"])  # noqa: E731
    late, unfit, wrong = [], [], []
    # server -> slot -> GPUs in use
    use: dict[tuple[str, int], dict[int, float]] = defaultdict(lambda: defaultdict(float))
    held: dict[str, tuple[tuple[str, int], range]] = {}
    for r in solution["jobs"]:
        name, kind, job = r["job"], r["server"], jobs[r["job"]]
        end = r["start"] + took(name, kind)
        if end > _number(job["deadline"]) + 1e-6 or r["start"] < _number(job.get("earliest")) - 1e-6:
            late.append(f"{name} runs from hour {r['start']:g} to {end:g}")
        if not suits(name, kind):
            unfit.append(f"{kind} is too small for {name}")
        if not near(end, r["end"]) or not near(r["deadline"], _number(job["deadline"])) or r["gpus"] != _number(job["gpus"]):
            wrong.append(f"{name} ends at hour {end:g}, with a deadline at {job['deadline']} and {job['gpus']} GPUs")
        first = r["start"] / slot
        if abs(first - round(first)) > 1e-6:
            wrong.append(f"{name} does not start on a slot")
        held[name] = (kind, r["number"]), range(round(first), round(first) + math.ceil(took(name, kind) / slot - 1e-9))
        for t in held[name][1]:
            use[held[name][0]][t] += _number(job["gpus"])
    checks.append(_check("deadlines", late, "every job starts and ends within its time", "constraint"))
    for (kind, n), slots in use.items():
        if (most := max(slots.values())) > _number(servers[kind]["gpus"]):
            unfit.append(f"{kind} {n} would need {most:g} GPUs at once")
    for kind, s in servers.items():
        numbers = {n for k, n in use if k == kind}
        if len(numbers) > _number(s.get("count"), math.inf) or numbers != set(range(1, len(numbers) + 1)):
            unfit.append(f"the plan uses {len(numbers)} of {kind}, numbered {sorted(numbers)[:5]}")
    checks.append(_check("room", unfit, f"GPUs and memory suffice in every slot on {len(use)} servers", "constraint"))

    said, bill = {(s["server"], s["number"]): s for s in solution["servers"]}, 0.0
    if said.keys() != use.keys() or len(said) != len(solution["servers"]):
        wrong.append("the list of servers differs from the servers that the jobs run on")
    for key in said.keys() & use.keys():
        s, on, kind = said[key], len(use[key]), servers[key[0]]
        cost = on * slot * _number(kind["price"])
        bill += cost
        if not (near(s["hours"], on * slot) and near(s["cost"], cost) and near(s["used"], sum(use[key].values()) / on / _number(kind["gpus"]))):
            wrong.append(f"{key[0]} {key[1]} is on for {on * slot:g} hours and costs {cost:,.2f}")
    t = solution["totals"]
    if not near(bill, t["cost"]) or not near(sum(map(len, use.values())) * slot, t["server_hours"]):
        wrong.append(f"the bill is {bill:,.2f}, not {t['cost']:,.2f}")
    checks.append(_check("bill", wrong, f"the hours and the cost of {len(use)} servers added up again"))
    checks.append(_check("budget", over(problem, {"budget": bill}), f"{bill:,.2f} in all", "constraint"))
    if solution["method"] != "least rent" or late or unfit or wrong:
        return checks

    # Taking out each job in turn and trying every other place for it.
    cheaper, tried = [], 0
    for name, (key, at) in held.items():
        g = _number(jobs[name]["gpus"])
        for u in at:
            use[key][u] -= g
        saved = sum(use[key][u] <= 0 for u in at) * _number(servers[key[0]]["price"])
        for kind, s in servers.items():
            if not suits(name, kind):
                continue
            d, price, room = math.ceil(took(name, kind) / slot - 1e-9), _number(s["price"]), _number(s["gpus"]) - g
            first, last = math.ceil(_number(jobs[name].get("earliest")) / slot - 1e-9), math.floor(_number(jobs[name]["deadline"]) / slot + 1e-9) - d
            mine = [k for k in use if k[0] == kind]
            if len(mine) < _number(s.get("count"), math.inf) and first <= last:
                tried += 1
                if d * price < saved - 1e-6:
                    cheaper.append(f"{name} would be cheaper on a {kind} of its own")
            for k in mine:
                slots = [use[k].get(u, 0.0) for u in range(first, last + d)]
                for i in range(last - first + 1):
                    tried += 1
                    # Counts what each start would add, and stops as soon as it is too much.
                    extra = 0.0
                    for v in slots[i : i + d]:
                        extra += price if v <= 0 else 0.0
                        if v > room or extra >= saved - 1e-6:
                            break
                    else:
                        cheaper.append(f"{name} would be cheaper on {kind} {k[1]} from hour {(first + i) * slot:g}")
        for u in at:
            use[key][u] += g
    checks.append(_check("no cheaper move", cheaper, f"none of {tried:,} other places for a single job is cheaper", "optimality"))
    return checks
