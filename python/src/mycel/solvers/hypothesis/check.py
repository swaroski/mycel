"""Judges hypotheses from the table. It imports nothing from the solver and
counts every strength by hand."""

from __future__ import annotations

import bisect
import csv
import math
import random
from typing import Any

from mycel.core import Check, Problem

SHUFFLES = 400


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _number(raw: str) -> float:
    return float(raw.replace(",", "").strip("$£€% "))


def _ranks(values: list[float]) -> list[float]:
    ordered = sorted(values)
    return [(bisect.bisect_left(ordered, v) + bisect.bisect_right(ordered, v) + 1) / 2 for v in values]


def _strength(kind: str, x: list, y: list) -> float:
    """`x` holds ranks or whether a row is in the group; `y` ranks or whether it has the value."""
    if kind == "rise":
        a, b = sum(x) / len(x), sum(y) / len(y)
        top, low = math.fsum((p - a) * (q - b) for p, q in zip(x, y)), math.fsum((p - a) ** 2 for p in x) * math.fsum((q - b) ** 2 for q in y)
        return top / math.sqrt(low) if low else 0.0
    n = sum(x)
    m = len(x) - n
    if not n or not m:
        return 0.0
    if kind == "higher":
        # The average rank inside says how often one from the group is the higher of two.
        return (math.fsum(q for p, q in zip(x, y) if p) - n * (n + 1) / 2) * 2 / (n * m) - 1
    return sum(q for p, q in zip(x, y) if p) / n - sum(q for p, q in zip(x, y) if not p) / m


def _left(table: dict[int, dict[str, str]], lines: list[int], h: dict[str, Any], third: str) -> float:
    """The share of a relationship that is left where a third column does not vary."""
    rows = [r for n in lines if all((r := table[n]).get(c) for c in (h["column"], h["other"], third))]
    side = lambda c, name: [float(r[c] == name) for r in rows] if name else _ranks([_number(r[c]) for r in rows])  # noqa: E731
    x, y = side(h["column"], h["group"]), side(h["other"], h["value"])
    plain = _strength("rise", x, y)
    try:
        z = _ranks([_number(r[third]) for r in rows])
        if len(set(z)) < 3:
            raise ValueError
        a, b = _strength("rise", x, z), _strength("rise", y, z)
        return (plain - a * b) / math.sqrt((1 - a * a) * (1 - b * b)) / plain
    except ValueError:
        same: dict[str, list[int]] = {}
        for i, r in enumerate(rows):
            same.setdefault(r[third], []).append(i)
        for values in (x, y):
            for at in same.values():
                middle = math.fsum(values[i] for i in at) / len(at)
                for i in at:
                    values[i] -= middle
        return _strength("rise", x, y) / plain


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    with open(problem.datasets["observations"], newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        table = {}
        for r in reader:
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
            if any(row.values()):
                table[reader.line_num] = row
    kept, seen = solution["held_back"], solution["searched"]
    broken = [f"line {n} is in both halves" for n in sorted(set(kept) & set(seen))]
    if sorted([*kept, *seen]) != sorted(table):
        broken.append("the halves do not make up the table")
    whose = {u for n in seen if n in table and (u := table[n].get("unit"))}
    broken += [f"unit {u} is in both halves" for u in sorted({table[n].get("unit") for n in kept if n in table} & whose)]
    checks = [_check("halves", broken, f"{len(seen):,} rows to search and {len(kept):,} to test, with nothing in both", "constraint")]
    rows, wrong, unlikely = solution["hypotheses"], [], []
    if broken:
        return checks
    pick = random.Random(problem.seed + 1)
    for h in rows:
        for lines, told in ((seen, h["strength_found"]), (kept, h["strength_tested"])):
            pairs = [(a, b) for n in lines if (a := table[n].get(h["column"])) and (b := table[n].get(h["other"]))]
            x = [a == h["group"] for a, _ in pairs] if h["kind"] != "rise" else _ranks([_number(a) for a, _ in pairs])
            y = [b == h["value"] for _, b in pairs] if h["kind"] == "oftener" else _ranks([_number(b) for _, b in pairs])
            real = _strength(h["kind"], x, y)
            if abs(real - told) > 1e-5:
                wrong.append(f"{h['hypothesis']}: the strength is {real:.5f}, not {told:.5f}")
            if real * h["sign"] < 0 and lines is seen:
                wrong.append(f"{h['hypothesis']}: the first half says the opposite")
        # `x`, `y` and `real` are now those of the half held back.
        wrong += [f"{h['hypothesis']}: with {e['column']} accounted for, {left:.2f} of it is left, not {e['left']:.2f}" for e in h["explained_by"] if abs((left := _left(table, kept, h, e["column"])) - e["left"]) > 5e-3]
        if len(pairs) != h["rows_tested"]:
            wrong.append(f"{h['hypothesis']}: {len(pairs)} rows can be tested, not {h['rows_tested']}")
        rounds, as_strong = max(60, min(SHUFFLES, 4_000_000 // max(1, len(pairs) * len(rows)))), 0
        for _ in range(rounds):
            pick.shuffle(y)
            as_strong += _strength(h["kind"], x, y) * h["sign"] >= real * h["sign"] - 1e-12
        share = as_strong / rounds
        # Four standard errors, and a little more where the formula is only near.
        if abs(share - h["p"]) > 4 * math.sqrt(max(h["p"] * (1 - h["p"]), 0.25 / rounds) / rounds) + 0.02:
            unlikely.append(f"{h['hypothesis']}: shuffled rows are as strong in {share:.1%} of cases, not {h['p']:.1%}")
    checks.append(_check("strengths", wrong, f"{len(rows)} hypotheses counted again from the file, on both halves"))
    checks.append(_check("chance", unlikely, "shuffled rows are as strong about as often as was said"))
    broken, largest = [], 0.0
    for i, h in enumerate(sorted(rows, key=lambda h: h["p"])):
        largest = max(largest, min(1.0, h["p"] * (len(rows) - i)))
        if not math.isclose(largest, h["p_corrected"], rel_tol=1e-4, abs_tol=1e-9):
            broken.append(f"{h['hypothesis']}: corrected it is {largest:.4g}, not {h['p_corrected']:.4g}")
        if (h["answer"] == "confirmed") != (largest <= 1 - params["confidence"]):
            broken.append(f"{h['hypothesis']}: {h['answer']} is not what the figures say")
    checks.append(_check("correction", broken, f"corrected again for {len(rows)} tests at once"))
    return checks
