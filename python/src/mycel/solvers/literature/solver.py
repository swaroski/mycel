from __future__ import annotations

from collections import Counter
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, Problem, Solver, Strict
from mycel.skills import literature, retrieval

from .check import check

SHOWN = 300


class Params(Strict):
    outcome: list[str] = Field(default_factory=list, max_length=20, description="Words for the outcome, like grip strength. Only sentences with at least one of them count")
    groups: list[str] = Field(default_factory=list, max_length=20, description="Words for the people, places or treatments that matter, like older adults or child*. Papers are then counted for each of them and each outcome, to show what nobody has studied")


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.papers = literature.read(problem.datasets["papers"])
        self.words = [w.lower().strip() for w in params.outcome if w.strip()]
        found = [(p, e) for p in self.papers for e in literature.effects(p)]
        wanted = lambda s: not self.words or any(w in s.lower() for w in self.words)  # noqa: E731
        self.effects = [e for _, e in found if isinstance(e, literature.Effect) and wanted(e.sentence)]
        self.unread = [(p, e) for p, e in found if isinstance(e, str) and wanted(e)]
        self.closest = [self.papers[i] for i, _ in retrieval.rank(problem.objective, [f"{p.title} {p.text}" for p in self.papers])[:10]]
        self.map = self._map(params.outcome, params.groups)
        self.elsewhere = len(found) - len(self.effects) - len(self.unread)


    def _map(self, outcomes: list[str], groups: list[str]) -> list[dict[str, Any]]:
        """How many papers mention each group together with each outcome."""
        rows, measured = [], {e.paper.key for e in self.effects}
        for group in filter(None, (g.strip() for g in groups)):
            for outcome in [o.strip() for o in outcomes if o.strip()] or [""]:
                both = [p for p in self.papers if all(literature.mentions(f"{p.title} {p.text}", w) for w in (group, outcome) if w)]
                rows.append({"group": group, "outcome": outcome, "papers": len(both), "with_an_effect": sum(p.key in measured for p in both), "dois": [p.key for p in both[:5]]})
        return rows


def side(e: literature.Effect) -> int:
    """Whether the whole interval lies above no effect, below it, or neither."""
    none = 1 if e.kind in literature.RATIOS else 0
    return (e.low > none) - (e.high < none)


class LiteratureFinder(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, effects: list[literature.Effect]) -> Candidate:
        rows = [{
            "study": e.paper.study, "kind": e.kind, "value": e.value, "low": e.low, "high": e.high, "level": e.level, "standard_error": round(e.error, 6), "on_log_scale": e.kind in literature.RATIOS,
            "side": side(e), "sentence": e.sentence, "title": e.paper.title, "doi": e.paper.key,
        } for e in effects]
        rows.sort(key=lambda r: (r["kind"], r["study"], r["doi"], r["value"]))
        # Several effects of one paper are not studies of their own, so each says which it is.
        many = Counter(r["study"] for r in rows if r["kind"] == "mean difference")
        count: Counter = Counter()
        earlier = []
        for r in rows:
            if r["kind"] == "mean difference":
                count[r["study"]] += 1
                label = r["study"] + (f" ({count[r['study']]})" if many[r["study"]] > 1 else "")
                earlier.append({"study": label, "difference": r["value"], "standard_error": r["standard_error"], "checked": "", "doi": r["doi"], "sentence": r["sentence"]})
        kinds = [{
            "kind": k, "effects": n, "papers": len({r["doi"] for r in rows if r["kind"] == k}),
            "above": sum(r["side"] > 0 for r in rows if r["kind"] == k), "below": sum(r["side"] < 0 for r in rows if r["kind"] == k), "unclear": sum(r["side"] == 0 for r in rows if r["kind"] == k),
        } for k, n in sorted(Counter(r["kind"] for r in rows).items(), key=lambda k: (-k[1], k[0]))]
        with_one = {r["doi"] for r in rows}
        solution = {
            "studies": rows[:SHOWN], "earlier": earlier[:SHOWN], "kinds": kinds,
            "closest": [{"study": p.study, "doi": p.key, "title": p.title} for p in data.closest],
            "map": data.map,
            "unread": [{"study": p.study, "doi": p.key, "sentence": s} for p, s in data.unread[:SHOWN]],
            "totals": {"papers": len(data.papers), "with_abstract": sum(bool(p.text) for p in data.papers), "papers_with_an_effect": len(with_one), "effects": len(rows), "unread": len(data.unread), "about_other_outcomes": data.elsewhere},
        }
        return Candidate(name=name, solution=solution, metrics={"effects": len(rows), "papers": len(data.papers), "papers_with_an_effect": len(with_one), "unread": len(data.unread)})

    def baseline(self, data: Data) -> Candidate:
        """Only the first effect in each abstract, as a quick reader would take it."""
        first = {e.paper.key: e for e in reversed(data.effects)}
        return self._candidate(data, "the first effect of each abstract", list(first.values()))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "every effect with an interval", data.effects)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.outcome, params.groups, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, t, findings = best.solution, best.solution["totals"], []
        papers = lambda n: f"{n} paper{'s' if n != 1 else ''}"  # noqa: E731
        for k in s["kinds"]:
            findings.append(Finding(status="verified", text=f"{k['kind'].capitalize()}: {k['effects']} from {papers(k['papers'])}. {k['above']} lie wholly above no effect, {k['below']} wholly below, and {k['unclear']} on both sides."))
        if both := [k["kind"] for k in s["kinds"] if k["above"] and k["below"]]:
            findings.append(Finding(status="uncertain", text=f"Effects point both ways in: {', '.join(both)}. They may measure different outcomes or compare in the other direction, so read the sentences before you call it a contradiction."))
        if t["unread"]:
            findings.append(Finding(status="uncertain", text="One more interval could not be read for certain. Its sentence is listed." if t["unread"] == 1 else f"{t['unread']} more intervals could not be read for certain. Their sentences are listed."))
        if s["map"]:
            name = lambda r: r["group"] + (f" and {r['outcome']}" if r["outcome"] else "")  # noqa: E731
            if none := [name(r) for r in s["map"] if not r["papers"]]:
                findings.append(Finding(status="uncertain", text=f"No paper here mentions {'; '.join(none[:6])}{f' and {len(none) - 6} more' if len(none) > 6 else ''}. It may be a gap in the research, or in the search and its words."))
            if few := [name(r) for r in s["map"] if r["papers"] and not r["with_an_effect"]]:
                findings.append(Finding(status="uncertain", text=f"Papers mention {'; '.join(few[:6])}{f' and {len(few) - 6} more' if len(few) > 6 else ''}, and none of them gives an effect with an interval in its abstract."))
        silent = t["papers"] - t["papers_with_an_effect"]
        if silent:
            findings.append(Finding(status="uncertain", text=f"{silent} of {t['papers']} papers give no effect with an interval in the abstract. Studies that found nothing are more often among them, so what is listed leans towards findings."))
        findings.append(Finding(status="assumption", text="The numbers are as the abstracts give them. Compare each with its paper, and write your name in the column checked, before you pool any."))
        if not t["effects"]:
            return f"None of the {t['papers']} abstracts gives an effect with an interval" + (" for this outcome." if data.words else "."), findings
        return f"{t['effects']} effects with their intervals from {t['papers_with_an_effect']} of {t['papers']} papers, each with its sentence and DOI.", findings
