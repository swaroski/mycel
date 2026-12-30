"""Reads an answer that came from somewhere else, such as another AI or a
spreadsheet, so that a solver can check it against the same files."""

from __future__ import annotations

import csv
import re
import tempfile
from pathlib import Path

from .core import Check, NeedsInput, TooLarge
from .skills import tables

MAX_CHARS = 2_000_000


def _plain(cell: str) -> str:
    return re.sub(r"\*\*|__|`", "", cell).strip()


def _marked(text: str) -> list[list[list[str]]]:
    """The Markdown tables in a text, each as rows of cells."""
    found, last = [], -2
    for at, line in enumerate(text.splitlines()):
        line = line.strip()
        if not (line.startswith("|") and line.count("|") > 1):
            continue
        cells = [_plain(c) for c in re.split(r"(?<!\\)\|", line.removesuffix("|")[1:])]
        if at != last + 1:
            found.append([])
        last = at
        if not all(re.fullmatch(r":?-+:?", c) for c in cells):
            found[-1].append(cells)
    return [t for t in found if t]


def read(text: str, required: tables.Columns, optional: tables.Columns) -> list[tables.Row]:
    """The rows of an answer: CSV, cells copied from a spreadsheet, or a chat
    reply with Markdown tables. Tables with the needed columns are joined."""
    if len(text) > MAX_CHARS:
        raise TooLarge(f"The answer is over {MAX_CHARS:,} characters.")
    named = lambda row: [re.sub(r"[\s-]+", "_", _plain(c).lower()) for c in row]  # noqa: E731
    if found := _marked(text):
        blocks = found
    else:
        fenced = re.search(r"```[^\n]*\n(.*?)```", text, re.S)
        lines = (fenced[1] if fenced else text).lstrip("\ufeff").strip().splitlines()
        split = max(",\t;", key=lines[0].count) if lines else ","
        blocks = [[row for row in csv.reader(lines, delimiter=split) if row]]
    fits = [b for b in blocks if b and required.keys() <= set(named(b[0]))]
    if not fits:
        more = f" It may also have {', '.join(optional)}." if optional else ""
        raise NeedsInput(f"The answer has to be a table with the columns {', '.join(required)}.{more}")
    columns = [*required, *(c for c in optional if any(c in named(b[0]) for b in fits))]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "answer"
        with path.open("w", newline="", encoding="utf-8") as file:
            out = csv.writer(file)
            out.writerow(columns)
            for head, *rows in fits:
                at = {c: i for i, c in enumerate(named(head))}
                out.writerows([row[at[c]] if c in at and at[c] < len(row) else "" for c in columns] for row in rows)
        return tables.read(path, required, optional)


def same(name: str | None) -> str:
    """Names are matched without regard to capitals and spaces."""
    return " ".join((name or "").lower().split())


def names(strange: list[str]) -> Check:
    more = f" and {len(strange) - 5} more" if len(strange) > 5 else ""
    return Check(name="names", kind="constraint", passed=not strange, detail="; ".join(strange[:5]) + more if strange else "everything the answer names is in your files")


ALONE = "An answer is checked against your own files, and this is a benchmark instance."
