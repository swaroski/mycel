"""Judges the repairs from the files. It imports nothing from `model`: each
repair has to be undoable, and the reason given for it has to be true."""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from functools import cache
from statistics import median
from typing import Any

from mycel.core import Check, Problem

NO_VALUE = {"n/a", "na", "null", "none", "nan", "-", "--", "?", "unknown", "missing", "#n/a", "nil"}


def _table(path: str) -> tuple[list[str], list[list[str]]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        head, *rows = csv.reader(f)
    return [h.strip() for h in head], [r or [""] * len(head) for r in rows]


def _number(text: str) -> Decimal | None:
    m = re.match(r"[-+]?[\d,]*\.?\d+", text)
    try:
        return Decimal(m[0].replace(",", "")) if m else None
    except InvalidOperation:
        return None


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


@cache
def _edits(a: str, b: str) -> int:
    """The textbook table of edit distances, kept whole."""
    d = [[i + j if not i * j else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    return d[-1][-1]


def check(problem: Problem, key: list[str], keep: list[str], solution: dict[str, Any]) -> list[Check]:
    head, original = _table(problem.datasets["table"])
    at = {c: i for i, c in enumerate(head)}
    repairs = solution["repairs"]
    wrong, seen = [], set()
    table = [r[:] for r in original]
    for r in repairs:
        where = f"row {r['row']}, {r['column']}"
        cell = (r["row"] - 2, at.get(r["column"], -1))
        if cell[1] < 0 or not 0 <= cell[0] < len(original) or original[cell[0]][cell[1]] != r["before"]:
            wrong.append(f"{where} does not hold {r['before']!r}")
            continue
        if cell in seen or r["before"] == r["after"] or r["column"] in keep:
            wrong.append(f"{where} is repaired twice, for nothing, or in a column that is to be kept")
        seen.add(cell)
        table[cell[0]][cell[1]] = r["after"]
    checks = [_check("before", wrong, f"all {len(repairs):,} repaired cells hold in the file what the plan says", "constraint")]
    if wrong:
        return checks

    undone = [r[:] for r in table]
    for r in repairs:
        undone[r["row"] - 2][at[r["column"]]] = r["before"]
    broken = [] if undone == original else ["undoing the repairs does not give the original table"]
    if "cleaned" in solution and [[r[c] for c in head] for r in solution["cleaned"]] != table:
        broken.append("the repaired table is not the original with these repairs")
    checks.append(_check("reversible", broken, "undoing every repair gives the original table, cell for cell", "constraint"))

    # Every reason again, on the repaired table.
    counts = {c: Counter(r[at[c]] for r in table) for c in head}
    words = {c: Counter(w for v, n in counts[c].items() for w in v.split() for _ in range(n)) for c in {r["column"] for r in repairs if r["kind"] == "typo"}}
    together: dict[tuple[str, str], dict[str, Counter]] = {}
    broken = []
    for r in repairs:
        a, b, c, row, true = r["before"], r["after"], r["column"], table[r["row"] - 2], False
        if r["kind"] == "spaces":
            true = "".join(a.split()) == "".join(b.split())
        elif r["kind"] == "missing":
            true = not b and a.strip().lower() in NO_VALUE
        elif r["kind"] == "unit":
            x, y = _number(a.strip()), _number(b)
            true = x is not None and y is not None and abs(x - y) <= abs(x) * Decimal("1e-9")
        elif r["kind"] == "marks":
            letters = ["".join(ch for ch in t if ch.isalnum()) for t in (a, b)]
            true = letters[0] == letters[1] and (counts[c][b] >= 5 or a.replace("''", "'") == b)
        elif r["kind"] == "extra":
            true = bool(b) and b in " ".join(a.split()) and counts[c][b] >= 1
        elif r["kind"] == "moved":
            other = row[at[r["basis"]]]
            true = f"{b} {other}" == " ".join(a.split()) if a else original[r["row"] - 2][at[r["basis"]]].split()[-1:] == [b]
        elif r["kind"] == "typo":
            pairs = [(x, y) for x, y in zip(a.split(), b.split()) if x != y] if len(a.split()) == len(b.split()) else [(a, b)]
            true = (counts[c][b] >= 5 or all(words[c][y] >= 5 for _, y in pairs)) and _edits(a, b) <= max(1, len(a) // 2)
        elif r["kind"] == "agrees":
            pair = (r["basis"], c)
            if pair not in together:
                together[pair] = defaultdict(Counter)
                for t in table:
                    if t[at[c]]:
                        together[pair][t[at[r["basis"]]]][t[at[c]]] += 1
            votes = together[pair][row[at[r["basis"]]]]
            true = bool(b) and r["basis"] != c and votes[b] >= 3 and votes[b] * 2 > votes.total()
        if not true:
            broken.append(f"row {r['row']}, {c}: {a!r} to {b!r} does not follow from its reason ({r['kind']})")
    checks.append(_check("reasons", broken, "the reason of every repair holds when it is counted again"))

    broken = []
    for f in solution["flags"]:
        if not 0 <= f["row"] - 2 < len(table) or f["column"] not in at or table[f["row"] - 2][at[f["column"]]] != f["value"]:
            broken.append(f"row {f['row']}, {f['column']} does not hold {f['value']!r}")
    checks.append(_check("flags", broken, f"doubtful cells looked up in the table: {len(solution['flags']):,}", "constraint"))

    ids = [i for i, c in enumerate(head) if len(table) > 1 and len(counts[c]) == len(table) and c not in key]
    if len(ids) > 1 or not all(any(x.isdigit() for x in r[i]) for i in ids for r in table):
        ids = []
    body = [tuple(v for i, v in enumerate(r) if i not in ids) for r in table]
    if len(set(body)) < 0.95 * len(body):
        body, ids = [tuple(r) for r in table], []
    repeats = sum(n - 1 for v, n in Counter(body).items() if any(v)) if len(head) - len(ids) > 1 else 0
    said = [d for d in solution["duplicates"] if d["kind"] == "same row"]
    broken = [f"row {d['row']} is not a copy of row {d['same_as']}" for d in said if body[d["row"] - 2] != body[d["same_as"] - 2] or d["row"] == d["same_as"]]
    if repeats != len(said):
        broken.append(f"{repeats} rows are copies, and the plan lists {len(said)}")
    keyed = [tuple(r[at[k]] for k in key) for r in table]
    for d in solution["duplicates"]:
        if d["kind"] != "same row" and (keyed[d["row"] - 2] != keyed[d["same_as"] - 2] or d["row"] == d["same_as"]):
            broken.append(f"row {d['row']} does not have the key of row {d['same_as']}")
    if key:
        copies = {d["row"] - 2 for d in said}
        clash = sum(n - 1 for v, n in Counter(k for i, k in enumerate(keyed) if i not in copies).items() if all(v))
        if clash != sum(d["kind"] != "same row" for d in solution["duplicates"]):
            broken.append(f"{clash} rows reuse a key, and the plan lists another number")
    checks.append(_check("duplicates", broken, f"repeated rows counted again: {repeats:,}"))

    if "earlier" in problem.datasets:
        old_head, old = _table(problem.datasets["earlier"])
        broken = []
        listed = {(d["column"], d["change"]): d for d in solution["changes_since_earlier"]}
        for c in {*old_head} ^ {*head}:
            if (c, "gone" if c in old_head else "new") not in listed:
                broken.append(f"{c} is only in one of the tables, and the plan does not say so")
        for (c, change), d in listed.items():
            if change in ("gone", "new"):
                if (c in head) == (change == "gone"):
                    broken.append(f"{c} is not {change}")
                continue
            a, b = [r[old_head.index(c)] for r in old], [r[at[c]] for r in original]
            if change == "empty cells" and [f"{v.count('') / len(v):.1%}" for v in (a, b)] != [d["before"], d["now"]]:
                broken.append(f"the empty share of {c} is not {d['now']}")
            if change == "middle value" and f"{median(float(_number(v)) for v in b if v and _number(v) is not None):g}" != d["now"]:
                broken.append(f"the middle value of {c} is not {d['now']}")
            if change == "values not seen before" and any(v in a or v not in b for v in d["now"].split(", ")):
                broken.append(f"{c} had one of {d['now']} before")
        checks.append(_check("changes", broken, "columns, empty shares and middle values were recomputed from both files"))
    return checks
