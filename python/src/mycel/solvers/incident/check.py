"""Judges a diagnosis from the files. It imports nothing from the solver and
works the scores out by itself."""

from __future__ import annotations

import csv
import datetime as dt
import math
import re
import statistics
from collections import defaultdict
from typing import Any

from mycel.core import Check, Problem

_DEMAND = ("load", "workload", "request", "requests", "rps", "qps", "throughput", "traffic")
_CRASH = ("traceback (most recent", "exception", "panic:", "segfault", "out of memory", "stack trace", "stacktrace", "unhandled", "uncaught")
_SHOWN = 10  # as many as an answer lists
_CALLS = ("rpc error", "connection refused", "connection timed out", "connection reset", "connect timed out", "connect reset", "econnrefused", "upstream", "status code", "deadline exceeded")


def _rows(path: str):
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
            if any(row.values()):
                yield row


def _seconds(raw: str) -> float:
    try:
        return float(raw)
    except ValueError:
        at = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return (at if at.tzinfo else at.replace(tzinfo=dt.timezone.utc)).timestamp()


def _number(raw: str) -> float:
    raw = raw.strip("$£€ ").replace(",", "")
    return -float(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else float(raw)


def _demand(metric: str) -> bool:
    word, *rest = re.split(r"\W", metric.lower(), maxsplit=1)[0].removeprefix("http_").split("_")
    return word in _DEMAND and (not rest or (rest[0] in ("per", "rate", "count", "total", "in") and "load" not in word))


def _shape(message: str) -> str:
    return "".join("#" if any(c.isdigit() for c in part) else part for part in re.split(r"(\s+)", message))[:160]


def _own_time(rows: list[dict[str, str]], start: float) -> dict[tuple[str, str], tuple[list[float], list[float]]]:
    """How long each kind of span ran while none of its calls did: a sweep over
    the moments at which a call begins or ends."""
    times = [_seconds(r["time"]) for r in rows]
    whole = all(t.is_integer() for t in times)
    inside = defaultdict(list)
    for t, r in zip(times, rows):
        if r.get("parent"):
            inside[r["parent"]].append((t * 1000, _number(r["duration"])))
    out: dict[tuple[str, str], tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
    for t, r in zip(times, rows):
        begins, ms = t * 1000, _number(r["duration"])
        if whole:
            free = max(0.0, ms - sum(d for _, d in inside[r["span"]]))
        else:
            clip = lambda x: min(max(x, begins), begins + ms)  # noqa: E731
            events = sorted([(clip(a), 1) for a, _ in inside[r["span"]]] + [(clip(a + d), -1) for a, d in inside[r["span"]]] + [(begins, 0), (begins + ms, 0)])
            free, busy, last = 0.0, 0, begins
            for at, step in events:
                free += (at - last) * (busy == 0)
                busy, last = busy + step, at
        out[r["service"], r["operation"]][t >= start].append(free)
    return out


def _crash_weight(text: str, before: int, after: int) -> float:
    low = text.lower()
    crash = any(w in low for w in _CRASH) or re.search(r"\bfatal\b", low) or re.search(r"\n\s+at \S+\(", low)
    grown = math.log((1 + after) / (1 + before))
    if after < 2 or grown <= 1 or not crash:
        return 0.0
    return grown * (1 if any(w in low for w in _CALLS) else 2)


def _is_failure(raw: str) -> bool:
    raw = raw.upper().replace("STATUS_CODE_", "")
    if raw.replace(".", "", 1).isdigit():
        return 0 < int(float(raw)) < 100 or int(float(raw)) >= 400
    return raw in ("ERROR", "FAILED", "FAILURE") or raw.startswith("-")


def _failures(path: str, start: float, known: set[str]) -> dict[tuple[str, str], tuple[str, list[int]]]:
    """Kinds of calls that fail more since the start: who answers them, and failures and calls before and after."""
    rows = list(_rows(path))
    known = known | {r["service"] for r in rows}
    came_up, answered = set(), defaultdict(list)
    for r in rows:
        if r.get("parent"):
            answered[r["parent"]].append(r["service"])
            if _is_failure(r.get("status", "")):
                came_up.add(r["parent"])
    kinds, who = defaultdict(lambda: [0, 0, 0, 0]), defaultdict(list)
    for r in rows:
        kind, side = (r["service"], r["operation"]), 2 if _seconds(r["time"]) >= start else 0
        kinds[kind][side + 1] += 1
        if _is_failure(r.get("status", "")) and r["span"] not in came_up:
            kinds[kind][side] += 1
        who[kind] += [s for s in answered.get(r["span"], []) if s != r["service"]]
    out = {}
    for (service, operation), n in kinds.items():
        if n[1] < 5 or n[2] < 5 or (1 + n[2]) / (1 + n[0] * n[3] / n[1]) <= math.e:
            continue
        letters = "".join(c for c in operation.lower() if c.isascii() and c.isalnum())
        told = [(-len(p), p, k) for k in known if k != service and len(p := "".join(c for c in k.lower() if c.isascii() and c.isalnum())) > 3 and p in letters]
        seen = who[service, operation]
        name = min(set(seen), key=lambda s: (-seen.count(s), s)) if seen else min(told)[2] if told else service
        out[service, operation] = name, n
    return out


def _tenths(values: list[float]) -> tuple[float, float]:
    cuts = statistics.quantiles(values, n=10, method="inclusive")
    return cuts[0], cuts[-1]


def _change(before: list[float], after: list[float]) -> tuple[float, float, float] | None:
    if min(len(before), len(after)) < 5:
        return None
    a, b = statistics.median(before), statistics.median(after)
    low, high = _tenths(before)
    usual = max(high - low, abs(a) / 20)
    return a, b, usual if usual else max(abs(b) / 20, 1e-9)


def _check(name: str, broken: list[str], fine: str, kind: str = "independent", required: bool = True) -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine, required=required)


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    start, near = solution["started"], lambda a, b: math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
    series: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for r in _rows(problem.datasets["metrics"]):
        series[r["service"], r["metric"]].append((_seconds(r["time"]), _number(r["value"])))
    times = [t for points in series.values() for t, _ in points]
    wrong = [] if min(times) < start <= max(times) else ["the start lies outside the measurements"]
    given = problem.parameters.get("started")
    if given and not near(_seconds(str(given)), start):
        wrong.append(f"the start given was {given}")
    checks = [_check("start", wrong, "the start lies inside the measurements" + (" and is the one given" if given else ""), "constraint")]

    changes, scores = {}, defaultdict(float)
    for (service, metric), points in series.items():
        scores[service] += 0.0
        change = _change([v for t, v in points if t < start], [v for t, v in points if t >= start])
        if change:
            changes[service, metric] = change
            if not _demand(metric):
                scores[service] += math.log(1 + abs(change[1] - change[0]) / change[2])
    counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    if "logs" in problem.datasets:
        for r in _rows(problem.datasets["logs"]):
            counts[r["service"], _shape(r["message"])][_seconds(r["time"]) >= start] += 1
    crash: dict[str, float] = defaultdict(float)
    for (service, text), (before, after) in counts.items():
        if weight := _crash_weight(text, before, after):
            crash[service] = max(crash[service], weight)
    for service, weight in crash.items():
        scores[service] += weight
    failures = _failures(problem.datasets["traces"], start, set(scores) | {s for s, _ in counts}) if "traces" in problem.datasets else {}
    extra: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for name, (b, b_of, a, a_of) in failures.values():
        extra[name][0] += a
        extra[name][1] += b * a_of / b_of
    more = sum(a - b for a, b in extra.values())
    for name, (a, b) in extra.items():
        scores[name] += 2 * math.log((1 + a) / (1 + b)) * (a - b) / more
    alone = dict(scores)
    if "calls" in problem.datasets:
        called = defaultdict(set)
        for r in _rows(problem.datasets["calls"]):
            called[r["caller"]].add(r["callee"])
        for service in scores:
            scores[service] -= max((alone.get(c, 0.0) for c in called[service] - {service}), default=0.0) / 4

    broken, shown = [], 0
    for s in solution["suspects"]:
        for x in s["signals"]:
            shown += 1
            true = changes.get((s["service"], x["metric"]))
            if not true or not all(near(a, b) for a, b in zip(true, (x["before"], x["after"], x["usual_range"]))):
                broken.append(f"{x['metric']} of {s['service']} is not as told")
    checks.append(_check("signals", broken, f"{shown} signals measured again before and after the start"))
    named = [(s["service"], p) for s in solution["suspects"] for p in s.get("code", [])]
    traced: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    if named:
        wanted = defaultdict(set)
        for service, p in named:
            wanted[service].add(p["text"])
        for r in _rows(problem.datasets["logs"]) if "logs" in problem.datasets else ():
            for text in wanted.get(r["service"], ()):
                if text in r["message"]:
                    traced[r["service"], text][_seconds(r["time"]) >= start] += 1
    lost = [f"line {p['line']} of {p['file']} is not in the traces of {service} as told" for service, p in named if traced[service, p["text"]][1] < p["after"] or traced[service, p["text"]][0] < p["before"] or p["after"] < 2 or p["file"] not in p["text"] or not re.search(rf"\b{p['line']}\b", p["text"])]
    said = [(s["service"], s["crash"]["text"], s["crash"]["before"], s["crash"]["after"]) for s in solution["suspects"] if s["crash"]] + [(x["service"], x["text"], 0, x["count"]) for x in solution["new_lines"]]
    broken = [f"a line of {service} was counted wrongly" for service, text, before, after in said if counts.get((service, text)) != [before, after]] + lost
    if "logs" in problem.datasets:
        checks.append(_check("log lines", broken, f"{len(said)} kinds of line counted again" + (f", and {len(named)} line{'s' if len(named) != 1 else ''} of code looked up in the stack traces" if named else ""), "evidence"))
    elif said or named:
        checks.append(_check("log lines", ["there is no log to take these lines from"], "", "evidence"))

    if "traces" in problem.datasets or any(s.get("failing") for s in solution["suspects"]):
        broken = []
        for s in solution["suspects"]:
            f = s.get("failing")
            true = failures.get((f["caller"], f["operation"])) if f else None
            if bool(f) != (s["service"] in extra) or f and true != (s["service"], [f["before"], f["before_of"], f["after"], f["after_of"]]):
                broken.append(f"the failed calls to {s['service']} were counted wrongly")
        checks.append(_check("failed calls", broken, f"{len(failures)} kinds of call fail more often since the start, counted again", "evidence"))

    steps = solution.get("slow_steps") or []
    lengths = [r for r in _rows(problem.datasets["traces"]) if r.get("duration")] if "traces" in problem.datasets else []
    if steps or lengths:
        true = _own_time(lengths, start)
        total = sum(sum(after) for _, after in true.values())
        broken = []
        for s in steps:
            before, after = true.get((s["service"], s["operation"]), ([], []))
            told = (s["calls_before"], s["calls_after"], s["own_ms_after"], s["share"], s["own_ms_before"] or 0.0)
            found = (len(before), len(after), sum(after) / max(1, len(after)), sum(after) / (total or 1.0), sum(before) / max(1, len(before)))
            if not all(math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-3) for a, b in zip(told, found)):
                broken.append(f"the time of {s['operation']} in {s['service']} is not as told")
        most = max((sum(after) for _, after in true.values() if after), default=0.0)
        if most and (not steps or steps[0]["share"] * total < most * (1 - 1e-6) - 1e-3):
            broken.append("another step takes more time than the one named first")
        checks.append(_check("slow steps", broken, f"the own time of {len(true)} kinds of step added up again", "evidence"))

    right = sorted(scores, key=lambda s: (-scores[s], s))
    broken = [f"{s['service']} scores {scores.get(s['service'], 0):.3f}, not {s['score']}" for s in solution["suspects"] if abs(scores.get(s["service"], -1e9) - s["score"]) > 1e-3]
    if solution["services"] != len(right) or len({s["service"] for s in solution["suspects"]}) != min(len(right), _SHOWN):
        broken.append(f"there are {len(right)} services, and some are missing")
    top = solution["suspects"][0]["service"]
    if scores.get(top, -1e9) < scores[right[0]] - 1e-6:
        broken.append(f"{right[0]} scores higher than {top}")
    checks.append(_check("ranking", broken, f"{len(right)} services scored again, and {top} is first"))

    # The same comparison with a made-up start halfway through the quiet time.
    quiet = [t for t in times if t < start]
    halfway = (min(quiet) + start) / 2 if quiet else start
    calm = []
    for (_, metric), points in series.items():
        change = None if _demand(metric) else _change([v for t, v in points if t < halfway], [v for t, v in points if halfway <= t < start])
        if change:
            calm.append(abs(change[1] - change[0]) / change[2])
    lead = max((abs(b - a) / u for (s, m), (a, b, u) in changes.items() if s == top and not _demand(m)), default=0.0)
    if calm:
        usual = sorted(calm)[int(0.95 * (len(calm) - 1))]
        ok = lead > usual or crash.get(top, 0) > 0 or top in extra
        checks.append(_check("quiet time", [] if ok else [f"signals move as much without an incident ({usual:.3g} times their range, against {lead:.3g})"], f"the leading signal of {top} moved {lead:.3g} times its usual range, and 95% of all signals moved less than {usual:.3g} in the quiet time", "backtest", required=False))
    return checks
