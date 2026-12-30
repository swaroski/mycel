"""Judges a process map from the event log. It imports nothing from the solver, and orders, times and counts every case
again in its own way."""

from __future__ import annotations

import csv
import datetime as dt
import math
import re
from collections import Counter
from typing import Any

import numpy as np

from mycel import compute
from mycel.core import Check, Problem

SMALL, SECONDS = 400, 15  # paths for the second engine


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _second(raw: str) -> float:
    zone = re.search(r"\d\d:\d\d.*?(Z|[+-]\d\d:?\d\d)$", raw)
    text = raw[: len(raw) - len(zone[1])].strip() if zone else raw
    text, _, part = text.replace(",", ".").partition(".")
    at = (dt.datetime.fromisoformat(re.sub(" +", " ", text)) - dt.datetime(1970, 1, 1)).total_seconds() + float("0." + (part or "0"))
    if zone and zone[1] != "Z":
        digits = zone[1][1:].replace(":", "")
        at -= (-1 if zone[1][0] == "-" else 1) * 60 * (60 * int(digits[:2]) + int(digits[2:]))
    return at


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def _pairs(path: tuple) -> set:
    return {(path[i - 1], path[i]) for i in range(1, len(path))}


def _breaks(case: list, r: dict[str, str], dated: set, last: float, still_open: bool) -> tuple[bool, str | None]:
    """Whether the rule is about the case, and how it is broken. A step with only a date may be anywhere in its day."""
    a, b, limit = r["activity"], r.get("other") or None, r.get("hours") or None
    end = lambda s, t: t + 86399 if s in dated else t  # noqa: E731
    ours, others = [t for t, _, s, _ in case if s == a], [t for t, _, s, _ in case if s == b]
    kind = r["rule"].lower()
    if kind == "required":
        return True, f"{a} never happened" if not ours and not still_open else None
    if kind == "never":
        return True, f"{a} happened" if ours else None
    if kind == "once":
        return len(ours) > 0, f"{a} happened {len(ours)} times" if len(ours) > 1 else None
    if kind == "before":
        if not others:
            return False, None
        return True, f"{b} happened without {a}" if not ours else f"{b} happened before {a}" if min(ours) > end(b, min(others)) else None
    if kind == "other_person":
        both = {w for _, _, s, w in case if s == a and w}.intersection(w for _, _, s, w in case if s == b and w)
        return bool(ours and others), f"both by {sorted(both)[0]}" if both else None
    allowed = float(limit.replace(",", "")) * 3600 if limit else math.inf
    for t in ours:
        next_ = min((u for u in others if end(b, u) >= t), default=None)
        if next_ is None:
            if not still_open or last - end(a, t) > allowed:
                return True, f"{a} was not followed by {b}"
        elif next_ - end(a, t) > allowed:
            return True, f"{b} came {(next_ - t) / 3600:.1f} hours after {a}"
    return bool(ours), None


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    near = lambda x, y, by=0.011: (x is None) == (y is None) and (x is None or abs(x - y) <= by)  # noqa: E731
    middle = lambda x: float(np.median(x)) / 3600 if len(x) else None  # noqa: E731
    most = {c.name: c.value for c in problem.limits()}.get("connections", 20)
    first: dict[tuple, int] = {}
    for n, r in enumerate(_rows(problem.datasets["events"])):
        first.setdefault((r["case"], _second(r["time"]), r["activity"], r.get("resource") or None), n)
    everything: dict[str, list] = {}
    for (c, t, s, w), n in sorted(first.items(), key=lambda x: (x[0][1], x[1])):
        everything.setdefault(c, []).append((t, n, s, w))
    timed = {s for _, t, s, _ in first if t % 86400}
    dated = {s for _, _, s, _ in first} - timed if timed else set()
    done = {c: e for c, e in everything.items() if params["ends"] is None or {s for _, _, s, _ in e} & set(params["ends"])}
    path = {c: tuple(s for _, _, s, _ in e) for c, e in done.items()}
    took = {c: e[-1][0] - e[0][0] for c, e in done.items()}
    paths, total, n = Counter(path.values()), sum(took.values()), len(done)

    shown = {(r["from"], r["to"]) for r in solution["connections"] if r["on_map"]}
    whole = sum(k for p, k in paths.items() if _pairs(p) <= shown)
    m = solution["totals"]
    checks = [_check("size of the map", [f"the map has {len(shown)} connections, and the limit is {most:g}"] if len(shown) > most else [], f"{len(shown)} connections, and at most {most:g} are allowed", "constraint")]

    waits: dict[tuple, list] = {}
    for e in done.values():
        for i in range(1, len(e)):
            waits.setdefault((e[i - 1][2], e[i][2]), []).append((e[i][0] - e[i - 1][0], e[i][1], e[i][3], id(e)))
    wrong = [] if sorted(waits) == sorted((r["from"], r["to"]) for r in solution["connections"]) else ["the connections are not those of the log, each once"]
    for r in solution["connections"] if not wrong else ():
        x = waits[r["from"], r["to"]]
        t = np.array([w[0] for w in x])
        mine = (middle(t), t.sum() / 3600, np.clip(t - np.median(t), 0, None).sum() / 3600)
        if (r["times"], r["cases"]) != (len(x), len({w[3] for w in x})) or not all(map(near, (r["median_hours"], r["hours"], r["above_usual_hours"]), mine)) or not near(r["share"], t.sum() / total if total else 0.0, 2e-4):
            wrong.append(f"{r['from']} to {r['to']} happens {len(x):,} times and takes {mine[1]:,.2f} hours, usually {mine[0]:,.2f}")
    workers: dict[str, list] = {}
    for x in waits.values():
        mean = sum(w[0] for w in x) / len(x)
        for w in x:
            if w[2]:
                workers.setdefault(w[2], []).append((w[0], mean))
    if sorted(workers) != sorted(r["resource"] for r in solution["people"]):
        wrong.append("the people are not those of the log, each once")
    else:
        for r in solution["people"]:
            x = workers[r["resource"]]
            mine = (sum(v[0] for v in x) / 3600, sum(v[1] for v in x) / 3600)
            if r["steps"] != len(x) or not near(r["hours"], mine[0]) or not near(r["expected_hours"], mine[1]):
                wrong.append(f"{r['resource']} did {len(x)} steps in {mine[0]:,.2f} hours, and {mine[1]:,.2f} are usual")
    checks.append(_check("times", wrong, f"the time of {sum(map(len, waits.values())):,} steps in {n:,} cases measured again"))

    wrong = [] if sorted(r["activity"] for r in solution["steps"]) == sorted({s for _, _, s, _ in first}) else ["the activities are not those of the log, each once"]
    for r in solution["steps"] if not wrong else ():
        s = r["activity"]
        at = {c: [t for t, _, a, _ in e if a == s] for c, e in done.items() if s in path[c]}
        again = {c for c, t in at.items() if len(t) > 1}
        mine = (sum(map(len, at.values())), len(at), sum(path[c][0] == s for c in at), sum(path[c][-1] == s for c in at), len(again))
        times = (sum(max(at[c]) - min(at[c]) for c in again) / 3600, middle([took[c] for c in again]), middle([took[c] for c in at.keys() - again]))
        if tuple(r[k] for k in ("times", "cases", "first", "last", "repeated_in")) != mine or not all(map(near, (r["loop_hours"], r["case_hours_repeated"], r["case_hours_once"]), times)):
            wrong.append(f"{s} happens {mine[0]:,} times in {mine[1]:,} cases, and more than once in {mine[4]:,}")
    counts = sorted(paths.values(), reverse=True)[:20]
    if [r["cases"] for r in solution["paths"]] != counts or len({r["path"] for r in solution["paths"]}) != len(counts):
        wrong.append(f"the most common paths have {counts[:3]} cases")
    by = {" > ".join(p): p for p in paths}
    for r in solution["paths"]:
        p = by.get(r["path"])
        if p is None or paths[p] != r["cases"] or not near(r["share"], paths[p] / n, 6e-5) or r["on_map"] != (_pairs(p) <= shown) or not near(r["median_hours"], middle([took[c] for c in done if path[c] == p])):
            wrong.append(f"the path {r['path'][:80]} has {paths.get(p, 0) if p else 0} cases")
    checks.append(_check("paths and repeats", wrong, f"{len(paths):,} different paths and what happens more than once counted again"))

    rules, wrong, bad = _rows(problem.datasets["rules"]) if problem.datasets.get("rules") else [], [], set()
    last, listed = max(t for _, t, _, _ in first), []
    for r, told in zip(rules, solution["rules"]):
        results = {c: _breaks(e, r, dated, last, c not in done) for c, e in everything.items()}
        found = {c: why for c, (_, why) in results.items() if why}
        bad |= found.keys()
        if (told["concerns"], told["broken_in"]) != (sum(x for x, _ in results.values()), len(found)):
            wrong.append(f"{told['rule']}: broken in {len(found):,} of {sum(x for x, _ in results.values()):,} cases")
        mine = [(b["case"], b["what"]) for b in solution["breaches"] if b["rule"] == told["rule"]]
        listed += mine
        if len(mine) != min(200, len(found)) or len(dict(mine)) != len(mine) or any(found.get(c) != why for c, why in mine):
            wrong.append(f"{told['rule']}: the cases listed are not {min(200, len(found))} of those that break it")
    if len(rules) != len(solution["rules"]) or len(listed) != len(solution["breaches"]):
        wrong.append(f"there are {len(rules)} rules")
    checks.append(_check("rules", wrong, f"{len(rules)} rules held against {len(everything):,} cases, {len(bad):,} of which break one"))

    mine = {"followed": whole / n, "connections": len(shown), "cases": n, "open_cases": len(everything) - n, "paths": len(paths), "median_hours": middle(list(took.values())), "reworked": sum(k for p, k in paths.items() if len(p) > len(set(p))) / n, "breaking_rules": len(bad)}
    wrong = [f"{k} is {v:,.4f}" for k, v in mine.items() if not near(m[k], v, 0.011 if k == "median_hours" else 6e-5)]
    checks.append(_check("totals", wrong, f"{whole:,} of {n:,} cases run along the map from their first step to their last"))
    if t := solution["test"]:
        order, drawn = sorted(done, key=lambda c: (done[c][0][0], c)), {tuple(a) for a in t["map"]}
        parts = order[: n // 2], order[n // 2 :]
        share = [sum(_pairs(path[c]) <= drawn for c in part) / len(part) for part in parts]
        wrong = [] if len(drawn) <= most and near(t["older_followed"], share[0], 6e-5) and near(t["newer_followed"], share[1], 6e-5) else [f"the map of the older half has {len(drawn)} connections, and follows {share[0]:.2%} and {share[1]:.2%}"]
        checks.append(_check("newer cases", wrong, f"a map drawn from {len(parts[0]):,} older cases tried on {len(parts[1]):,} newer ones", "backtest"))
    checks.append(_better(paths, most, whole, m["proven_optimal"]))
    return checks


def _better(paths: Counter, most: float, whole: int, proven: bool) -> Check:
    """Asks a second engine for the map that leaves out the fewest cases."""
    engine = compute.second("highs", ("scip", "cpsat"))
    unknown = lambda why: Check(name="second engine", kind="cross_solver", passed=None, required=False, detail=why)  # noqa: E731
    if engine is None or len(paths) > SMALL:
        return unknown("no second engine is installed" if engine is None else f"the log has more than {SMALL} different paths")
    m, used = compute.LinearModel(), {}
    for p, k in paths.items():
        lost = m.var(cost=k)
        for a in sorted(_pairs(p)):
            if a not in used:
                used[a] = m.var()
            m.add({lost: 1, used[a]: 1}, low=1)
    m.add({v: 1 for v in used.values()}, high=math.floor(most))
    found = m.solve(engine, SECONDS)
    if found.status != "optimal":
        return unknown(f"{engine} did not finish in {SECONDS} seconds")
    best = sum(paths.values()) - round(found.objective)
    fine = best == whole if proven else best >= whole
    return Check(name="second engine", kind="cross_solver", passed=fine, detail=f"{engine} finds no map that follows more cases" if best <= whole else f"{engine} finds a map that follows {best:,} cases")
