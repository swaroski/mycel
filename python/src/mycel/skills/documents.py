from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from ..core import NeedsInput
from . import skill
from .tables import decimal

MAX_BYTES = 20 << 20
_LABELS = {
    "invoice_id": r"(?:invoice|inv|bill)\s*(?:number|no\.?|#|id)",
    "vendor": r"(?:vendor|supplier|from|seller)",
    "date": r"(?:invoice\s+date|date\s+of\s+issue|date)",
    "total": r"(?:total\s+due|amount\s+due|grand\s+total|total)",
    "tax": r"(?:tax|vat|gst)(?:\s*\([^)]*\))?",
}
_MONEY = r"\(?-?[$£€]?\s?\d[\d,]*(?:\.\d+)?\)?"
_LINE = re.compile(rf"^(?P<item>\S.*?)(?:\s{{2,}}|\t|\s*\|\s*)(?P<qty>\d[\d,]*(?:\.\d+)?)(?:\s{{2,}}|\t|\s*\|\s*)(?P<price>{_MONEY})(?:\s{{2,}}|\t|\s*\|\s*)(?P<amount>{_MONEY})$")


@dataclass
class Field:
    value: str
    line: int
    quote: str


@dataclass
class Document:
    file: str
    fields: dict[str, Field] = field(default_factory=dict)
    # item, quantity, unit price, amount, line number
    lines: list[tuple[str, Decimal, Decimal, Decimal, int]] = field(default_factory=list)


@skill("documents.text", "1.0.0")
def text(path: str | Path) -> list[str]:
    """The lines of a text file or of a PDF that holds text. A scanned PDF has
    none, and is refused instead of guessed at."""
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise NeedsInput(f"{path.name} is over {MAX_BYTES >> 20} MB.")
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
            from pypdf.errors import PyPdfError
        except ModuleNotFoundError:
            raise ModuleNotFoundError("reading PDF files needs pypdf. Install it with: pip install 'mycel[pdf]'") from None
        try:
            lines = [line for page in PdfReader(path).pages for line in page.extract_text(extraction_mode="layout").splitlines()]
        except PyPdfError as e:
            raise NeedsInput(f"{path.name} is not a readable PDF: {e}") from e
        if not any(line.strip() for line in lines):
            raise NeedsInput(f"{path.name} holds only images. Run text recognition on it first.")
        return lines
    try:
        return path.read_text("utf-8-sig").splitlines()
    except UnicodeDecodeError as e:
        raise NeedsInput(f"{path.name} is not a UTF-8 text file.") from e


@skill("documents.invoice", "1.0.0")
def invoice(path: str | Path) -> Document:
    """Reads the labelled fields and the item table of one invoice, each with
    the line it was found on. Plain patterns, no model."""
    found = Document(Path(path).name)
    for number, raw in enumerate(text(path), 1):
        line = raw.strip()
        row = _LINE.match(line)
        if row:
            found.lines.append((row["item"].strip(), decimal(row["qty"]), decimal(row["price"]), decimal(row["amount"]), number))
            continue
        for name, label in _LABELS.items():
            hit = re.match(rf"^{label}\s*[:#]?\s+(?P<value>\S.*)$|^{label}\s*:\s*(?P<other>\S.*)$", line, re.IGNORECASE)
            if hit and name not in found.fields:
                found.fields[name] = Field((hit["value"] or hit["other"]).strip(), number, line)
                break
    return found
