from __future__ import annotations

import json
from collections import Counter, defaultdict
from math import comb
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MOST = 200_000
YES = {"yes": True, "true": True, "1": True, "ok": True, "no": False, "false": False, "0": False, "error": False}
WORDS = {
    "going_in_circles": "made the same call again and again with nothing new", "unknown_tool": "called a tool that does not exist", "missing_argument": "left out a required argument",
    "same_error_again": "repeated a call that had just failed", "ended_on_an_error": "ended right after a failed call", "expected_tool_not_used": "did not use the expected tool",
}


class Params(Strict):
    repeats: int = Field(3, ge=2, le=100, description="How many times the same call with the same output counts as going round in circles")


def yes(raw: str) -> bool:
    if raw.lower() not in YES:
        raise ValueError(f"{raw!r} is not yes or no")
    return YES[raw.lower()]


def fisher(a: int, m: int, b: int, n: int) -> float:
    """The chance of a split at least this uneven if the sign had nothing to do with failing (Fisher's exact test, two-sided)."""
    k, whole = a + b, comb(m + n, a + b)
    ways = [comb(m, i) * comb(n, k - i) for i in range(max(0, k - n), min(k, m) + 1)]
    mine = comb(m, a) * comb(n, b)
    return sum(w for w in ways if w <= mine) / whole


class Data:
    def __init__(self, problem: Problem, params: Params):
        files, self.params = problem.datasets, params
        rows = tables.read(files["calls"], {"run": tables.text, "tool": tables.text, "ok": yes}, {"step": tables.whole, "agent": tables.text, "input": tables.text, "output": tables.text, "seconds": tables.positive, "tokens": tables.positive})
        if len(rows) > MOST:
            raise TooLarge(f"There are {len(rows):,} calls, and this solver takes {MOST:,}. Send fewer runs.")
        self.runs: dict[str, list[Any]] = defaultdict(list)
        for r in rows:
            self.runs[r["run"]].append(r)
        for calls in self.runs.values():
            if all(c["step"] is not None for c in calls):
                calls.sort(key=lambda c: c["step"])
        self.count = len(rows)
        self.has_output = any(r["output"] is not None for r in rows)
        self.ended, self.tools, self.expected = {}, None, defaultdict(list)
        if "runs" in files:
            self.ended = {r["run"]: r["passed"] for r in tables.read(files["runs"], {"run": tables.text, "passed": yes}, {"task": tables.text})}
        if "tools" in files:
            self.tools = {r["tool"]: [a.strip() for a in (r["arguments"] or "").split(";") if a.strip()] for r in tables.read(files["tools"], {"tool": tables.text}, {"arguments": tables.text})}
        if "expected" in files:
            for r in tables.read(files["expected"], {"run": tables.text, "tool": tables.text}):
                if r["run"] not in self.runs and r["run"] not in self.ended:
                    raise NeedsInput(f"expected line {r.line}: there is no run called {r['run']}.")
                if r["tool"] not in self.expected[r["run"]]:
                    self.expected[r["run"]].append(r["tool"])


class AgentReview(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _problems(self, d: Data) -> tuple[list[dict[str, Any]], set[int]]:
        """What went wrong, and the lines of the calls that brought nothing."""
        found, wasted = [], set()

        def add(run: str, problem: str, tool: str, calls: list[Any], detail: str) -> None:
            found.append({"run": run, "problem": problem, "tool": tool, "calls": len(calls), "lines": [c.line for c in calls], "detail": detail})

        for run in [*d.runs, *(r for r in d.expected if r not in d.runs)]:
            calls = d.runs.get(run, [])
            streak: list[Any] = []
            for c in [*calls, None]:
                same = c is not None and streak and all(c[k] == streak[-1][k] for k in ("tool", "input", "output", "ok"))
                if same:
                    streak.append(c)
                    continue
                if len(streak) >= d.params.repeats and streak[0]["ok"]:
                    add(run, "going_in_circles", streak[0]["tool"], streak, f"the same call {len(streak)} times in a row" + (", with the same output" if d.has_output else ""))
                    wasted |= {x.line for x in streak[1:]}
                if len(streak) >= 2 and not streak[0]["ok"]:
                    add(run, "same_error_again", streak[0]["tool"], streak, f"the same call failed {len(streak)} times in a row")
                    wasted |= {x.line for x in streak[1:]}
                streak = [c] if c is not None else []
            if d.tools is not None:
                strange: dict[str, list[Any]] = defaultdict(list)
                for c in calls:
                    if c["tool"] not in d.tools:
                        strange[c["tool"]].append(c)
                        continue
                    if lacking := self._lacking(c["input"], d.tools[c["tool"]]):
                        add(run, "missing_argument", c["tool"], [c], f"without {', '.join(lacking)}")
                for tool, theirs in strange.items():
                    add(run, "unknown_tool", tool, theirs, f"{tool} is not in the list of tools")
                    wasted |= {c.line for c in theirs}
            if calls and not calls[-1]["ok"]:
                add(run, "ended_on_an_error", calls[-1]["tool"], [calls[-1]], "the last call failed, and nothing came after it")
            used = Counter(c["tool"] for c in calls)
            for tool in d.expected.get(run, []):
                if not used[tool]:
                    others = [t for t, _ in used.most_common() if t not in d.expected[run]]
                    add(run, "expected_tool_not_used", tool, [], f"it used {', '.join(others[:3])} instead" if others else "it used no other tool either")
        return found, wasted

    @staticmethod
    def _lacking(text: str | None, required: list[str]) -> list[str]:
        if not required:
            return []
        try:
            given = json.loads(text or "")
        except ValueError:
            given = None
        return [a for a in required if a not in given] if isinstance(given, dict) else required

    def _signs(self, d: Data, problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
        known = {r for r in d.ended if r in d.runs or r in d.expected}
        failed, passed = ([r for r in known if d.ended[r] is ok] for ok in (False, True))
        if not failed or not passed:
            return []
        having: dict[str, set[str]] = defaultdict(set)
        for p in problems:
            having[p["problem"]].add(p["run"])
        rows = []
        for sign, runs in sorted(having.items()):
            a, b = sum(r in runs for r in failed), sum(r in runs for r in passed)
            if a + b:
                rows.append({"sign": sign, "failed_with": a, "failed_runs": len(failed), "passed_with": b, "passed_runs": len(passed), "p": fisher(a, len(failed), b, len(passed))})
        rows.sort(key=lambda r: (r["p"], r["sign"]))
        top = 0.0
        for i, r in enumerate(rows):  # Holm's correction for looking at several signs
            top = max(top, min(1.0, r["p"] * (len(rows) - i)))
            r["p_adjusted"] = top
        return rows

    def _candidate(self, d: Data, name: str, problems: list[dict[str, Any]], wasted: set[int]) -> Candidate:
        every = [c for calls in d.runs.values() for c in calls]
        tools = []
        for tool, n in Counter(c["tool"] for c in every).most_common():
            bad = sum(c["tool"] == tool and not c["ok"] for c in every)
            tools.append({"tool": tool, "calls": n, "failed": bad, "failure_rate": round(bad / n, 4), "runs": len({c["run"] for c in every if c["tool"] == tool})})
        signs = self._signs(d, problems)
        cost = lambda k: {"wasted": sum(c[k] or 0 for c in every if c.line in wasted), "all": sum(c[k] or 0 for c in every)}  # noqa: E731
        solution = {"problems": problems, "tools": tools, "signs": signs, "wasted_lines": sorted(wasted), "seconds": cost("seconds"), "tokens": cost("tokens")}
        metrics = {
            "runs": len({*d.runs, *d.ended}), "calls": d.count, "runs_with_a_problem": len({p["run"] for p in problems}), "failed_calls": sum(not c["ok"] for c in every),
            "wasted_calls": len(wasted), "wasted_share": round(len(wasted) / d.count, 4), "signs_that_stand_out": sum(s["p_adjusted"] < 0.05 and s["failed_with"] * s["passed_runs"] > s["passed_with"] * s["failed_runs"] for s in signs),
        }
        return Candidate(name=name, solution=solution, metrics=metrics)

    def baseline(self, d: Data) -> Candidate:
        ends = [p for p in self._problems(d)[0] if p["problem"] == "ended_on_an_error"]
        return self._candidate(d, "only runs that end on an error", ends, set())

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "every rule", *self._problems(data))]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.repeats, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s = best.metrics, best.solution
        kinds = Counter(p["problem"] for p in s["problems"])
        text = f"{m['runs_with_a_problem']} of {m['runs']} runs show a problem." if kinds else f"None of the {m['runs']} runs shows a problem these rules know."
        if m["wasted_calls"]:
            text += f" {m['wasted_calls']} of {m['calls']} calls ({m['wasted_share']:.1%}) brought nothing new."
        findings = []
        for kind, n in kinds.most_common():
            runs = list(dict.fromkeys(p["run"] for p in s["problems"] if p["problem"] == kind))
            findings.append(Finding(status="verified", text=f"{len(runs)} run{'s' if len(runs) > 1 else ''} {WORDS[kind]}, for example {', '.join(runs[:3])}."))
        for r in s["signs"]:
            if r["p_adjusted"] < 0.05 and r["failed_with"] * r["passed_runs"] > r["passed_with"] * r["failed_runs"]:
                findings.append(Finding(status="uncertain", text=f"{r['failed_with']} of {r['failed_runs']} failed runs and {r['passed_with']} of {r['passed_runs']} passed ones {WORDS[r['sign']]} (p = {r['p_adjusted']:.2g}). The two go together, and which causes which is open."))
        if s["signs"] and not m["signs_that_stand_out"]:
            findings.append(Finding(status="uncertain", text="No problem is so much more common in failed runs that chance can be ruled out."))
        if worst := max((t for t in s["tools"] if t["calls"] >= 5), key=lambda t: t["failure_rate"], default=None):
            if worst["failed"]:
                findings.append(Finding(status="verified", text=f"{worst['tool']} fails most often: {worst['failed']} of {worst['calls']} calls."))
        if s["tokens"]["wasted"]:
            findings.append(Finding(status="verified", text=f"The calls that brought nothing took {s['tokens']['wasted']:,.0f} of {s['tokens']['all']:,.0f} tokens."))
        if not data.ended:
            findings.append(Finding(status="assumption", text="Nothing says how the runs ended, so problems could not be compared with success."))
        return text, findings
