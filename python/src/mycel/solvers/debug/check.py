"""Judges the comparison of a failed run with good ones from the files. It imports
nothing from the solver."""

from __future__ import annotations

import csv
import heapq
import json
from typing import Any

from mycel.core import Check, Problem

ORDER = {"skipped": 0, "extra": 1, "argument": 2, "error": 3, "result": 4}


def _rows(path: str) -> list[dict[str, Any]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = [{**{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}, "#": reader.line_num} for r in reader]
    return [r for r in rows if any(v for k, v in r.items() if k != "#")]


def _yes(raw: str) -> bool:
    return raw.lower() in ("yes", "true", "1", "ok")


def _plain(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else json.dumps(value, sort_keys=True)


def _arguments(text: str) -> dict[str, str]:
    try:
        raw = json.loads(text) if text else {}
    except ValueError:
        raw = None
    if not isinstance(raw, dict):
        return {"input": _plain(text)}

    def flat(before: str, value: Any) -> dict[str, str]:
        if isinstance(value, dict) and value:
            return {k: v for name, inner in value.items() for k, v in flat(f"{before}.{name}" if before else name, inner).items()}
        return {before: _plain(value)}

    return flat("", raw) if raw else {}


def _far(a: dict[str, Any], b: dict[str, Any]) -> int:
    names = {*a["args"], *b["args"]}
    return round(400 * len([n for n in names if a["args"].get(n) != b["args"].get(n)]) / len(names)) if names else 0


def _least(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> int:
    """The cost of the closest matching, as the shortest way through a grid (Dijkstra)."""
    seen, queue = set(), [(0, 0, 0)]
    while queue:
        cost, i, j = heapq.heappop(queue)
        if (i, j) in seen:
            continue
        seen.add((i, j))
        if i == len(a) and j == len(b):
            return cost
        if i < len(a):
            heapq.heappush(queue, (cost + 1000, i + 1, j))
        if j < len(b):
            heapq.heappush(queue, (cost + 1000, i, j + 1))
        if i < len(a) and j < len(b) and a[i]["tool"] == b[j]["tool"]:
            heapq.heappush(queue, (cost + _far(a[i], b[j]), i + 1, j + 1))
    raise AssertionError("the grid has a way to its end")


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, s: dict[str, Any]) -> list[Check]:
    ended = {r["run"]: _yes(r["passed"]) for r in _rows(problem.datasets["runs"])}
    runs: dict[str, list[dict[str, Any]]] = {}
    for r in _rows(problem.datasets["calls"]):
        runs.setdefault(r["run"], []).append({**r, "args": _arguments(r.get("input", "")), "out": _plain(r.get("output", "")), "ok": _yes(r["ok"])})
    for calls in runs.values():
        if all(c.get("step") for c in calls):
            calls.sort(key=lambda c: float(c["step"].replace(",", "")))
    asked = problem.parameters.get("run") or next((n for n, ok in ended.items() if not ok), "")
    mine, good = runs.get(s["run"], []), [n for n, ok in ended.items() if ok and n in runs]
    broken = [f"{s['run']} is not the failed run that was asked for"] if s["run"] != asked or ended.get(asked, True) else []
    if [g["run"] for g in s["good_runs"]] != good or [(p["step"], p["line"], p["tool"]) for p in s["path"]] != [(i + 1, c["#"], c["tool"]) for i, c in enumerate(mine)]:
        broken.append("the steps or the good runs are not those in the files")
    checks = [_check("runs", broken, f"{len(mine)} steps of {s['run']} and {len(good)} good runs, as in the files", "evidence")]
    if broken:
        return checks

    pairs: dict[str, dict[int, int]] = {}
    for g in s["good_runs"]:
        name, theirs = g["run"], runs[g["run"]]
        place = {c["#"]: j for j, c in enumerate(theirs)}
        lines = [(i, p["matched"][name]) for i, p in enumerate(s["path"]) if name in p["matched"]]
        if any(n not in place or theirs[place[n]]["tool"] != mine[i]["tool"] for i, n in lines) or [place[n] for _, n in lines] != sorted({place[n] for _, n in lines}):
            broken.append(f"steps of {name} are matched with other tools or out of order")
            continue
        pairs[name] = {i: place[n] for i, n in lines}
        cost = 1000 * (len(mine) + len(theirs) - 2 * len(lines)) + sum(_far(mine[i], theirs[j]) for i, j in pairs[name].items())
        if not cost == g["distance"] == _least(mine, theirs) or g["steps"] != len(theirs):
            broken.append(f"the closest matching with {name} costs {_least(mine, theirs)}, not {g['distance']}")
    checks.append(_check("matching", broken, f"no matching with any of the {len(good)} good runs is closer", "optimality"))
    if broken:
        return checks

    # What most good runs agree on and this run does not, from the matched steps.
    real: dict[tuple, tuple] = {}
    for at in range(len(mine) + 1):
        lack: dict[str, set[str]] = {}
        for name in good:
            before = max((j for i, j in pairs[name].items() if i < at), default=-1)
            until = min((j for i, j in pairs[name].items() if i >= at), default=len(runs[name]))
            # A place without partners belongs to the step after the last matched one.
            if at and at - 1 not in pairs[name]:
                continue
            for c in runs[name][before + 1 : until]:
                lack.setdefault(c["tool"], set()).add(name)
        for tool, names in lack.items():
            if len(names) > len(good) / 2:
                real[at + 1, "skipped", tool, ""] = ("", tool, len(names), len(good))
    unused = [[c["tool"] for j, c in enumerate(runs[n]) if j not in pairs[n].values()] for n in good]
    for i, c in enumerate(mine):
        same = [runs[n][pairs[n][i]] for n in good if i in pairs[n]]
        never = len([tools for tools in unused if c["tool"] not in tools])
        if not same and never > len(good) / 2:
            real[i + 1, "extra", c["tool"], ""] = (c["tool"], "", never, len(good))
        if len(same) < 2:
            continue

        def differs(here: str, theirs: list[str]) -> tuple | None:
            top = max(theirs, key=theirs.count)
            return (here, top, theirs.count(top), len(theirs)) if here not in theirs and theirs.count(top) > len(theirs) / 2 else None

        for k in {k for x in [c, *same] for k in x["args"]}:
            theirs = [x["args"].get(k, "") for x in same]
            if odd := differs(c["args"].get(k, ""), theirs):
                real[i + 1, "argument", c["tool"], k] = odd
        if not c["ok"] and all(x["ok"] for x in same):
            real[i + 1, "error", c["tool"], ""] = (c["out"] or "it failed", "it worked", len(same), len(same))
        elif odd := differs(c["out"], [x["out"] for x in same]):
            real[i + 1, "result", c["tool"], ""] = odd
    real = {k: (a[:300], b[:300], n, m) for k, (a, b, n, m) in real.items()}
    said = {(c["step"], c["kind"], c["tool"], c["what"]): (c["here"], c["there"], c["agree"], c["compared"]) for c in s["causes"]}
    broken = [f"{k[1]} at step {k[0]} ({k[2]}) is {'missing' if k not in said else 'not there' if k not in real else 'told wrongly'}" for k in sorted(real.keys() | said.keys()) if real.get(k) != said.get(k)]
    broken += ["a cause is listed twice"] if len(said) != len(s["causes"]) else []
    broken += [f"step {c['step']} is not on line {c['line']}" for c in s["causes"] if c["line"] != (mine[c["step"] - 1]["#"] if c["step"] <= len(mine) else None)]
    if s["left_at"] != min((k[0] for k in real), default=0):
        broken.append(f"the run left the path at step {min((k[0] for k in real), default=0)}")
    checks.append(_check("differences", broken, f"{len(real)} differences found again in the matched steps, and no others"))

    listed, why, source = sorted(said, key=lambda k: (k[0], ORDER[k[1]], k[2], k[3])), {}, {}
    for k in listed:
        step, kind, value = k[0], k[1], said[k][0]
        why[k] = 0
        for e in listed[: listed.index(k)]:
            if e[0] == step:
                ok = e[1] == "argument" and kind in ("error", "result")
            elif kind == "argument":
                ok = len(value) > 2 and (value in mine[e[0] - 1]["out"] if e[1] in ("error", "result") else e[1] == "argument" and said[e][0] == value)
            else:
                ok = kind in ("extra", "skipped") and e[1] in ("error", "result", "extra") and e[0] + 1 == step
            if ok:
                why[k], source[k] = e[0], e
                break
    leads = dict.fromkeys(listed, 0)
    for k in source:
        while k in source:
            k = source[k]
        leads[k] += 1
    rank = sorted(listed, key=lambda k: (why[k] > 0, -said[k][2] / said[k][3], k[0], ORDER[k[1]], k[2], k[3]))
    broken = [f"cause {c['rank']} stands in the wrong place, or is explained by another step" for i, (c, k) in enumerate(zip(s["causes"], rank)) if (c["step"], c["kind"], c["tool"], c["what"]) != k or c["rank"] != i + 1 or c["because_of"] != why[k] or c["leads_to"] != leads[k]]
    checks.append(_check("ranking", broken, "the order of the causes, and which explains which, worked out again"))
    return checks
