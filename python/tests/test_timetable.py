import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("ortools")
EXAMPLE = BUILTIN / "timetable" / "example" / "problem.yaml"
solver = Solver.load("timetable-planner")
ROOMS = "room\nR1\nR2\n"


def solve(folder, lessons, rooms=ROOMS, unavailable="", seconds=10, **parameters):
    files = {}
    for role, text in (("lessons", lessons), ("rooms", rooms), ("unavailable", unavailable)):
        if text:
            (folder / f"{role}.csv").write_text(text)
            files[role] = str(folder / f"{role}.csv")
    return solver.solve(Problem(datasets=files, parameters=parameters), time_limit=seconds)


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem, time_limit=30)


def test_example_has_no_gaps(example):
    _, r = example
    assert r.status == "solved" and r.metrics["lessons"] == 144 and r.metrics["penalty"] == 0 and r.metrics["proven_optimal"]
    assert r.baseline["penalty"] > 0


def test_the_checker_catches_a_changed_timetable(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s["lessons"], s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed}

    def onto(lessons, same):
        """Moves one lesson to where another with the same class, teacher or room is."""
        a, b = next((a, b) for a, b in itertools.combinations(lessons, 2) if a[same] == b[same] and (a["day"], a["period"]) != (b["day"], b["period"]))
        a.update(day=b["day"], period=b["period"])

    assert failed(lambda x, s: None) == set()
    assert "every_lesson" in failed(lambda x, s: x.pop())
    assert "every_lesson" in failed(lambda x, s: x[0].update(teacher="Ms Nobody"))
    assert "classes" in failed(lambda x, s: onto(x, "class"))
    assert "teachers" in failed(lambda x, s: onto(x, "teacher"))
    assert "rooms" in failed(lambda x, s: onto(x, "room"))
    assert "rooms" in failed(lambda x, s: next(y for y in x if y["subject"] == "Sports").update(room="Room 1"))
    assert "absences" in failed(lambda x, s: next(y for y in x if y["subject"] == "Music").update(day="Monday"))
    assert "penalty" in failed(lambda x, s: s["totals"].update(teacher_gaps=3))


@pytest.mark.parametrize("seed", range(4))
def test_matches_every_timetable_tried(tmp_path, seed):
    """Five lessons in two days of three periods, small enough to try every way."""
    r = random.Random(seed)
    lessons = [(r.choice("AB"), f"s{i}", r.choice("xyz")) for i in range(5)]
    rooms = {(d, p): 2 for d in range(2) for p in range(3)}
    best = None
    for slots in itertools.product(rooms, repeat=5):
        cells = [(who, slot) for (c, _, t), slot in zip(lessons, slots) for who in (c, t)]
        if len(set(cells)) < 10 or max(map(slots.count, slots)) > 2:
            continue
        total = 0
        for who, weight in [("A", 5), ("B", 5), ("x", 1), ("y", 1), ("z", 1)]:
            for d in range(2):
                its = [p for w, (e, p) in cells if w == who and e == d]
                total += weight * (max(its) - min(its) + 1 - len(its) if its else 0)
        best = total if best is None else min(best, total)
    found = solve(tmp_path, "class,subject,teacher,per_week\n" + "".join(f"{c},{s},{t},1\n" for c, s, t in lessons), days=["Mon", "Tue"], periods=3)
    assert best is not None and (found.status, found.metrics["penalty"], found.metrics["proven_optimal"]) == ("solved", best, True)


def test_large_schools_are_improved_bit_by_bit(tmp_path):
    """Too large to solve whole, so this goes through the rounds that free a few subjects at a time."""
    r = random.Random(1)
    rows = [f"C{c},s{k},T{r.randrange(26)},3,{r.randint(18, 30)}\n" for c in range(14) for k in range(7)]
    result = solve(tmp_path, "class,subject,teacher,per_week,students\n" + "".join(rows), "room,seats\n" + "".join(f"R{k},{24 + k % 9}\n" for k in range(16)), seconds=12)
    assert result.status == "solved" and result.metrics["lessons"] == 294 and result.metrics["penalty"] < result.baseline["penalty"] + 1e6 * result.baseline["lessons_left_out"]


def test_impossible_weeks_are_explained(tmp_path):
    head = "class,subject,teacher,per_week\n"
    r = solve(tmp_path, head + "A,s,x,4\nB,s,x,4\n", days=["Mon"], periods=6, same_subject_per_day=6)
    assert r.status == "infeasible" and "x has 8 lessons and can be there in 6 periods" in r.summary
    r = solve(tmp_path, head + "A,s,x,4\n", days=["Mon", "Tue"], periods=6, same_subject_per_day=1)
    assert r.status == "infeasible" and "more lessons of a subject on a day" in r.summary
    r = solve(tmp_path, "class,subject,teacher,per_week,students\nA,s,x,1,30\n", "room,seats\nR,20\n")
    assert r.status == "infeasible" and "30 seats" in r.summary


def test_bad_input_is_asked_about(tmp_path):
    head = "class,subject,teacher,per_week,room_kind\n"
    assert "kind lab" in solve(tmp_path, head + "A,s,x,1,lab\n").questions[0]
    assert "more than one row" in solve(tmp_path, head + "A,s,x,1,\nA,s,y,1,\n").questions[0]
    assert "not a teacher" in solve(tmp_path, head + "A,s,x,1,\n", unavailable="who,day\nz,Monday\n").questions[0]
    assert "the week has" in solve(tmp_path, head + "A,s,x,1,\n", unavailable="who,day\nx,Sunday\n").questions[0]
    assert "rooms" in solver.solve(Problem(datasets={"lessons": str(tmp_path / "lessons.csv")})).questions[0]
