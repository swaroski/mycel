"""Reads effects with their confidence intervals out of abstracts, each with
the sentence it stands in. What cannot be read for certain is listed as such."""

from __future__ import annotations

import html
import json
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from statistics import NormalDist

from mycel.core import NeedsInput, TooLarge

from . import skill, tables

MAX_PAPERS, MAX_BYTES = 2000, 50 << 20
NUMBER = r"[-+\u2212\u2013]?\s?\d+(?:[.\u00b7]\d+)?"
INTERVAL = re.compile(
    rf"(?P<level>\d\d(?:\.\d)?)\s?%\s?(?P<what>CI|CrI|confidence intervals?|credible intervals?)\s?(?:\[CI\]|\(CI\))?[\s:=,;\[(]*(?P<low>{NUMBER})\s?(?:%|[a-zA-Z/\u00b5]{{1,8}}(?:/[a-zA-Z]+)?\b(?<!to))?\s*(?:to|,|;|-|\u2013|\u2212|and)\s*(?P<high>{NUMBER})", re.I)
LAST_NUMBER = re.compile(rf"(?P<value>(?<![\w.]){NUMBER})(?P<unit>[^()\d]{{0,25}}?(?:/?c?m ?[23]\b)?)[\s(\[,;:]*$")
# Words in any case, and short forms as they are written.
KINDS = tuple((kind, re.compile(f"(?i:{words})|\\b(?:{short})\\b")) for kind, words, short in (
    ("standardized mean difference", r"standardi[sz]ed mean differences?|hedges'? ?g\b|\bg(?= ?= ?[-\u2212]?\d)|cohen'?s ?d\b", "SMDs?"),
    ("mean difference", r"mean differences?|mean changes?|differences? in means?|between-group differences?", "[WA]?MDs?"),
    ("odds ratio", r"odds ratios?", "[ap]?ORs?"),
    ("hazard ratio", r"hazard ratios?", "[as]?HRs?"),
    ("risk ratio", r"risk ratios?|relative risks?", "[ap]?RRs?"),
    ("rate ratio", r"rate ratios?", "IRRs?"),
    ("risk difference", r"risk differences?", "RDs?"),
))
RATIOS = {"odds ratio", "hazard ratio", "risk ratio", "rate ratio"}


@dataclass
class Paper:
    key: str  # its DOI, or its number in the source
    study: str
    year: str
    title: str
    text: str


@dataclass
class Effect:
    paper: Paper
    kind: str
    value: float
    low: float
    high: float
    level: float
    error: float  # of the logarithm for a ratio
    sentence: str


def plain(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", " ", html.unescape(text))).split())


@skill("literature.read", "1.0.0")
def read(path: str) -> list[Paper]:
    """The papers of a saved search from Europe PMC, or of a table with titles and abstracts, each once."""
    if Path(path).stat().st_size > MAX_BYTES:
        raise TooLarge(f"The file is over {MAX_BYTES >> 20} MB. Save fewer papers.")
    if Path(path).suffix.lower() == ".csv":
        rows = [r.values for r in tables.read(path, {"title": tables.text, "abstract": tables.text}, {"doi": tables.text, "year": tables.text, "authors": tables.text})]
    else:
        try:
            found = json.loads(Path(path).read_text("utf-8"))["resultList"]["result"]
            rows = [{"title": r.get("title"), "abstract": r.get("abstractText"), "doi": r.get("doi") or f"{r.get('source')}:{r.get('id')}", "year": r.get("pubYear"), "authors": r.get("authorString")} for r in found]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise NeedsInput("papers is neither a search result from Europe PMC (resultType=core, format=json) nor a CSV file with title and abstract.") from None
    if len(rows) > MAX_PAPERS:
        raise TooLarge(f"There are {len(rows):,} papers, and this solver takes {MAX_PAPERS:,}.")
    out, seen = [], set()
    for n, r in enumerate(rows, 1):
        key = (r["doi"] or f"row {n}").lower()
        if key in seen:
            continue
        seen.add(key)
        first = re.split(r"[ ,;]", (r["authors"] or "").strip())[0] or "Unnamed"
        out.append(Paper(key, f"{first} {r['year'] or 'undated'}", str(r["year"] or ""), plain(r["title"] or ""), plain(r["abstract"] or "")))
    if not out:
        raise NeedsInput("The search found no papers. Use fewer or other words.")
    return out


def sentences(text: str) -> list[str]:
    # A point ends a sentence only before a space and a capital, so 0.5 and "vs. placebo" do not.
    return re.split(r"(?<=[.!?])(?<!vs\.)(?<!al\.)(?<!i\.e\.)(?<!e\.g\.)\s+(?=[A-Z\[(])", text)


def number(raw: str) -> float:
    return float(re.sub(r"\s", "", raw).replace("\u2212", "-").replace("\u2013", "-").replace("\u00b7", "."))


def _kind(before: str) -> str | None:
    """What was measured, by the last name for it in front of the number."""
    last = [(m.end(), m.end() - m.start(), kind) for kind, names in KINDS for m in names.finditer(before)]
    return max(last)[2] if last else None


@skill("literature.effects", "1.0.0")
def effects(paper: Paper) -> Iterator[Effect | str]:
    """The effects with a confidence interval in an abstract, and as plain text
    the sentences with an interval that could not be read."""
    for s in sentences(paper.text):
        came = 0
        for m in INTERVAL.finditer(s):
            before = s[came : m.start()]
            came = m.end()
            point, kind = LAST_NUMBER.search(before), _kind(s[: m.start()][-250:])
            low, high = number(m["low"]), number(m["high"])
            # In "0.4-0.9" the line stands for "to".
            if high < 0 <= low and re.search(r"\d\s?[-\u2013\u2212]\s?\d+(?:[.\u00b7]\d+)?$", m[0]):
                high = -high
            if not point or not kind or not 50 < float(m["level"]) < 100:
                yield s
                continue
            value = number(point["value"])
            if value < 0 < low and re.search(r"\w\s?$", before[: point.start()]):
                value = -value
            ratio = kind in RATIOS
            if not low <= value <= high or low == high or ratio and low <= 0:
                yield s
                continue
            a, b, c = (math.log(x) if ratio else x for x in (low, value, high))
            # An interval is even on both sides of its value. One that is not was misread, or made in another way.
            if abs(b - (a + c) / 2) > 0.15 * (c - a) + (0.02 if ratio else 0):
                yield s
                continue
            error = (c - a) / 2 / NormalDist().inv_cdf(0.5 + float(m["level"]) / 200)
            yield Effect(paper, kind, value, low, high, float(m["level"]), error, s)


@skill("literature.mentions", "1.0.0")
def mentions(text: str, term: str) -> bool:
    """Whether `term` stands in the text as whole words, also in the plural. A
    star at its end allows any ending, as in child*."""
    term = " ".join(term.split())
    words = re.escape(term.rstrip("*")).replace(r"\ ", r"\s+")
    return bool(re.search(rf"(?<!\w){words}" + ("" if term.endswith("*") else r"(?:e?s)?(?!\w)"), text, re.IGNORECASE))
