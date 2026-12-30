"""Looks every number up again in the abstract it is said to come from. It
imports nothing from the solver."""

from __future__ import annotations

import csv
import json
import math
import re
from html.parser import HTMLParser
from typing import Any

from mycel.core import Check, Problem

_Z = {90: 1.6448536, 95: 1.9599640, 99: 2.5758293}
_RATIOS = ("odds ratio", "hazard ratio", "risk ratio", "rate ratio")
_NAMES = {
    "standardized mean difference": ("standardized mean diff", "standardised mean diff", "SMD", "hedges", "cohen", "g =", "g="), "mean difference": ("mean diff", "MD", "mean change", "difference in mean", "between-group diff"),
    "odds ratio": ("odds ratio", "OR"), "hazard ratio": ("hazard ratio", "HR"), "risk ratio": ("risk ratio", "relative risk", "RR"), "rate ratio": ("rate ratio", "RR"), "risk difference": ("risk diff", "RD"),
}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.parts.append(" ")

    handle_endtag = lambda self, tag: self.parts.append(" ")  # noqa: E731

    def handle_data(self, data):
        self.parts.append(data)


def _words(text: str) -> str:
    """Letters, digits and signs only, so that spaces and markup make no difference."""
    p = _Text()
    p.feed(text)
    p.close()
    return re.sub(r"\s+", "", "".join(p.parts))


def _abstracts(path: str) -> dict[str, str]:
    if path.lower().endswith(".csv"):
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = [{k.strip().lower(): v or "" for k, v in r.items() if k} for r in csv.DictReader(f)]
        its = [(r.get("doi") or f"row {n}", r["abstract"]) for n, r in enumerate(rows, 1)]
    else:
        with open(path, encoding="utf-8") as f:
            its = [(r.get("doi") or f"{r.get('source')}:{r.get('id')}", r.get("abstractText") or "") for r in json.load(f)["resultList"]["result"]]
    out: dict[str, str] = {}
    for key, text in its:
        out.setdefault(key.strip().lower(), _words(text))
    return out


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _together(path: str, terms: list[str]) -> list[str]:
    """The papers whose title or abstract has every term, compared word by word."""
    if path.lower().endswith(".csv"):
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = [{k.strip().lower(): v or "" for k, v in r.items() if k} for r in csv.DictReader(f)]
        its = [(r.get("doi") or f"row {n}", f"{r['title']} {r['abstract']}") for n, r in enumerate(rows, 1)]
    else:
        with open(path, encoding="utf-8") as f:
            its = [(r.get("doi") or f"{r.get('source')}:{r.get('id')}", f"{r.get('title') or ''} {r.get('abstractText') or ''}") for r in json.load(f)["resultList"]["result"]]
    seen: dict[str, bool] = {}
    for key, raw in its:
        p = _Text()
        p.feed(raw)
        p.close()
        words = _tokens(re.sub(r"</?[a-zA-Z][^>]*>", " ", "".join(p.parts)))

        def there(term: str) -> bool:
            *head, last = _tokens(term)
            ends = (lambda w: w.startswith(last)) if term.rstrip().endswith("*") else (lambda w: w in (last, last + "s", last + "es"))
            return any(words[i:i + len(head)] == head and ends(words[i + len(head)]) for i in range(len(words) - len(head)))

        seen.setdefault(key.strip().lower(), all(there(t) for t in terms if t))
    return [k for k, both in seen.items() if both]


def _has(sentence: str, value: float) -> bool:
    clean = re.sub(r"[\u2212\u2013]", "-", sentence).replace("\u00b7", ".")
    return any(math.isclose(float(n), abs(value), abs_tol=1e-12) for n in re.findall(r"\d+(?:\.\d+)?", clean))


def check(problem: Problem, outcome: list[str], groups: list[str], solution: dict[str, Any]) -> list[Check]:
    texts = _abstracts(problem.datasets["papers"])
    # The text was cleaned once more by the solver, for pages that escape their markup twice.
    twice = {k: _words(re.sub(r"</?[a-zA-Z][^>]*>", "", t)) for k, t in texts.items()}
    quoted, numbers, other = [], [], []
    for r in solution["studies"]:
        name, sentence = f"{r['study']} ({r['value']})", _words(r["sentence"].replace("<", "&lt;"))
        if not sentence or not any(sentence in t.get(r["doi"], "") for t in (texts, twice)):
            quoted.append(f"the sentence of {name} is not in its abstract")
        if not all(_has(r["sentence"], r[k]) for k in ("value", "low", "high", "level")):
            numbers.append(f"{name} has a number that is not in its sentence")
        if not any(w in r["sentence"] if w.isupper() else w in r["sentence"].lower() for w in _NAMES[r["kind"]]):
            other.append(f"{name} is not called a {r['kind']} in its sentence")
        ratio, z = r["kind"] in _RATIOS, _Z.get(r["level"])
        if not r["low"] <= r["value"] <= r["high"] or ratio != r["on_log_scale"] or ratio and r["low"] <= 0:
            numbers.append(f"{name} lies outside of its interval")
            continue
        width = math.log(r["high"] / r["low"]) if ratio else r["high"] - r["low"]
        if z and abs(width / 2 / z - r["standard_error"]) > 1e-5 * max(1, width):
            numbers.append(f"the standard error of {name} does not follow from its interval")
        none = 1 if ratio else 0
        if r["side"] != (1 if r["low"] > none else -1 if r["high"] < none else 0):
            numbers.append(f"{name} is on the wrong side of no effect")
        if outcome and not any(w.lower().strip() in r["sentence"].lower() for w in outcome if w.strip()):
            other.append(f"{name} is about another outcome")
    mine = sorted((r["value"], r["standard_error"], r["doi"]) for r in solution["studies"] if r["kind"] == "mean difference")
    if sorted((e["difference"], e["standard_error"], e["doi"]) for e in solution["earlier"]) != mine:
        other.append("the table for pooling differs from the effects")
    if any(e["checked"] for e in solution["earlier"]):
        other.append("an effect is marked as checked by a person, and none has seen it")
    said = lambda name, wrong, fine, kind: Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)  # noqa: E731

    # Every interval in the abstracts, counted in the plainest way, is an effect, unread, or about something else.
    t, lost = solution["totals"], []
    marks = sum(len(re.findall(r"\d\d(?:\.\d)?%(?:CI|CrI|confidenceinterval|credibleinterval)s?(?:\[CI\]|\(CI\))?[:=,;\[(]*[-+\u2212\u2013]?\d", x, re.I)) for x in twice.values())
    told = t["effects"] + t["unread"] + t["about_other_outcomes"]
    if told < 0.95 * marks:
        lost.append(f"the abstracts hold {marks} intervals, and {told} are accounted for")
    if t["papers"] != len(texts) or t["effects"] <= 300 and t["effects"] != len(solution["studies"]):
        lost.append("the counts do not match the lists")
    n = len(solution["studies"])
    cells, wrong = [], []
    if groups or solution["map"]:
        wanted = [(g.strip(), o) for g in groups if g.strip() for o in ([o.strip() for o in outcome if o.strip()] or [""])]
        if [(r["group"], r["outcome"]) for r in solution["map"]] != wanted:
            wrong.append("a group or an outcome is missing from the map")
        for r in solution["map"]:
            found = _together(problem.datasets["papers"], [r["group"], r["outcome"]])
            if r["papers"] != len(found) or not set(r["dois"]) <= set(found) or not r["with_an_effect"] <= r["papers"]:
                wrong.append(f"{len(found)} papers mention {r['group']} {r['outcome']}".rstrip() + f", not {r['papers']}")
        cells = [said("map", wrong, f"the papers of {len(wanted)} combinations counted again, word by word", "independent")]
    return cells + [        said("quotes", quoted, f"{n} sentences found word for word in their abstracts", "evidence"),
        said("numbers", numbers, f"the value, interval and standard error of {n} effects checked again", "independent"),
        said("kinds", other, "every effect is named in its sentence, and none is marked as checked", "constraint"),
        said("complete", lost, f"{told} of about {marks} intervals in the abstracts are accounted for", "independent"),
    ]
