"""Judges a plan of waves from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, empty: float = 0.0) -> float:
    return float(raw.replace(",", "")) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, start: str, settle: int, solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6)  # noqa: E731
    files, limits = problem.datasets, {c.name: c.value for c in problem.limits()}
    systems = {r["system"]: r for r in _rows(files["systems"])}
    links = [r for r in _rows(files["links"]) if r["system"] != r["needs"]]
    days = {r["team"]: _number(r["days_per_week"]) for r in _rows(files["teams"])}
    frozen = [(date.fromisoformat(r["from"][:10]), date.fromisoformat(r["to"][:10])) for r in _rows(files["freezes"])] if "freezes" in files else []
    monday = lambda w: date.fromisoformat(start) + timedelta(weeks=w - 1)  # noqa: E731

    week = {r["system"]: r["week"] for r in solution["systems"]}
    broken = [f"{n} is missing or not in the file" for n in week.keys() ^ systems.keys()]
    if len(week) != len(solution["systems"]) or any(not isinstance(w, int) or w < 1 for w in week.values()):
        broken.append("a system moves twice, or in no real week")
    checks = [_check("systems", broken, f"each of the {len(systems)} systems moves once", "constraint")]
    if broken:
        return checks

    def wrong(at: dict[str, int]) -> list[str]:
        """The rules that a plan breaks."""
        out, weeks = [], sorted(set(at.values()))
        for a, b in zip(weeks, weeks[1:]):
            if b - a < settle:
                out.append(f"the waves of weeks {a} and {b} are less than {settle} weeks apart")
        for w in weeks:
            if any(monday(w) <= last and first <= monday(w) + timedelta(days=6) for first, last in frozen):
                out.append(f"week {w} is in a freeze")
            rows = [systems[n] for n in at if at[n] == w]
            loads = {"risk": sum(_number(r.get("risk"), 1.0) for r in rows), "systems": len(rows), "back_hours": sum(_number(r.get("back_hours")) for r in rows)}
            out += [f"week {w} has {loads[k]:g} of {k}, and the limit is {limits[k]:g}" for k in loads if k in limits and loads[k] > limits[k] + 1e-6]
            work: dict[str, float] = defaultdict(float)
            for n, r in systems.items():
                work[r["team"]] += _number(r["days"]) if at[n] <= w else 0.0
            out += [f"{t} has {x:g} days of work until week {w}, and time for {days.get(t, 0.0) * w:g}" for t, x in work.items() if x > days.get(t, 0.0) * w + 1e-6]
        if "weeks" in limits and weeks[-1] > limits["weeks"]:
            out.append(f"it ends in week {weeks[-1]}")
        for r in links:
            a, b, rule = at[r["system"]], at[r["needs"]], r.get("rule", "").lower()
            if (rule == "first" and b > a) or (rule == "together" and a != b):
                out.append(f"{r['system']} moves in week {a}, and {r['needs']} in week {b}")
        return out

    checks.append(_check("rules", wrong(week), "order, freezes, limits and the days of every team hold in every wave", "constraint"))

    weeks, broken = sorted(set(week.values())), []
    if [w["week"] for w in solution["waves"]] != weeks:
        return [*checks, _check("waves", ["the waves are not those of the systems"], "")]
    for i, w in enumerate(solution["waves"]):
        names = w["systems"].split("; ")
        rows = [systems[n] for n in names if n in systems]
        if sorted(names) != sorted(n for n in week if week[n] == w["week"]) or w["count"] != len(names) or w["wave"] != i + 1 or w["date"] != str(monday(w["week"])):
            broken.append(f"wave {i + 1} is not as the systems say")
        stuck = [r["system"] for r in rows if not r.get("back_hours")]
        if not near(w["risk"], sum(_number(r.get("risk"), 1.0) for r in rows)) or not near(w["back_hours"], sum(_number(r.get("back_hours")) for r in rows)):
            broken.append(f"risk or hours to go back of wave {i + 1} do not add up")
        if w["no_way_back"].split("; ") != (stuck or [""]) or w["back"].split("; ") != ([""] if stuck else names[::-1]) or w["back_until"] != (weeks[i + 1] if i + 1 < len(weeks) else w["week"] + settle):
            broken.append(f"the way back of wave {i + 1} is not the way there in reverse")
        # What is needed first stands first, unless both need each other in a circle.
        for r in links:
            if r.get("rule", "").lower() == "first" and r["system"] in names and r["needs"] in names and names.index(r["needs"]) > names.index(r["system"]):
                seen, todo = set(), [r["needs"]]
                while todo:
                    seen.add(n := todo.pop())
                    todo += [x["needs"] for x in links if x["system"] == n and x["needs"] in names and x["needs"] not in seen and x.get("rule", "").lower() == "first"]
                if r["system"] not in seen:
                    broken.append(f"{r['system']} stands before {r['needs']} in wave {i + 1}")
    broken += [f"{r['system']} has another wave or date" for r in solution["systems"] if r["wave"] != weeks.index(r["week"]) + 1 or r["date"] != str(monday(r["week"]))]
    checks.append(_check("waves", broken, f"{len(weeks)} waves and their ways back put together again"))

    price = lambda at: sum(_number(r.get("cost"), 1.0) * abs(at[r["system"]] - at[r["needs"]]) for r in links)  # noqa: E731
    real = sorted((r["system"], r["needs"], *sorted((week[r["system"]], week[r["needs"]])), _number(r.get("cost"), 1.0)) for r in links if week[r["system"]] != week[r["needs"]])
    said = sorted((b["system"], b["needs"], b["from_week"], b["until_week"], b["cost"] / max(1, b["weeks"])) for b in solution["bridges"])
    broken = [] if len(real) == len(said) and all(a[:4] == b[:4] and near(a[4], b[4]) for a, b in zip(real, said)) and all(b["weeks"] == b["until_week"] - b["from_week"] for b in solution["bridges"]) else ["the list of bridges is not what the weeks of the systems need"]
    t = solution["totals"]
    if not near(price(week), t["bridge_cost"]) or t["bridge_weeks"] != sum(b - a for _, _, a, b, _ in real) or t["weeks"] != weeks[-1]:
        broken.append(f"the bridges cost {price(week):g}, not {t['bridge_cost']:g}")
    checks.append(_check("bridges", broken, f"{len(real)} bridges counted again"))
    if solution["method"] != "least time side by side" or not all(c.passed for c in checks):
        return checks

    best, better, names = price(week), [], list(week)
    tries = [{**week, n: w} for n in names for w in range(1, int(limits.get("weeks", weeks[-1])) + 1) if w != week[n]]
    tries += [{**week, a: week[b], b: week[a]} for i, a in enumerate(names) for b in names[i + 1 :] if week[a] != week[b]]
    for at in tries:
        if price(at) < best - 1e-6 and not wrong(at):
            better.append(f"{' and '.join(n for n in names if at[n] != week[n])} in another week would need less bridging")
    checks.append(_check("no better move", better, f"none of {len(tries):,} other weeks for one system or two needs less bridging", "optimality"))
    return checks
