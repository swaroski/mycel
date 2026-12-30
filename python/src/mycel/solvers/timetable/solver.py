from __future__ import annotations

from typing import Any

from pydantic import Field

from mycel import compute
from mycel.answer import ALONE, names, same
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict
from mycel.skills import tables

from . import model
from .check import check_instance, check_school

WORDS = {"class_gaps": "free periods between the lessons of a class", "teacher_gaps": "free periods between the lessons of a teacher", "days_short": "days a subject is spread over too few", "room_changes": "extra rooms for a subject"}


class Params(Strict):
    days: list[str] = Field(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"], min_length=1, max_length=7, description="The school days, in order")
    periods: int = Field(6, ge=1, le=16, description="Periods in a day")
    same_subject_per_day: int = Field(2, ge=1, le=16, description="The most lessons of one subject a class may have on a day")
    class_gap: int = Field(5, ge=0, le=1000, description="How bad a free period between two lessons of a class is")
    teacher_gap: int = Field(1, ge=0, le=1000, description="How bad a free period between two lessons of a teacher is")
    day_short: int = Field(3, ge=0, le=1000, description="How bad it is when a subject misses a day of its spread")
    room_change: int = Field(1, ge=0, le=1000, description="How bad a further room for the same subject is")

    @property
    def weights(self) -> model.Weights:
        return model.Weights(self.class_gap, self.teacher_gap, self.day_short, self.room_change)


class Data:
    def __init__(self, school: model.School, seed: int):
        self.school, self.seed = school, seed


class TimetablePlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("cpsat")
        school = model.read(problem, params.days, params.periods, params.same_subject_per_day, params.weights)
        reasons = model.crowded(school)
        if reasons:
            raise Infeasible(reasons[:8], [Check(name="infeasible", kind="constraint", passed=True, detail="follows from counting lessons and periods")], {})
        return Data(school, problem.seed)

    def _candidate(self, data: Data, name: str, at: list[list[tuple[int, int]]]) -> Candidate:
        s = data.school
        rows = sorted(
            ({"day": s.days[p // s.periods], "period": p % s.periods + (0 if s.benchmark else 1), "class": "; ".join(c.classes), "subject": c.name, "teacher": c.teacher, "room": s.rooms[k].name} for c, its in zip(s.courses, at) for p, k in its),
            key=lambda r: (s.days.index(r["day"]), r["period"], r["class"], r["subject"]),
        )
        if s.benchmark:
            rows = [{k: v for k, v in r.items() if k != "class"} for r in rows]
        counted = model.penalty(s, at)
        out = sum(c.lessons for c in s.courses) - len(rows)
        shown = counted if s.benchmark else {k: counted[k] for k in (*WORDS, "penalty")}
        # A plan with lessons left out is worse than any that has them all.
        return Candidate(name=name, solution={"lessons": rows, "totals": shown}, metrics={**shown, "lessons": len(rows), "lessons_left_out": out}, score=counted["penalty"] + 1e6 * out)

    answer = ({"day": tables.text, "period": tables.whole, "class": tables.text, "subject": tables.text, "room": tables.text}, {"teacher": tables.text})

    def outside(self, data: Data, rows: list[tables.Row]) -> tuple[Candidate, list[Check]]:
        s = data.school
        if s.benchmark:
            raise NeedsInput(ALONE)
        key = lambda classes, subject: (frozenset(same(c) for c in classes), same(subject))  # noqa: E731
        courses, rooms = {key(c.classes, c.name): i for i, c in enumerate(s.courses)}, {same(r.name): k for k, r in enumerate(s.rooms)}
        at, strange = [[] for _ in s.courses], []
        for r in rows:
            said = same(r["day"])
            day = next((i for i, d in enumerate(s.days) if same(d) == said), None)
            if day is None and len(said) > 2:  # Mon for Monday, or the other way round
                day = next((i for i, d in enumerate(s.days) if same(d).startswith(said) or said.startswith(same(d))), None)
            i, k = courses.get(key(model._classes(r["class"]), r["subject"])), rooms.get(same(r["room"]))
            if i is None:
                strange.append(f"lessons has no {r['subject']} for {r['class']}")
            elif k is None:
                strange.append(f"there is no room called {r['room']}")
            elif day is None or not 1 <= r["period"] <= s.periods:
                strange.append(f"the week has no period {r['period']} on {r['day']}")
            elif r.values.get("teacher") and same(r["teacher"]) != same(s.courses[i].teacher):
                strange.append(f"{r['subject']} of {r['class']} is taught by {s.courses[i].teacher}, and the answer says {r['teacher']}")
            else:
                at[i].append((day * s.periods + r["period"] - 1, k))
        return self._candidate(data, "the answer", at), [names(list(dict.fromkeys(strange)))]

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "busiest first, in the first period that fits", model.by_hand(data.school))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        s = data.school
        found = model.place(s, seconds, data.seed, model.by_hand(s))
        if found.status == "infeasible":
            self._explain(s, seconds, data.seed)
        if found.status != "solved":
            return []
        c = self._candidate(data, "optimized", found.at)
        c.metrics |= {"proven_optimal": found.proven, "at_least": round(found.bound)}
        c.time_limited = True  # several searches race, so another run may end elsewhere
        return [c]

    def _explain(self, s: model.School, seconds: float, seed: int) -> None:
        reasons = ["Each class, teacher and room has enough periods by itself, and together they still do not fit."]
        for words, change in (("without the absences", {"closed": {}, "shut": {}}), ("with more lessons of a subject on a day", {"per_day": None})):
            other = model.School(**{**s.__dict__, **change})
            if model.place(other, seconds / 3, seed, model.by_hand(other)).status == "solved":
                reasons.append(f"It works {words}.")
        other = compute.second("cpsat")
        passed, detail = compute.confirm(model.in_rooms(s), other, seconds, seed) if other else (None, "CP-SAT proved it; no second engine is installed")
        raise Infeasible(reasons, [Check(name="infeasible", kind="cross_solver", passed=passed, detail=detail)], {})

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        if "ectt" in problem.datasets:
            return check_instance(problem.datasets["ectt"], solution)
        return check_school(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, data.school
        findings = []
        if m.get("proven_optimal"):
            findings.append(Finding(status="estimate", text="The optimizer reports that no timetable has a lower penalty."))
        else:
            findings.append(Finding(status="uncertain", text=f"The search stopped on its time limit at a penalty of {m['penalty']}. A better timetable may exist, and none can be below {m.get('at_least', 0)}."))
        left = f" with {b['lessons_left_out']} of the lessons left out" if b["lessons_left_out"] else ""
        findings.append(Finding(status="verified", text=f"Placing the busiest first, as by hand, ends at a penalty of {b['penalty']}{left}."))
        if not s.benchmark:
            for key, words in WORDS.items():
                findings.append(Finding(status="verified", text=f"{words[0].upper()}{words[1:]}: {m[key]}."))
            findings.append(Finding(status="assumption", text="How bad each of these is comes from the parameters. Other weights give another timetable."))
        return f"All {m['lessons']} lessons are placed, with a penalty of {m['penalty']}.", findings
