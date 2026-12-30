"""Judges an accessibility report from the files. It imports nothing from the solver, and
finds the tags with a pattern of its own instead of a parser."""

from __future__ import annotations

import html
import re
from bisect import bisect_right
from pathlib import Path
from typing import Any

from mycel.core import Check, Problem

TAG = re.compile(r"<(/?)([a-zA-Z][\w:-]*)((?:[^<>\"']|\"[^\"]*\"|'[^']*')*)>")
ATTR = re.compile(r"([^\s\"'>/=]+)(?:\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+)))?")
HIDES = re.compile(r"display\s*:\s*none|visibility\s*:\s*(hidden|collapse)", re.I)


class Tags:
    def __init__(self, text: str):
        blank = lambda raw: re.sub(r"[^\n]", " ", raw)  # noqa: E731
        self.raw = text
        text = re.sub(r"<!--.*?-->", lambda m: blank(m[0]), text, flags=re.S)
        text = re.sub(r"(<(script|style|template|noscript)\b[^>]*>)(.*?)(?=</\2\s*>)", lambda m: m[1] + blank(m[3]), text, flags=re.S | re.I)
        starts = [0, *(m.end() for m in re.finditer("\n", text))]
        self.text, self.tags = text, []
        for m in TAG.finditer(text):
            attrs: dict[str, str] = {}
            for a in ATTR.finditer(m[3]):
                attrs.setdefault(a[1].lower(), html.unescape(a[2] or a[3] or a[4] or ""))
            self.tags.append((m[2].lower(), bool(m[1]), attrs, bisect_right(starts, m.start()), m.start(), m.end()))

    def body(self, k: int) -> str:
        """What is between a tag and the one that closes it."""
        tag, depth = self.tags[k][0], 0
        for other, closes, _, _, start, _ in self.tags[k:]:
            if other == tag:
                depth += -1 if closes else 1
                if not depth:
                    return self.text[self.tags[k][5] : start]
        return self.text[self.tags[k][5] :][:2000]


def _hidden(css: str) -> set[str]:
    """The classes, ids and tags in the selectors of rules that hide something."""
    css = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    return {w for head, body in re.findall(r"([^{}]*)\{([^{}]*)\}", css) if HIDES.search(body) for one in head.split(",") for w in re.findall(r"[.#]?[a-zA-Z][\w-]*", (one.split() or [""])[-1])}


def _title(text: str) -> str:
    """What the first title of a page says, leaving out those of drawings."""
    first = re.search(r"<title[^>]*>([^<]*)", re.sub(r"(?s)<svg.*?</svg>", "", text), re.I)
    return first[1].strip() if first else ""


def _marks(tag: str, attrs: dict[str, str]) -> set[str]:
    return {tag, "#" + attrs.get("id", ""), *("." + c for c in attrs.get("class", "").split())}


def _words(text: str, hidden: set[str] = frozenset()) -> str:  # type: ignore[assignment]
    """The text of a piece of a page, with what pictures and labels in it say, less what is hidden."""
    for m in reversed(list(re.finditer(r"<(\w+)([^>]*)>.*?</\1\s*>", text, re.S)) if hidden else []):
        if _marks(m[1], {a[1].lower(): a[2] or a[3] or a[4] or "" for a in ATTR.finditer(m[2])}) & hidden:
            text = text[: m.start()] + text[m.end() :]
    text = re.sub(r"<(\w+)[^>]*(?:aria-hidden\s*=\s*[\"']?true|\shidden(?=[\s>=])|display\s*:\s*none)[^>]*>.*?</\1\s*>", " ", text, flags=re.S | re.I)
    said = [a or b for a, b in re.findall(r"(?:\s(?:alt|aria-label|title)\s*=\s*(?:\"([^\"]+)\"|'([^']+)'))", " ".join(re.findall(r"<[^>]*>", text)), re.I)]
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", text) + " ".join(said)).split())


def _light(raw: str) -> float:
    part = [int(raw[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in part]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def check(problem: Problem, solution: dict[str, Any], level: str) -> list[Check]:
    folder = Path(problem.datasets["pages"])
    files = {p.name: p for p in sorted(folder.iterdir()) if p.suffix.lower() in (".html", ".htm", ".xhtml")}
    css = " ".join(p.read_text("utf-8", "replace") for p in folder.iterdir() if p.suffix.lower() == ".css")
    pages = {name: Tags(p.read_bytes().decode("utf-8", "replace").lstrip("\ufeff").replace("\r\n", "\n")) for name, p in files.items()}
    lines: dict[tuple[str, int], list[int]] = {}
    for name, page in pages.items():
        for k, t in enumerate(page.tags):
            if not t[1]:
                lines.setdefault((name, t[3]), []).append(k)
    hidden = {name: _hidden(css + " ".join(re.findall(r"<style[^>]*>(.*?)</style", page.raw, re.S | re.I))) for name, page in pages.items()}
    ratios = {(r["file"], r["line"]): r for r in solution["contrast"]}

    def silent(a: dict[str, str]) -> bool:
        return not any(a.get(x, "").strip() for x in ("aria-label", "title"))

    def holds(rule: str, page: Tags, k: int, file: str) -> bool:
        tag, _, a, line, _, _ = page.tags[k]
        ids = [t[2]["id"] for t in page.tags[:k] if not t[1] and t[2].get("id")]
        named = any(_words(page.body(j)) for i in a.get("aria-labelledby", "").split() for j, t in enumerate(page.tags) if t[2].get("id") == i)
        kind = a.get("role", "").lower()
        if rule in ("image without alternative", "image button without name"):
            return (tag in ("img", "input", "svg") or kind.startswith(("img", "graphics"))) and silent(a) and not a.get("alt", "").strip() and not named and (tag != "img" or a.get("alt") != "")
        if rule in ("link without name", "button without name"):
            wanted = tag in ("a", "area") if rule.startswith("link") else tag in ("button", "summary", "input")
            return (wanted or kind != "") and silent(a) and not a.get("value" if tag == "input" else "alt", "").strip() and not named and (tag in ("input", "area") or not _words(page.body(k), hidden[file]))
        if rule == "field without label":
            return silent(a) and not a.get("placeholder", "").strip() and not named and (tag not in ("input", "select", "textarea") or not any(t[0] == "label" and t[2].get("for") == a.get("id", "?") and _words(page.body(j), hidden[file]) for j, t in enumerate(page.tags)))
        if rule in ("frame without title", "empty heading"):
            return silent(a) and not named and (tag in ("iframe", "frame") or not _words(page.body(k), hidden[file]))
        if rule in ("contrast too low", "text in the color of its background"):
            r = ratios.get((file, line))
            return r is not None and r["ratio"] < r["needed"]
        return {
            "alternative is a file name": lambda: bool(re.search(r"\d|\.\w+$", " ".join(a.values()))), "only a placeholder as label": lambda: bool(a.get("placeholder")),
            "link text says little": lambda: len(_words(page.body(k)) or a.get("aria-label", "")) <= 20, "hidden but can take focus": lambda: "aria-hidden" in page.raw,
            "id used twice": lambda: a.get("id") in ids, "label points to an id used twice": lambda: a.get("id") in ids, "heading level skipped": lambda: tag[0] == "h" or "aria-level" in a,
            "table without header cells": lambda: tag == "table" and "<th" not in re.sub(r"(?s)<table.*?</table>", "", page.body(k)[1:]).lower(),
            "headers name no cell of the table": lambda: bool(a.get("headers")), "page without title": lambda: not _title(page.text),
            "page without language": lambda: not any(t[0] == "html" and t[2].get("lang", "").strip() for t in page.tags), "language of page unknown": lambda: tag == "html" and "lang" in a,
            "language of part unknown": lambda: "lang" in a, "focus order set by hand": lambda: int(a.get("tabindex", "0")) > 0, "page reloads by itself": lambda: tag == "meta" and "refresh" in a.get("http-equiv", "").lower(),
            "zoom is blocked": lambda: tag == "meta" and bool(re.search(r"user-scalable|maximum-scale", a.get("content", ""), re.I)),
        }[rule]()

    broken = []
    for f in solution["findings"]:
        page = pages.get(f["file"])
        whole = f["rule"] in ("page without title", "page without language")
        if page is None or not any(holds(f["rule"], page, k, f["file"]) for k in lines.get((f["file"], f["line"]), [0] if whole and page.tags else [])):
            broken.append(f"{f['file']} line {f['line']} is not a case of: {f['rule']}")
    checks = [Check(name="findings", kind="evidence", passed=not broken, detail="; ".join(broken[:3]) if broken else f"all {len(solution['findings'])} found again at the line given")]

    # The other way round: faults that a plain search for tags sees have to be in the report.
    told: dict[tuple[str, str], list[int]] = {}
    for f in solution["findings"]:
        told.setdefault((f["file"], f["rule"]), []).append(f["line"])
    missed, seen = [], 0
    for name, page in pages.items():
        open_: list[tuple[str, bool]] = []
        whole = any(t[0] in ("html", "head", "body") for t in page.tags)
        want = [("page without title", 0)] if whole and not _title(page.text) else []
        if whole and not any(t[0] == "html" and t[2].get("lang", "").strip() for t in page.tags):
            want.append(("page without language", 0))
        first: set[str] = set()
        for tag, closes, a, line, _, _ in page.tags:
            if closes:
                while any(t == tag for t, _ in open_) and open_.pop()[0] != tag:
                    pass
                continue
            off = any(h for _, h in open_) or a.get("aria-hidden", "").lower() == "true" or "hidden" in a or bool(HIDES.search(a.get("style", ""))) or bool(_marks(tag, a) & hidden[name])
            if tag not in ("img", "input", "br", "hr", "meta", "link", "source", "area", "col", "wbr", "embed", "base", "track", "param"):
                open_.append((tag, off))
            if a.get("id") and a["id"] in first and tag != "symbol":
                want.append(("id", line))
            first.add(a.get("id", ""))
            if off:
                continue
            if tag == "img" and "alt" not in a and not a.get("role") and silent(a) and not a.get("aria-labelledby"):
                want.append(("image without alternative", line))
            if tag == "iframe" and silent(a) and not a.get("aria-labelledby") and not a.get("role") and not a.get("tabindex"):
                want.append(("frame without title", line))
            if re.fullmatch(r"[1-9]\d*", a.get("tabindex", "")) and level:
                want.append(("focus order set by hand", line))
            if tag in ("input", "textarea") and set(a) <= {"type", "name", "class", "value", "style", "size"} and a.get("type", "text").lower() in ("text", "email", "tel", "password", "search", "number") and not any(t == "label" for t, _ in open_[: len(open_) - (tag == "textarea")]):
                want.append(("field without label", line))
        for rule, line in want:
            seen += 1
            here = told.get((name, rule), []) if rule != "id" else told.get((name, "id used twice"), []) + told.get((name, "label points to an id used twice"), [])
            if not here or line and line not in here:
                missed.append(f"{name} line {line}: {rule}")
    checks.append(Check(name="nothing left out", kind="independent", passed=not missed, detail="; ".join(missed[:3]) if missed else f"{seen} faults that a search for tags sees are all in the report"))

    off = []
    for r in solution["contrast"]:
        a, b = sorted((_light(r["text_color"]), _light(r["background"])))
        if abs((b + 0.05) / (a + 0.05) - r["ratio"]) > 6e-5 or r["needed"] not in (3.0, 4.5):
            off.append(f"{r['text_color']} on {r['background']} has a ratio of {(b + 0.05) / (a + 0.05):.4f}, not {r['ratio']}")
    if len(ratios) and len(solution["contrast"]) != sum(f["criterion"] == "1.4.3" for f in solution["findings"]):
        off.append("a contrast has no finding, or a finding no contrast")
    checks.append(Check(name="contrast", kind="independent", passed=not off, detail="; ".join(off[:3]) if off else f"{len(solution['contrast'])} ratios computed again from their two colors"))

    count = lambda key, value, status: sum(f["status"] == status and (value is None or f[key] == value) for f in solution["findings"])  # noqa: E731
    t = solution["totals"]
    wrong = [f"the numbers of {p['file']}" for p in solution["pages"] if (p["fails"], p["look"]) != (count("file", p["file"], "fails"), count("file", p["file"], "look"))]
    wrong += [f"the numbers of {c['criterion']}" for c in solution["criteria"] if (c["fails"], c["look"]) != (count("criterion", c["criterion"], "fails"), count("criterion", c["criterion"], "look")) or (c["answer"] == "fails") != (c["fails"] > 0)]
    failed, alone = {f["criterion"] for f in solution["findings"] if f["status"] == "fails"}, sum(c["answer"] == "a person has to judge" for c in solution["criteria"])
    if [p["file"] for p in solution["pages"]] != list(files) or len(solution["criteria"]) != {"A": 31, "AA": 55}[level]:
        wrong.append("the list of pages or of criteria")
    if t != {"pages": len(files), "fails": count("", None, "fails"), "look": count("", None, "look"), "criteria_failed": len(failed), "criteria_for_a_person": alone}:
        wrong.append("the totals")
    checks.append(Check(name="numbers", kind="independent", passed=not wrong, detail=f"wrong: {', '.join(wrong[:3])}" if wrong else "every page, criterion and total counted again"))
    return checks
