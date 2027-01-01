from __future__ import annotations

import csv
import datetime as dt
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ..core import NeedsInput, TooLarge
from . import skill

MAX_BYTES = 200 << 20
MAX_COMPLAINTS = 5
# Commas that part thousands, or lakhs as in 12,34,567.
GROUPED = re.compile(r"\d{1,3}(,\d{2,3})*,\d{3}(\.\d*)?")


def text(raw: str) -> str:
    return raw


def decimal(raw: str) -> Decimal:
    """Exact money: `1,234.50`, `$12`, `(12.00)` for minus twelve. A decimal comma is refused, as 12,50 is not 1250."""
    clean = raw.strip("$£€ ")
    if clean.startswith("(") and clean.endswith(")"):
        clean = "-" + clean[1:-1].strip("$£€ ")
    if "," in clean:
        if not GROUPED.fullmatch(clean.lstrip("+-$£€ ").rstrip("% ")):
            raise ValueError(f"{raw!r} has a comma where no thousands end. Write decimals with a point")
        clean = clean.replace(",", "")
    try:
        value = Decimal(clean)
    except InvalidOperation:
        raise ValueError(f"{raw!r} is not a number") from None
    if not value.is_finite():
        raise ValueError(f"{raw!r} is not a number")
    return value


def number(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        return float(decimal(raw))
    # float() also takes nan, inf and 1_000, which decimal() judges.
    return value if math.isfinite(value) and "_" not in raw else float(decimal(raw))


def positive(raw: str) -> float:
    value = number(raw)
    if value < 0:
        raise ValueError(f"{raw!r} is negative")
    return value


def whole(raw: str) -> int:
    value = number(raw)
    if value != int(value):
        raise ValueError(f"{raw!r} is not a whole number")
    return int(value)


def date(raw: str) -> dt.date:
    # 03/04/2025 means two different days depending on the country, so it is refused.
    try:
        return dt.date.fromisoformat(raw[:10])
    except ValueError:
        raise ValueError(f"{raw!r} is not a date like 2025-03-31") from None


def clock(raw: str) -> int:
    """Minutes since midnight."""
    try:
        hours, minutes = (int(p) for p in raw.split(":")[:2])
    except ValueError:
        hours = minutes = -1
    if not (0 <= hours < 24 and 0 <= minutes < 60):
        raise ValueError(f"{raw!r} is not a time like 07:30")
    return hours * 60 + minutes


@dataclass(frozen=True)
class Row:
    line: int
    values: dict[str, Any]
    raw: dict[str, str]

    def __getitem__(self, column: str) -> Any:
        return self.values[column]


Columns = dict[str, Callable[[str], Any]]


@skill("tables.read", "1.0.0")
def read(path: str | Path, required: Columns, optional: Columns | None = None) -> list[Row]:
    """Reads a CSV file with typed columns, keeping each row's line number as
    evidence. An empty optional cell becomes None. Bad cells are all reported,
    none is guessed at."""
    path, optional = Path(path), optional or {}
    if path.stat().st_size > MAX_BYTES:
        raise TooLarge(f"{path.name} is over {MAX_BYTES >> 20} MB.")
    rows, bad = [], []
    try:
        with path.open(newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file)
            found = [h.strip().lower() for h in reader.fieldnames or []]
            reader.fieldnames = found
            missing = [c for c in required if c not in found]
            if missing:
                raise NeedsInput(f"{path.name} needs the columns {', '.join(missing)}. It has: {', '.join(found) or 'none'}.")
            for cells in reader:
                raw = {k: (v or "").strip() for k, v in cells.items() if isinstance(k, str) and not isinstance(v, list)}
                if not any(raw.values()):
                    continue
                values = {}
                for column, parse in {**required, **optional}.items():
                    cell = raw.get(column, "")
                    if cell == "":
                        if column in required:
                            bad.append(f"{path.name} line {reader.line_num}: {column} is empty.")
                        values[column] = None
                        continue
                    try:
                        values[column] = parse(cell)
                    except ValueError as e:
                        bad.append(f"{path.name} line {reader.line_num}: {column} {e}.")
                rows.append(Row(reader.line_num, values, raw))
    except (UnicodeDecodeError, csv.Error) as e:
        raise NeedsInput(f"{path.name} is not a UTF-8 CSV file: {e}") from e
    if bad:
        more = [f"{len(bad) - MAX_COMPLAINTS} more cells in {path.name} have problems like these."] if len(bad) > MAX_COMPLAINTS else []
        raise NeedsInput(bad[:MAX_COMPLAINTS] + more)
    if not rows:
        raise NeedsInput(f"{path.name} has no rows.")
    return rows
