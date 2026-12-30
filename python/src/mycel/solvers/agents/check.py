"""Judges a review of agents' calls from the input files. It shares no code
with the solver, and looks for each problem in a way of its own."""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from fractions import Fraction
from math import factorial
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, Any]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = [{**{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}, "#": reader.line_num} for r in reader]
    return [r for r in rows if any(v for k, v in r.items() if k != "#")]


def _yes(raw: str) -> bool:
    return raw.lower() in ("yes", "true", "1", "ok")


def _ways(n: int, k: int) -> int:
    return factorial(n) // factorial(k) // factorial(n - k)


def check(problem: Problem, repeats: int, s: dict[str, Any]) -> list[Check]:
    files, checks = problem.datasets, []

    def say(name: str, broken: list[str], fine: str, kind: str = "independent") -> None:
        checks.append(Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + (f" and {len(broken) - 3} more" if len(broken) > 3 else "") if broken else fine))

    calls = _rows(files["calls"])
    numbered = defaultdict(lambda: True)
    for c in calls:
        numbered[c["run"]] &= c.get("step", "") != ""
    # One long list, sorted by run. The place in the file breaks ties.
    first = {}
    for c in calls:
        first.setdefault(c["run"], len(first))
    calls.sort(key=lambda c: (first[c["run"]], int(c["step"].replace(",", "")) if numbered[c["run"]] else 0, c["#"]))
    look = [(c["run"], c["tool"], c.get("input", ""), c.get("output", ""), _yes(c["ok"])) for c in calls]
    real: Counter = Counter()
    # A streak starts where the call before differs, and its end is found by counting on.
    starts = [i for i in range(len(look)) if i == 0 or look[i] != look[i - 1]] + [len(look)]
    idle = 0
    for i, j in zip(starts, starts[1:]):
        run, tool, *_, ok = look[i]
        if ok and j - i >= repeats:
            real[run, "going_in_circles", tool, j - i] += 1
            idle += j - i - 1
        if not ok and j - i >= 2:
            real[run, "same_error_again", tool, j - i] += 1
            idle += j - i - 1
    last = {c["run"]: c for c in calls}
    for run, c in last.items():
        if not _yes(c["ok"]):
            real[run, "ended_on_an_error", c["tool"], 1] += 1
    if "tools" in files:
        needs = {t["tool"]: {a.strip() for a in t.get("arguments", "").split(";")} - {""} for t in _rows(files["tools"])}
        real += Counter({(run, "unknown_tool", tool, n): 1 for (run, tool), n in Counter((c["run"], c["tool"]) for c in calls).items() if tool not in needs})
        for c in calls:
            if needs.get(c["tool"]):
                try:
                    given = json.loads(c.get("input") or "null")
                except ValueError:
                    given = None
                if not isinstance(given, dict) or needs[c["tool"]] - given.keys():
                    real[c["run"], "missing_argument", c["tool"], 1] += 1
    if "expected" in files:
        did = {(c["run"], c["tool"]) for c in calls}
        real += Counter({(e["run"], "expected_tool_not_used", e["tool"], 0): 1 for e in _rows(files["expected"]) if (e["run"], e["tool"]) not in did})
    said = Counter((p["run"], p["problem"], p["tool"], p["calls"]) for p in s["problems"])
    say("problems", [f"{k[0]}: {k[1]} ({k[2]}) is {'missing' if k in real - said else 'not there'}" for k in [*(real - said), *(said - real)]], f"searched all {len(calls)} calls again and found the same {sum(real.values())} problems")

    at = {c["#"]: c for c in calls}
    wrong = [f"{p['run']}: line {n} is another call" for p in s["problems"] for n in p["lines"] if n not in at or (at[n]["run"], at[n]["tool"]) != (p["run"], p["tool"])]
    say("evidence", wrong, "every line named belongs to the run and the tool it is named for", "evidence")

    tools = Counter(c["tool"] for c in calls)
    bad = Counter(c["tool"] for c in calls if not _yes(c["ok"]))
    off = [t["tool"] for t in s["tools"] if (t["calls"], t["failed"]) != (tools[t["tool"]], bad[t["tool"]])]
    unknown = sum(n for t, n in tools.items() if "tools" in files and t not in needs)
    if len(s["tools"]) != len(tools):
        off.append("the list of tools")
    # A repeated call to an unknown tool is idle once.
    if not max(idle, unknown) <= len(s["wasted_lines"]) <= idle + unknown:
        off.append("the calls that brought nothing")
    say("counts", off, f"{len(tools)} tools counted again")

    if "runs" in files:
        ended = {r["run"]: _yes(r["passed"]) for r in _rows(files["runs"])}
        seen = {c["run"] for c in calls} | ({e["run"] for e in _rows(files["expected"])} if "expected" in files else set())
        failed, passed = ({r for r, ok in ended.items() if ok is want and r in seen} for want in (False, True))
        having = defaultdict(set)
        for run, sign, _, _ in real:
            having[sign].add(run)
        wrong, exact = [], []
        for r in s["signs"]:
            a, b, m, n = len(having[r["sign"]] & failed), len(having[r["sign"]] & passed), len(failed), len(passed)
            share = {i: Fraction(_ways(m, i) * _ways(n, a + b - i), _ways(m + n, a + b)) for i in range(a + b + 1) if i <= m and a + b - i <= n}
            p = sum(v for v in share.values() if v <= share[a])
            exact.append(p)
            if (a, m, b, n) != (r["failed_with"], r["failed_runs"], r["passed_with"], r["passed_runs"]) or abs(float(p) - r["p"]) > 1e-9:
                wrong.append(r["sign"])
        for i, r in enumerate(s["signs"]):
            fair = min(Fraction(1), max((p * (len(exact) - k) for k, p in enumerate(sorted(exact)[: i + 1])), default=Fraction(0)))
            if abs(float(fair) - r["p_adjusted"]) > 1e-9:
                wrong.append(f"{r['sign']} after the correction")
        say("chance", wrong, f"{len(s['signs'])} chance figures computed again in fractions")
    return checks
