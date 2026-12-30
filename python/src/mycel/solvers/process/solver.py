from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from statistics import median
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from .check import check
from .model import Arc, Event, arcs, best_map, broken, said

MAX_EVENTS, MAX_STEPS = 300_000, 300
CONNECTIONS = 20
PATHS, BROKEN = 20, 200  # listed
RULES = {"required": 1, "never": 1, "once": 1, "before": 2, "followed_by": 2, "other_person": 2}
DAY = 86_400
TIME = re.compile(r"(\d{4}-\d\d-\d\d)(?:[ T]+(\d\d:\d\d(?::\d\d)?)(?:[.,](\d+))?\s*(Z|[+-]\d\d:?\d\d)?)?")


class Params(Strict):
    ends: list[str] | None = Field(None, description="The steps that finish a case. A case with none of them is still open. Left out, every case counts as finished")


def moment(raw: str) -> tuple[float, bool]:
    """Seconds, and whether a time zone was given."""
    found = TIME.fullmatch(raw)
    try:
        if not found:
            raise ValueError
        day, clock, part, zone = found.groups()
        at = dt.datetime.fromisoformat(f"{day} {clock or '00:00'}")
        ahead = 0 if zone in (None, "Z") else int(zone[0] + "1") * (int(zone[1:3]) * 3600 + int(zone[-2:]) * 60)
    except ValueError:
        raise ValueError(f"{raw!r} is not a time like 2025-03-31 14:05") from None
    return at.replace(tzinfo=dt.timezone.utc).timestamp() + float(f"0.{part or 0}") - ahead, zone is not None


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.most = constraints.at_most(problem).get("connections", CONNECTIONS)
        rows = tables.read(problem.datasets["events"], {"case": tables.text, "activity": tables.text, "time": moment}, {"resource": tables.text})
        if len(rows) > MAX_EVENTS:
            raise TooLarge(f"There are {len(rows):,} events, and this solver takes {MAX_EVENTS:,}. Take a shorter period, with whole cases.")
        self.steps, ask = sorted({r["activity"] for r in rows}), []
        if len(self.steps) > MAX_STEPS:
            raise TooLarge(f"There are {len(self.steps):,} different activities, and this solver takes {MAX_STEPS}. Leave out numbers and names in the activity, or group them.")
        if len({r["time"][1] for r in rows}) > 1:
            ask.append("Some times have a time zone and some do not. Give all of them the same way.")
        if unknown := sorted(set(params.ends or []) - set(self.steps)):
            ask.append(f"`ends` names {', '.join(unknown)}, which does not occur in the events.")
        timed = {r["activity"] for r in rows if r["time"][0] % DAY}
        # Only a date is known of a step that always happens at midnight, when others do not.
        self.dated = [s for s in self.steps if s not in timed] if timed else []
        cases, seen = defaultdict(list), set()
        for r in rows:
            if (key := (r["case"], r["activity"], r["time"][0], r["resource"])) not in seen:
                seen.add(key)
                at = r["time"][0]
                cases[r["case"]].append(Event(r["activity"], at, at + (DAY - 1 if r["activity"] in self.dated else 0), r["resource"]))
        self.doubles, self.people = len(rows) - len(seen), any(r["resource"] for r in rows)
        # Python sorts keep the order of the file among equal times.
        self.cases = {c: sorted(events, key=lambda e: e.early) for c, events in cases.items()}
        self.last = max(e.early for events in self.cases.values() for e in events)
        self.finished = [c for c, events in self.cases.items() if params.ends is None or any(e.step in params.ends for e in events)]
        self.rules = self._rules(problem, ask)
        if not self.finished and not ask:
            ask.append("No case has one of the steps in `ends`, so there is no finished case to learn from.")
        if ask:
            raise NeedsInput(ask[:5])
        self.finished.sort(key=lambda c: (self.cases[c][0].early, c))
        self.path = {c: tuple(e.step for e in self.cases[c]) for c in self.finished}

    def _rules(self, problem: Problem, ask: list[str]) -> list[tuple[str, str, str | None, float | None]]:
        if not problem.datasets.get("rules"):
            return []
        rules = []
        for r in tables.read(problem.datasets["rules"], {"rule": tables.text, "activity": tables.text}, {"other": tables.text, "hours": tables.positive}):
            rule, step, other, hours = r["rule"].lower(), r["activity"], r["other"], r["hours"]
            if rule not in RULES:
                ask.append(f"Line {r.line} of the rules: {rule!r} is not one of {', '.join(RULES)}.")
            elif (RULES[rule] == 2) != (other is not None) or step == other:
                ask.append(f"Line {r.line} of the rules: {rule} needs {'two different activities, in activity and other' if RULES[rule] == 2 else 'one activity, and nothing in other'}.")
            elif hours is not None and rule != "followed_by":
                ask.append(f"Line {r.line} of the rules: only followed_by can have hours.")
            elif rule == "other_person" and not self.people:
                ask.append(f"Line {r.line} of the rules needs to know who did each step. Add the column resource to the events.")
            elif rule != "never" and (unknown := {step, other} - {None, *self.steps}):
                ask.append(f"Line {r.line} of the rules: {', '.join(sorted(unknown))} does not occur in the events. Check the spelling.")
            else:
                rules.append((rule, step, other, hours))
        return rules


class ProcessMiner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        data = Data(problem, params)
        fewest = min(len(arcs(p)) for p in data.path.values())
        if fewest > data.most:
            raise Infeasible([f"With {data.most:g} connections, the map cannot show one case from start to end. The simplest case needs {fewest}."], [Check(name="infeasible", kind="constraint", passed=True, detail="counted from the events")])
        self._measure(data)
        return data

    def _measure(self, data: Data) -> None:
        """All that does not depend on the map."""
        paths = data.paths = Counter(data.path.values())
        waits, users = defaultdict(list), defaultdict(set)
        for c in data.finished:
            for a, b in zip(data.cases[c], data.cases[c][1:]):
                waits[a.step, b.step].append(b.early - a.early)
                users[a.step, b.step].add(c)
        took = {c: data.cases[c][-1].early - data.cases[c][0].early for c in data.finished}
        total = sum(took.values())
        data.total, data.usual = total, median(took.values())
        data.connections = [{
            "from": a, "to": b, "times": len(w), "cases": len(users[a, b]), "median_hours": round(usual / 3600, 2), "hours": round(sum(w) / 3600, 2), "share": round(sum(w) / total, 4) if total else 0.0,
            "above_usual_hours": round(sum(max(0.0, x - usual) for x in w) / 3600, 2),
        } for (a, b), w in waits.items() for usual in (median(w),)]
        data.connections.sort(key=lambda r: (-r["hours"], r["from"], r["to"]))
        data.table, data.again = [], {}
        by = defaultdict(list)
        for p, n in paths.items():
            for s in set(p):
                by[s].append((p, n))
        for s in data.steps:
            at = {c: [e.early for e in data.cases[c] if e.step == s] for c in data.finished if s in data.path[c]}
            again = data.again[s] = {c for c, x in at.items() if len(x) > 1}
            data.table.append({
                "activity": s, "times": sum(map(len, at.values())), "cases": len(at), "first": sum(n for p, n in by[s] if p[0] == s), "last": sum(n for p, n in by[s] if p[-1] == s), "repeated_in": len(again),
                "loop_hours": round(sum(at[c][-1] - at[c][0] for c in again) / 3600, 2), "case_hours_repeated": round(median(took[c] for c in again) / 3600, 2) if again else None,
                "case_hours_once": round(median(took[c] for c in at if len(at[c]) == 1) / 3600, 2) if len(again) < len(at) else None,
            })
        hours, usual = defaultdict(list), {k: sum(w) / len(w) for k, w in waits.items()}
        for c in data.finished:
            for a, b in zip(data.cases[c], data.cases[c][1:]):
                if b.who:
                    hours[b.who].append((b.early - a.early, usual[a.step, b.step]))
        data.workers = sorted(({"resource": w, "steps": len(x), "hours": round(sum(h for h, _ in x) / 3600, 2), "expected_hours": round(sum(u for _, u in x) / 3600, 2)} for w, x in hours.items()), key=lambda r: (r["expected_hours"] - r["hours"], r["resource"]))
        data.judged, data.breaches, wrong, done = [], [], set(), set(data.finished)
        for rule in data.rules:
            results = {c: broken(events, rule, data.last, c not in done) for c, events in data.cases.items()}
            bad = [c for c, (_, why) in results.items() if why]
            wrong |= set(bad)
            data.judged.append({"rule": said(*rule), "concerns": sum(x for x, _ in results.values()), "broken_in": len(bad)})
            data.breaches += [{"rule": said(*rule), "case": c, "what": results[c][1]} for c in bad[:BROKEN]]
        data.wrong = len(wrong)

    def _candidate(self, data: Data, name: str, shown: set[Arc], proven: bool | None, test: dict[str, Any] | None) -> Candidate:
        followed = sum(n for p, n in data.paths.items() if arcs(p) <= shown)
        common = sorted(data.paths.items(), key=lambda x: (-x[1], x[0]))[:PATHS]
        took = {p: [] for p, _ in common}
        for c in data.finished:
            if data.path[c] in took:
                took[data.path[c]].append(data.cases[c][-1].early - data.cases[c][0].early)
        metrics = {
            "followed": round(followed / len(data.finished), 4), "connections": len(shown), "cases": len(data.finished), "open_cases": len(data.cases) - len(data.finished), "paths": len(data.paths), "median_hours": round(data.usual / 3600, 2),
            "reworked": round(sum(n for p, n in data.paths.items() if len(set(p)) < len(p)) / len(data.finished), 4), "breaking_rules": data.wrong, "proven_optimal": bool(proven),
        }
        return Candidate(name=name, metrics=metrics, score=1 - followed / len(data.finished), time_limited=proven is False, solution={
            "connections": [r | {"on_map": (r["from"], r["to"]) in shown} for r in data.connections], "steps": data.table, "rules": data.judged, "breaches": data.breaches, "people": data.workers, "test": test, "totals": metrics,
            "paths": [{"path": " > ".join(p), "cases": n, "share": round(n / len(data.finished), 4), "median_hours": round(median(took[p]) / 3600, 2), "on_map": arcs(p) <= shown} for p, n in common],
        })

    def baseline(self, data: Data) -> Candidate:
        used = sorted(data.connections, key=lambda r: (-r["cases"], r["from"], r["to"]))[: int(data.most)]
        return self._candidate(data, "most used connections", {(r["from"], r["to"]) for r in used}, None, None)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        shown, proven = best_map(data.paths, data.most, seconds * 0.5)
        half, test = len(data.finished) // 2, None
        if half >= 20:
            old, new = (Counter(data.path[c] for c in part) for part in (data.finished[:half], data.finished[half:]))
            drawn, _ = best_map(old, data.most, seconds * 0.25)
            share = [round(sum(n for p, n in part.items() if arcs(p) <= drawn) / part.total(), 4) for part in (old, new)]
            test = {"map": sorted([a, b] for a, b in drawn), "older_followed": share[0], "newer_followed": share[1]}
        return [self._candidate(data, "map that follows the most cases", shown, proven, test)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s, n = best.metrics, best.solution, len(data.finished)
        say = lambda hours: f"{hours / 24:,.1f} days" if hours >= 48 else f"{hours:,.1f} hours"  # noqa: E731
        note = lambda status, text: Finding(status=status, text=text)  # noqa: E731
        findings = [note("verified", f"The most common of {m['paths']:,} paths, taken by {s['paths'][0]['share']:.0%} of the cases: {s['paths'][0]['path']}.")]
        findings += [note("verified", f"{r['share']:.0%} of all time passes between {r['from']} and {r['to']}. It usually takes {say(r['median_hours'])}, in {r['cases']:,} cases. If it never took longer than that, {say(r['above_usual_hours'] / n)} per case would be saved.") for r in s["connections"][:3] if r["hours"]]
        told: set[str] = set()
        for r in sorted((r for r in s["steps"] if r["repeated_in"] >= 0.01 * n), key=lambda r: (-r["loop_hours"], r["activity"])):
            again = data.again[r["activity"]]
            # The other steps of a loop that was already named are left out.
            if told and len(again - told) < max(5, len(again) / 2):
                continue
            told |= again
            findings.append(note("verified", f"{r['activity']} happens more than once in {r['repeated_in']:,} of {r['cases']:,} cases. " + (f"Those usually take {say(r['case_hours_repeated'])}, and the others {say(r['case_hours_once'])}. " if r["case_hours_once"] is not None else "") + f"From its first to its last time, {say(r['loop_hours'])} pass in all."))
        findings += [note("verified", f"Rule: {r['rule']}. " + (f"Broken in {r['broken_in']:,} of the {r['concerns']:,} cases it concerns, such as {next(b['case'] for b in s['breaches'] if b['rule'] == r['rule'])}." if r["broken_in"] else f"Kept in all {r['concerns']:,} cases it concerns.")) for r in s["rules"]]
        if s["people"] and (slow := s["people"][0])["hours"] > 1.2 * slow["expected_hours"] and slow["steps"] >= 20:
            findings.append(note("uncertain", f"The steps of {slow['resource']} came {say(slow['hours'] - slow['expected_hours'])} later in all than the same steps usually do. The log does not say if this comes from the person, the workload or harder cases."))
        findings.append(note("verified", f"A map of the {baseline.metrics['connections']} most used connections would follow only {baseline.metrics['followed']:.0%} of the cases from start to end." if baseline.metrics["followed"] < m["followed"] else "The map of the most used connections follows as many cases."))
        if t := s["test"]:
            # More than 10 points, and more than chance explains between two halves of this size.
            fell = t["older_followed"] - t["newer_followed"] > max(0.1, 6 * (m["followed"] * (1 - m["followed"]) / n) ** 0.5)
            findings.append(note("uncertain" if fell else "verified", f"A map drawn from the older half of the cases follows {t['older_followed']:.0%} of them, and {t['newer_followed']:.0%} of the newer half." + (" The way of working seems to have changed, so look at the newer cases on their own." if fell else "")))
        if data.dated:
            findings.append(note("uncertain", f"{', '.join(data.dated[:5])} always {'happens' if len(data.dated) == 1 else 'happen'} at midnight, so probably only the date is known. The order within that day is a guess, and it puts them first."))
        if data.doubles:
            findings.append(note("assumption", f"{data.doubles:,} events are in the log twice, with the same case, activity, time and resource. Each was counted once."))
        if m["open_cases"]:
            findings.append(note("verified", f"{m['open_cases']:,} cases are still open. They are left out of the paths and times, and only held against the rules."))
        elif self.unended(s):
            findings.append(note("assumption", "Every case counts as finished. The last steps differ (" + ", ".join(f"{r['activity']} in {r['last']:,}" for r in self.unended(s)) + "). If some of these cases are still open, name the real last steps in `ends`."))
        return f"The {m['connections']} connections on the map show {m['followed']:.0%} of {n:,} cases from start to end. A case usually takes {say(m['median_hours'])}" + (f", and most time passes between {s['connections'][0]['from']} and {s['connections'][0]['to']}." if s["connections"] else "."), findings

    @staticmethod
    def unended(s: dict[str, Any]) -> list[dict[str, Any]]:
        last = sorted((r for r in s["steps"] if r["last"]), key=lambda r: (-r["last"], r["activity"]))
        return last[:4] if len(last) > 1 else []
