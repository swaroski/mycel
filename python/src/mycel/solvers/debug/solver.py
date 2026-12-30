from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MOST_RUNS, MOST_CALLS, MOST_PAIRS = 50, 500, 3_000_000
YES = {"yes": True, "true": True, "1": True, "ok": True, "no": False, "false": False, "0": False, "error": False}
KINDS = ("skipped", "extra", "argument", "error", "result")


class Params(Strict):
    run: str = Field("", max_length=200, description="The failed run to explain. Can be left out when only one run failed")


def yes(raw: str) -> bool:
    if raw.lower() not in YES:
        raise ValueError(f"{raw!r} is not yes or no")
    return YES[raw.lower()]


def given(text: str | None) -> dict[str, str]:
    """The arguments of a call by name. Text that is not a JSON object is one argument."""
    try:
        raw = json.loads(text or "{}")
    except ValueError:
        raw = None
    if not isinstance(raw, dict):
        return {"input": " ".join((text or "").split())}
    out: dict[str, str] = {}
    todo = list(raw.items())
    while todo:
        name, value = todo.pop()
        if isinstance(value, dict) and value:
            todo += [(f"{name}.{k}", v) for k, v in value.items()]
        else:
            out[name] = " ".join(value.split()) if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return out


def apart(a: Any, b: Any) -> int:
    """How far two steps are from each other, in thousandths. Steps of different tools never match."""
    x, y = a.given, b.given
    names = x.keys() | y.keys()
    return round(400 * sum(x.get(n) != y.get(n) for n in names) / len(names)) if names else 0


class Step:
    def __init__(self, row: Any):
        self.line, self.tool, self.ok, self.given, self.output = row.line, row["tool"], row["ok"], given(row["input"]), " ".join((row["output"] or "").split())


def match(a: list[Step], b: list[Step]) -> tuple[int, list[int | None]]:
    """Pairs the steps of two runs in order, at the least cost. A step without a partner costs 1000."""
    best = [[1000 * j for j in range(len(b) + 1)]]
    for i, x in enumerate(a):
        row = [1000 * (i + 1)]
        for j, y in enumerate(b):
            pair = best[i][j] + apart(x, y) if x.tool == y.tool else 1 << 40
            row.append(min(pair, best[i][j + 1] + 1000, row[j] + 1000))
        best.append(row)
    out: list[int | None] = [None] * len(a)
    i, j = len(a), len(b)
    while i and j:
        if a[i - 1].tool == b[j - 1].tool and best[i][j] == best[i - 1][j - 1] + apart(a[i - 1], b[j - 1]):
            i, j = i - 1, j - 1
            out[i] = j
        elif best[i][j] == best[i - 1][j] + 1000:
            i -= 1
        else:
            j -= 1
    return best[-1][-1], out


class Data:
    def __init__(self, problem: Problem, params: Params):
        ended = {}
        for r in tables.read(problem.datasets["runs"], {"run": tables.text, "passed": yes}):
            if ended.setdefault(r["run"], r["passed"]) != r["passed"]:
                raise NeedsInput(f"Line {r.line} of runs says something else about {r['run']} than an earlier line.")
        rows: dict[str, list[Any]] = defaultdict(list)
        for r in tables.read(problem.datasets["calls"], {"run": tables.text, "tool": tables.text, "ok": yes}, {"step": tables.whole, "input": tables.text, "output": tables.text}):
            rows[r["run"]].append(r)
        for calls in rows.values():
            if all(c["step"] is not None for c in calls):
                calls.sort(key=lambda c: c["step"])
        failed = [n for n, ok in ended.items() if not ok]
        if params.run and params.run not in failed:
            raise NeedsInput(f"{params.run} is not a failed run in runs. The failed ones are {', '.join(failed[:10]) or 'none'}.")
        if not params.run and len(failed) != 1:
            raise NeedsInput(f"Say which run to explain in the parameter `run`: {', '.join(failed[:10])}." if failed else "No run in runs has failed, so there is nothing to explain.")
        self.name = params.run or failed[0]
        if self.name not in rows:
            raise NeedsInput(f"There are no calls of {self.name}.")
        self.good = [n for n, ok in ended.items() if ok and n in rows]
        if len(self.good) < 2:
            raise NeedsInput("At least 2 good runs of the same task are needed, and 3 or more are better. With one, nobody can tell a mistake from normal variety.")
        if len(self.good) > MOST_RUNS or any(len(rows[n]) > MOST_CALLS for n in [self.name, *self.good]) or len(rows[self.name]) * sum(len(rows[n]) for n in self.good) > MOST_PAIRS:
            raise TooLarge(f"This solver takes {MOST_RUNS} good runs of {MOST_CALLS} calls, and {MOST_PAIRS:,} pairs of steps in all. Keep the good runs that are most like the failed one.")
        self.steps = {n: [Step(r) for r in rows[n]] for n in [self.name, *self.good]}


class AgentDebugger(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _causes(self, d: Data, partner: dict[str, list[int | None]]) -> list[dict[str, Any]]:
        mine, n, found = d.steps[d.name], len(d.good), []

        def add(at: int, kind: str, tool: str, what: str, here: str, there: str, agree: int, compared: int) -> None:
            found.append({"step": at + 1, "line": mine[at].line if at < len(mine) else None, "kind": kind, "tool": tool, "what": what, "here": here[:300], "there": there[:300], "agree": agree, "compared": compared})

        # Steps of good runs that the failed one has no partner for, by the place where they are missing.
        gaps: dict[tuple[int, str], set[str]] = defaultdict(set)
        for run in d.good:
            place = {j: i for i, j in enumerate(partner[run]) if j is not None}
            at = 0
            for j, s in enumerate(d.steps[run]):
                if j in place:
                    at = place[j] + 1
                else:
                    gaps[at, s.tool].add(run)
        for (at, tool), runs in sorted(gaps.items()):
            if 2 * len(runs) > n:
                add(at, "skipped", tool, "", "", tool, len(runs), n)
        spare = [{s.tool for j, s in enumerate(d.steps[run]) if j not in set(partner[run])} for run in d.good]
        for i, s in enumerate(mine):
            same = [d.steps[run][partner[run][i]] for run in d.good if partner[run][i] is not None]
            # A spare call that most good runs make too, at some other place, is normal variety.
            if not same and 2 * (without := sum(s.tool not in tools for tools in spare)) > n:
                add(i, "extra", s.tool, "", s.tool, "", without, n)
            if len(same) < 2:
                continue
            sides = [("argument", k, s.given.get(k, ""), [x.given.get(k, "") for x in same]) for k in sorted(s.given.keys() | {k for x in same for k in x.given})]
            if not s.ok and all(x.ok for x in same):
                sides.append(("error", "", s.output or "it failed", ["it worked"] * len(same)))
            else:
                sides.append(("result", "", s.output, [x.output for x in same]))
            for kind, what, here, theirs in sides:
                usual, agree = Counter(theirs).most_common(1)[0]
                if here not in theirs and 2 * agree > len(theirs):
                    add(i, kind, s.tool, what, here, usual, agree, len(theirs))
        found.sort(key=lambda c: (c["step"], KINDS.index(c["kind"]), c["tool"], c["what"]))
        root: list[int] = []
        for k, c in enumerate(found):
            why = next((e for e in range(k) if self._explains(found[e], c, mine)), None)
            c["because_of"], c["leads_to"] = 0 if why is None else found[why]["step"], 0
            root.append(k if why is None else root[why])
            if why is not None:
                found[root[k]]["leads_to"] += 1
        found.sort(key=lambda c: (c["because_of"] > 0, -c["agree"] / c["compared"], c["step"], KINDS.index(c["kind"]), c["tool"], c["what"]))
        return [{"rank": k + 1, **c} for k, c in enumerate(found)]

    @staticmethod
    def _explains(e: dict[str, Any], c: dict[str, Any], mine: list[Step]) -> bool:
        """Whether an earlier difference accounts for a later one."""
        if e["step"] == c["step"]:
            return e["kind"] == "argument" and c["kind"] in ("error", "result")
        if c["kind"] == "argument":  # the odd value came from an odd answer, or was odd before
            value = c["here"]
            return len(value) >= 3 and ((e["kind"] in ("error", "result") and value in mine[e["step"] - 1].output) or (e["kind"] == "argument" and value == e["here"]))
        return c["kind"] in ("extra", "skipped") and e["kind"] in ("error", "result", "extra") and e["step"] == c["step"] - 1

    def _candidate(self, d: Data, name: str, causes: list[dict[str, Any]], path: list[dict[str, Any]], costs: list[dict[str, Any]]) -> Candidate:
        solution = {"method": name, "run": d.name, "causes": causes, "path": path, "good_runs": costs, "left_at": min((c["step"] for c in causes), default=0)}
        metrics = {"steps": len(d.steps[d.name]), "good_runs": len(d.good), "causes": len(causes), "first_step": solution["left_at"], "unexplained": sum(not c["because_of"] for c in causes)}
        return Candidate(name=name, solution=solution, metrics=metrics)

    def baseline(self, d: Data) -> Candidate:
        mine = d.steps[d.name]
        last = next((i for i in reversed(range(len(mine))) if not mine[i].ok), None)
        causes = [] if last is None else [{"rank": 1, "step": last + 1, "line": mine[last].line, "kind": "error", "tool": mine[last].tool, "what": "", "here": mine[last].output, "there": "", "agree": 0, "compared": 0, "because_of": 0, "leads_to": 0}]
        return self._candidate(d, "the last error", causes, [], [])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        mine, partner, costs = data.steps[data.name], {}, []
        for run in data.good:
            cost, partner[run] = match(mine, data.steps[run])
            costs.append({"run": run, "steps": len(data.steps[run]), "distance": cost})
        path = [{"step": i + 1, "line": s.line, "tool": s.tool, "matched": {run: data.steps[run][partner[run][i]].line for run in data.good if partner[run][i] is not None}} for i, s in enumerate(mine)]
        return [self._candidate(data, "compared with good runs", self._causes(data, partner), path, costs)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, findings = best.solution, []
        short = lambda t: repr(t[:80] + ("..." if len(t) > 80 else "")) if t else "nothing"  # noqa: E731
        for c in s["causes"][:6]:
            where = f"step {c['step']}" + (f" (line {c['line']})" if c["line"] else "")
            text = {
                "skipped": f"Before {where} the run left out {c['tool']}, which {c['agree']} of {c['compared']} good runs call there.",
                "extra": f"At {where} it called {c['tool']}. No good run does so there, and {c['agree']} of {c['compared']} have no such call to spare anywhere.",
                "argument": f"At {where} it gave {c['tool']} {c['what']} = {short(c['here'])}, and {c['agree']} of {c['compared']} good runs gave {short(c['there'])}.",
                "error": f"At {where} {c['tool']} failed with {short(c['here'])}, and worked in all {c['compared']} good runs.",
                "result": f"At {where} {c['tool']} answered {short(c['here'])}, and {c['agree']} of {c['compared']} good runs got {short(c['there'])}.",
            }[c["kind"]]
            findings.append(Finding(status="estimate" if c["because_of"] else "verified", text=f"{c['rank']}. {text}" + (f" Step {c['because_of']} explains this." if c["because_of"] else f" {c['leads_to']} later differences trace back to this." if c["leads_to"] > 1 else "")))
        if len(s["causes"]) > 6:
            findings.append(Finding(status="verified", text=f"{len(s['causes']) - 6} more differences are in the table of causes."))
        if len(data.good) < 5:
            findings.append(Finding(status="uncertain", text=f"With {len(data.good)} good runs, something that is only rare can look like a mistake."))
        if last := baseline.solution["causes"]:
            findings.append(Finding(status="verified", text=f"The last call that failed is at step {last[0]['step']}."))
        findings.append(Finding(status="assumption", text="All runs had the same task. A difference is a place to look, and running again with only that changed would prove it."))
        if not s["causes"]:
            return f"{s['run']} made the same calls as the good runs, with the same results. What went wrong is outside the calls, for example in the final answer.", findings
        top = s["causes"][0]
        what = {"skipped": f"it left out {top['tool']}", "extra": f"it called {top['tool']}, which no good run does there", "argument": f"it gave {top['tool']} another {top['what']}", "error": f"{top['tool']} failed", "result": f"{top['tool']} gave another answer to the same question"}[top["kind"]]
        return f"{s['run']} left the path of the good runs at step {s['left_at']}. The most likely cause is at step {top['step']}, where {what}.", findings
