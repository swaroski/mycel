from __future__ import annotations

import io
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from ..core import NeedsInput
from . import skill
from .tables import decimal

MAX_BYTES, MAX_PAGES, MAX_PIXELS = 20 << 20, 30, 60 * 10**6
IMAGES = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
READABLE = (".txt", ".pdf", *IMAGES)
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
    scanned: bool = False
    fields: dict[str, Field] = field(default_factory=dict)
    # item, quantity, unit price, amount, line number
    lines: list[tuple[str, Decimal, Decimal, Decimal, int]] = field(default_factory=list)


def _clean(name: str, image: bytes) -> bytes:
    """The page without specks, enlarged and straightened, which decides how well it is read."""
    from PIL import Image, ImageFilter, ImageStat

    try:
        page = Image.open(io.BytesIO(image))
        if page.width * page.height > MAX_PIXELS:
            raise NeedsInput(f"{name} is an image of more than {MAX_PIXELS // 10**6} million pixels.")
        page = page.convert("L").filter(ImageFilter.MedianFilter(3))
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise NeedsInput(f"{name} is not an image that can be read.") from e
    if page.width < 2400:
        page = page.resize((2400, round(page.height * 2400 / page.width)), Image.Resampling.LANCZOS)
    # Lines of print are level when rows of pixels differ most from each other.
    small = page.resize((600, max(1, round(page.height * 600 / page.width))))

    def contrast(tilt: float) -> float:
        rows = small.rotate(tilt, fillcolor=255, resample=Image.Resampling.BILINEAR).resize((1, small.height), Image.Resampling.BOX)
        return ImageStat.Stat(rows).var[0]

    tilt = max((t / 5 for t in range(-15, 16)), key=lambda t: (contrast(t), -abs(t)))
    out = io.BytesIO()
    (page.rotate(tilt, fillcolor=255, resample=Image.Resampling.BICUBIC) if tilt else page).save(out, "PNG")
    return out.getvalue()


def _recognize(name: str, image: bytes) -> list[str]:
    """Text recognition by the Tesseract program, on this machine."""
    if not shutil.which("tesseract"):
        raise NeedsInput(f"{name} is a scan, and reading it needs the tesseract program. Install it, or give the text.")
    try:
        image = _clean(name, image)
    except ModuleNotFoundError:
        raise ModuleNotFoundError("reading scans needs Pillow. Install it with: pip install 'mycel[pdf]'") from None
    try:
        # psm 6 keeps the rows of a table together, and the spaces keep its columns apart.
        done = subprocess.run(["tesseract", "-", "-", "--psm", "6", "-c", "preserve_interword_spaces=1"], input=image, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise NeedsInput(f"{name} took more than a minute to read.") from None
    if done.returncode:
        raise NeedsInput(f"{name} is not an image that can be read.")
    return done.stdout.decode("utf-8", "replace").replace("\f", "").splitlines()


@skill("documents.text", "1.1.0")
def text(path: str | Path) -> list[str]:
    """The lines of a text file, a PDF or a scan."""
    return list(_read(str(path), Path(path).stat().st_mtime_ns)[0])


def scanned(path: str | Path) -> bool:
    """Whether its text comes from recognition, which can misread a character."""
    return _read(str(path), Path(path).stat().st_mtime_ns)[1]


@lru_cache(maxsize=256)
def _read(path: str, _changed: int) -> tuple[tuple[str, ...], bool]:
    lines, recognized = _lines(Path(path))
    return tuple(lines), recognized


def _lines(path: Path) -> tuple[list[str], bool]:
    if path.stat().st_size > MAX_BYTES:
        raise NeedsInput(f"{path.name} is over {MAX_BYTES >> 20} MB.")
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
            from pypdf.errors import PyPdfError
        except ModuleNotFoundError:
            raise ModuleNotFoundError("reading PDF files needs pypdf. Install it with: pip install 'mycel[pdf]'") from None
        try:
            pages = PdfReader(path).pages
            lines = [line for page in pages for line in page.extract_text(extraction_mode="layout").splitlines()]
            if any(line.strip() for line in lines):
                return lines, False
            if len(pages) > MAX_PAGES:
                raise NeedsInput(f"{path.name} is a scan of more than {MAX_PAGES} pages.")
            images = [image.data for page in pages for image in page.images]
        except PyPdfError as e:
            raise NeedsInput(f"{path.name} is not a readable PDF: {e}") from e
        except ImportError:
            raise ModuleNotFoundError("reading scanned PDF files needs Pillow. Install it with: pip install 'mycel[pdf]'") from None
        if not images:
            raise NeedsInput(f"{path.name} has no text and no images.")
        return [line for image in images for line in _recognize(path.name, image)], True
    if path.suffix.lower() in IMAGES:
        return _recognize(path.name, path.read_bytes()), True
    try:
        return path.read_text("utf-8-sig").splitlines(), False
    except UnicodeDecodeError as e:
        raise NeedsInput(f"{path.name} is not a UTF-8 text file.") from e


@skill("documents.invoice", "1.1.0")
def invoice(path: str | Path) -> Document:
    """Reads the labelled fields and the item table of one invoice, each with
    the line it was found on. Plain patterns, no model."""
    found = Document(Path(path).name, scanned(path))
    for number, raw in enumerate(text(path), 1):
        line = raw.strip()
        row = _LINE.match(line)
        if row:
            try:
                found.lines.append((row["item"].strip(), decimal(row["qty"]), decimal(row["price"]), decimal(row["amount"]), number))
            except ValueError:
                pass  # a speck in a scan read as part of a number: the row is left out
            continue
        for name, label in _LABELS.items():
            hit = re.match(rf"^{label}\s*[:#]?\s+(?P<value>\S.*)$|^{label}\s*:\s*(?P<other>\S.*)$", line, re.IGNORECASE)
            if hit and name not in found.fields:
                found.fields[name] = Field((hit["value"] or hit["other"]).strip(), number, line)
                break
    return found
