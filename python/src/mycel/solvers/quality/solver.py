from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge

from . import model
from .check import check

MAX_ROWS, MAX_CELLS = 50_000, 1_000_000
MAX_DELIVERED = 200_000  # cells of a repaired table that go into the result
SURE = {"spaces": "extra spaces", "missing": "markers such as N/A that mean no value", "unit": "numbers written with a unit or separator", "marks": "values with doubled quotes or stray marks", "extra": "values with something extra around them", "moved": "values moved to the column they belong in"}


class Params(Strict):
    key: list[str] = Field([], description="Columns that together must be different in every row, such as an order number")
    keep: list[str] = Field([], description="Columns to examine and never change")
    only_certain: bool = Field(False, description="Only change how values are written, and leave the rest as flags")


def read(path: str) -> tuple[list[str], list[dict[str, str]]]:
    name = Path(path).name
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            lines = csv.reader(f, strict=True)
            columns = [c.strip() for c in next(lines, [])]
            rows, uneven = [], []
            for n, cells in enumerate(lines, 2):
                if not cells:
                    cells = [""] * len(columns)
                if len(cells) != len(columns):
                    uneven.append(f"{name} row {n} has {len(cells)} cells, and the header has {len(columns)}.")
                rows.append(dict(zip(columns, cells)))
                if len(rows) > MAX_ROWS or len(rows) * len(columns) > MAX_CELLS:
                    raise TooLarge(f"{name} is larger than {MAX_ROWS:,} rows or {MAX_CELLS:,} cells.")
    except UnicodeDecodeError:
        raise NeedsInput(f"{name} is not in UTF-8. Save it as CSV UTF-8.") from None
    except csv.Error as e:
        raise NeedsInput(f"{name} is not a CSV file that can be read: {e}.") from None
    if not rows or not all(columns) or len(set(columns)) != len(columns):
        raise NeedsInput(f"{name} needs a header row with a different name for each column, and at least one row.")
    if uneven:
        raise NeedsInput(uneven[:5])
    return columns, rows


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params = params
        self.columns, self.rows = read(problem.datasets["table"])
        unknown = [c for c in [*params.key, *params.keep] if c not in self.columns]
        if unknown:
            raise NeedsInput(f"The table has no column called {', '.join(unknown)}. It has {', '.join(self.columns)}.")
        self.drift = []
        if "earlier" in problem.datasets:
            columns, rows = read(problem.datasets["earlier"])
            self.drift = model.drift(rows, self.rows, columns, self.columns)


class DataQuality(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, done: model.Cleaned, drift: bool) -> Candidate:
        repairs = [
            {"row": r.row + 2, "column": r.column, "before": r.before, "after": r.after, "kind": r.kind, "confidence": r.confidence, "reason": r.reason, "basis": r.basis}
            for r in sorted(done.repairs.values(), key=lambda r: (r.row, data.columns.index(r.column)))
        ]
        flags = [{"row": i + 2, "column": c, "value": done.rows[i][c], "why": why} for (i, c), why in sorted(done.flags.items(), key=lambda f: (f[0][0], data.columns.index(f[0][1])))]
        copies = [{**d, "row": d["row"] + 2, "same_as": d["same_as"] + 2} for d in model.duplicates(done.rows, data.columns, data.params.key)]
        cells = len(data.rows) * len(data.columns)
        empty = Counter(c for r in done.rows for c in data.columns if not r[c])
        solution: dict[str, Any] = {
            "repairs": repairs, "flags": flags, "duplicates": copies, "changes_since_earlier": data.drift if drift else [],
            "columns": [{"column": c, "empty": empty[c], "different_values": len({r[c] for r in done.rows if r[c]}), "repairs": sum(r["column"] == c for r in repairs), "flags": sum(f["column"] == c for f in flags)} for c in data.columns],
            "rules": [{"by": r.by, "then": r.then, "holds": round(r.holds, 4)} for r in done.rules],
        }
        if cells <= MAX_DELIVERED:
            solution["cleaned"] = done.rows
        metrics = {"repairs": len(repairs), **{f"{level}_repairs": sum(r["confidence"] == level for r in repairs) for level in ("certain", "likely", "uncertain")}, "flagged_cells": len(flags), "duplicate_rows": len(copies), "rows": len(data.rows), "cells": cells}
        return Candidate(name=name, solution=solution, metrics=metrics)

    def baseline(self, data: Data) -> Candidate:
        c = model.Cleaner(data.rows, data.columns, frozenset(data.params.keep))
        for column in data.columns:
            c._spaces(column)
            c._missing(column)
        return self._candidate(data, "trim spaces and empty markers", c.out, False)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        done = model.Cleaner(data.rows, data.columns, frozenset(data.params.keep)).run()
        if data.params.only_certain:
            for cell, r in list(done.repairs.items()):
                if r.confidence != "certain":
                    del done.repairs[cell]
                    done.rows[r.row][r.column] = r.before
                    done.flags[cell] = f"{r.reason}, so {r.after!r} was expected"
        return [self._candidate(data, "repair what the table settles", done, True)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.key, params.keep, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s = best.metrics, best.solution
        kinds = Counter(r["kind"] for r in s["repairs"])
        findings = []
        tidy = [f"{words} ({kinds[k]:,})" for k, words in SURE.items() if kinds[k]]
        if tidy:
            findings.append(Finding(status="verified", text=f"Changes to how a value is written, by kind: {'; '.join(tidy)}."))
        guessed = Counter(r["confidence"] for r in s["repairs"] if r["kind"] in ("typo", "agrees"))
        if guessed:
            findings.append(Finding(status="estimate", text=f"{guessed.total():,} values were replaced by what the other rows say, {guessed['likely']:,} of them by a large majority or a one-letter difference. The true values were not looked up."))
        if m["flagged_cells"]:
            column, n = Counter(f["column"] for f in s["flags"]).most_common(1)[0]
            findings.append(Finding(status="uncertain", text=f"Odd cells left as they are: {m['flagged_cells']:,}, most of them in {column} ({n:,})."))
        for kind, words, one in (("same row", "rows repeat an earlier row", "row repeats an earlier row"), ("same key, different row", "rows use a key that an earlier, different row has", "row uses a key that an earlier, different row has")):
            n = sum(d["kind"] == kind for d in s["duplicates"])
            if n:
                findings.append(Finding(status="verified", text=f"{n:,} {words if n > 1 else one}. {'None' if n > 1 else 'It'} was {'' if n > 1 else 'not '}removed."))
        gaps = [c for c in s["columns"] if c["empty"]]
        if gaps:
            worst = max(gaps, key=lambda c: c["empty"])
            findings.append(Finding(status="verified", text=f"{sum(c['empty'] for c in gaps):,} cells are empty after the repairs, most of them in {worst['column']} ({worst['empty']:,})."))
        for d in s["changes_since_earlier"][:6]:
            values = f": {d['before']} before, {d['now']} now" if d["now"] else ""
            findings.append(Finding(status="verified", text=f"Since the earlier table, {d['column']} changed ({d['change']}{values})."))
        if "cleaned" not in s:
            findings.append(Finding(status="verified", text=f"The table has more than {MAX_DELIVERED:,} cells, so the result holds the repairs and leaves out the repaired table."))
        findings.append(Finding(status="assumption", text="Where many rows agree, the majority is taken to be right."))
        return f"{m['repairs']:,} of {m['cells']:,} cells get a repair, {m['certain_repairs']:,} of them only in how it is written. Odd cells left for a person: {m['flagged_cells']:,}.", findings
