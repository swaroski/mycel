from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge

from . import page as pages
from . import rules
from .check import check

MOST_PAGES, MOST_BYTES = 500, 20 << 20


class Params(Strict):
    level: Literal["A", "AA"] = Field("AA", description="The level of WCAG 2.2 to look at. AA includes A, and is what most laws ask for")


def read(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


class Data:
    def __init__(self, problem: Problem, params: Params):
        folder = Path(problem.datasets["pages"])
        if not folder.is_dir():
            raise NeedsInput("Give pages as a folder with the HTML files and the style sheets they use.")
        files = sorted(p for p in folder.iterdir() if p.is_file())
        self.inner = sorted(p.name for p in folder.iterdir() if p.is_dir() and any(q.suffix.lower() in (".html", ".htm") for q in p.rglob("*")))
        found = [p for p in files if p.suffix.lower() in (".html", ".htm", ".xhtml")]
        if not found:
            raise NeedsInput(f"{folder.name} has no HTML files." + (" The files in the folders inside it are not read. Put them side by side." if self.inner else ""))
        if len(found) > MOST_PAGES or sum(p.stat().st_size for p in files if p.suffix.lower() in (".html", ".htm", ".xhtml", ".css")) > MOST_BYTES:
            raise TooLarge(f"There are {len(found)} pages, and this solver takes {MOST_PAGES} and {MOST_BYTES >> 20} MB. Pages made from one template have the same faults, so give one of each kind.")
        self.levels = {"A"} if params.level == "A" else {"A", "AA"}
        self.level = {c: level for c, level, _ in rules.CRITERIA}
        self.text = {p.name: read(p) for p in found}
        self.sheets = {p.name: read(p) for p in files if p.suffix.lower() == ".css"}
        self.away: dict[str, list[str]] = {}  # style sheets a page uses that are not in the folder
        self.scripts = sum("<script" in t.lower() for t in self.text.values())
        self.measured = self.unsure = self.unread = 0

    def styles(self, name: str, page: pages.Page) -> list[pages.Rule]:
        found: list[pages.Rule] = []
        for n in page.nodes:
            if n.tag == "style" and not any(a.tag in ("template", "svg") for a in n.up()):
                text = "".join(c for c in n.children if isinstance(c, str))
            elif n.tag == "link" and "stylesheet" in n.get("rel").lower().split() and n.get("href") and "print" not in n.get("media"):
                file = re.split(r"[?#]", n.get("href"))[0].rpartition("/")[2]
                if file not in self.sheets:
                    self.away.setdefault(name, []).append(n.get("href"))
                    continue
                text = self.sheets[file]
            else:
                continue
            if m := re.search(r"@import\s+(?:url\()?[\"']?([^\"')\s;]+)", text):
                self.away.setdefault(name, []).append(m[1])
            more, lost = pages.sheet(text, len(found))
            found += more
            self.unread += lost
        return found


class AccessibilityAuditor(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, found: list[dict[str, Any]], ratios: list[dict[str, Any]]) -> Candidate:
        found = sorted((f for f in found if f["level"] in data.levels), key=lambda f: (f["file"], f["line"], f["rule"]))
        count = lambda key, value, status: sum(f[key] == value and f["status"] == status for f in found)  # noqa: E731
        judged = {c for c, _ in rules.RULES.values()}
        criteria = []
        for c, level, title in rules.CRITERIA:
            if level in data.levels:
                fails, look = count("criterion", c, "fails"), count("criterion", c, "look")
                answer = "fails" if fails else "look at the places found" if look else "no fault in what can be read" if c in judged else "a person has to judge"
                criteria.append({"criterion": c, "name": title, "level": level, "answer": answer, "fails": fails, "look": look})
        totals = {"pages": len(data.text), "fails": sum(f["status"] == "fails" for f in found), "look": sum(f["status"] == "look" for f in found), "criteria_failed": sum(c["fails"] > 0 for c in criteria), "criteria_for_a_person": sum(c["answer"] == "a person has to judge" for c in criteria)}
        solution = {
            "findings": found, "contrast": ratios if "AA" in data.levels else [], "criteria": criteria,
            "pages": [{"file": f, "fails": count("file", f, "fails"), "look": count("file", f, "look")} for f in data.text], "totals": totals,
        }
        return Candidate(name=name, solution=solution, metrics=dict(totals), score=-float(len(found)))

    def _finding(self, data: Data, file: str, line: int, rule: str, what: str, element: str) -> dict[str, Any]:
        criterion, status = rules.RULES[rule]
        return {"file": file, "line": line, "criterion": criterion, "level": data.level[criterion], "status": status, "rule": rule, "what": what, "element": element}

    def baseline(self, data: Data) -> Candidate:
        """What a search for words in an editor finds."""
        found = []
        for file, text in data.text.items():
            for number, line in enumerate(text.splitlines(), 1):
                found += [self._finding(data, file, number, "image without alternative", "No alt in this line.", m[0][:120]) for m in re.finditer(r"<img\b[^>]*>", line, re.I) if "alt=" not in m[0].lower()]
            if not re.search(r"<title>\s*\S", text, re.I):
                found.append(self._finding(data, file, 1, "page without title", "No title found.", ""))
            if not re.search(r"<html[^>]*\blang=", text, re.I):
                found.append(self._finding(data, file, 1, "page without language", "No lang found.", ""))
        return self._candidate(data, "search for words", found, [])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        found, ratios = [], []
        data.measured = data.unsure = data.unread = 0
        data.away = {}
        for file, text in data.text.items():
            page = pages.Page(text)
            pages.dress(page, data.styles(file, page))
            tag = lambda n: ("<" + n.tag + "".join(f' {k}="{v[:40]}"' for k, v in reversed(n.attrs.items()) if k != "style") + ">")[:120]  # noqa: E731
            found += [self._finding(data, file, n.line, rule, what, tag(n)) for rule, n, what in rules.look(page)]
            for n, seen in rules.contrast(page) if file not in data.away else ():
                if seen is None:
                    data.unsure += 1
                    continue
                data.measured += 1
                a, b = pages.color(seen["text"]), pages.color(seen["background"])
                rate = pages.ratio(a, b)  # type: ignore[arg-type]
                if rate < seen["needed"]:
                    same = seen["text"] == seen["background"]
                    said = "The text has the color of what is behind it. It is hidden on purpose, or unreadable." if same else f"{seen['text']} on {seen['background']} has a contrast of {int(rate * 100) / 100:g} to 1, and {seen['needed']:g} is needed."
                    found.append(self._finding(data, file, n.line, "text in the color of its background" if same else "contrast too low", said, tag(n)))
                    ratios.append({"file": file, "line": n.line, "text_color": seen["text"], "background": seen["background"], "ratio": round(rate, 4), "needed": seen["needed"]})
        return [self._candidate(data, "every rule on every element", found, ratios)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution, params.level)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s = best.metrics, best.solution
        findings = []
        for rule, n in Counter(f["rule"] for f in s["findings"] if f["status"] == "fails").most_common(6):
            first = next(f for f in s["findings"] if f["rule"] == rule)
            findings.append(Finding(status="verified", text=f"{rule.capitalize()} ({first['criterion']}): {n} time{'s' if n > 1 else ''}, first in {first['file']} line {first['line']}. {first['what']}"))
        if m["look"]:
            named = ", ".join(f"{rule} ({n})" for rule, n in Counter(f["rule"] for f in s["findings"] if f["status"] == "look").most_common(5))
            findings.append(Finding(status="uncertain", text=f"These may be fine, and somebody has to look: {named}."))
        findings.append(Finding(status="verified", text=f"A search for missing alt, title and lang finds {baseline.metrics['fails']} of the {m['fails']} faults."))
        if "AA" in data.levels:
            if data.away:
                first = next(iter(data.away))
                findings.append(Finding(status="uncertain", text=f"Contrast was not checked on {len(data.away)} of {m['pages']} pages, since they use style sheets that are not in the folder. {first} asks for {data.away[first][0][:100]}."))
            findings.append(Finding(status="estimate", text=f"Contrast was worked out for {data.measured} pieces of text from the colors in the files. For {data.unsure} more, a picture, a gradient or a shadow behind the text means that somebody has to look."))
        if data.unread:
            findings.append(Finding(status="uncertain", text=f"{data.unread} style rules that set a color have a selector this solver cannot follow, so some colors may be wrong."))
        if data.scripts:
            findings.append(Finding(status="uncertain", text=f"{data.scripts} pages have scripts. What they add or change was not seen."))
        if data.inner:
            findings.append(Finding(status="uncertain", text=f"HTML files in the folders {', '.join(data.inner[:5])} were not read."))
        alone = [f"{c['criterion']} {c['name']}" for c in s["criteria"] if c["answer"] == "a person has to judge"]
        findings.append(Finding(status="unverified", text=f"Nothing here says whether the pages meet these {len(alone)} criteria. A person has to judge them, with a keyboard and a screen reader: {', '.join(alone)}."))
        findings.append(Finding(status="uncertain", text="For the other criteria only a part can be read from the files. An alt text that is there can still be wrong, for example."))
        return f"Finds {m['fails']} faults on {m['pages']} page{'s' if m['pages'] > 1 else ''}, against {m['criteria_failed']} criteria of WCAG 2.2 up to level {max(data.levels)}. {m['look']} more places need a look.", findings
