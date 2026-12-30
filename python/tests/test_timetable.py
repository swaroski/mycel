import copy
import importlib
import itertools
import random
from collections import Counter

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
    """Too large to solve whole, so this goes through the annealing and the rounds that free a few subjects at a time."""
    r = random.Random(1)
    rows = [f"C{c},s{k},T{r.randrange(26)},3,{r.randint(18, 30)}\n" for c in range(14) for k in range(7)]
    absent = "who,day,period\n" + "".join(f"T{t},{day},{p}\n" for t in range(26) for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday") for p in r.sample(range(1, 7), 1))
    result = solve(tmp_path, "class,subject,teacher,per_week,students\n" + "".join(rows), "room,seats\n" + "".join(f"R{k},{24 + k % 9}\n" for k in range(16)), absent, seconds=12)
    assert result.status == "solved" and result.metrics["lessons"] == 294 and result.metrics["penalty"] < result.baseline["penalty"] + 1e6 * result.baseline["lessons_left_out"]
    assert not result.metrics["proven_optimal"]  # otherwise it was too easy to get that far


@pytest.mark.parametrize("seed", range(4))
def test_annealing_keeps_the_rules_and_counts_right(seed):
    """Its running total has to match a full count, after thousands of moves on a school that has every kind of rule."""
    model, anneal = (importlib.import_module(f"{type(solver).__module__.rsplit('.', 1)[0]}.{m}") for m in ("model", "anneal"))
    r = random.Random(seed)
    weights = model.Weights(0, 0, 5, 1, 2, 1) if seed % 2 else model.Weights(alone=1)
    courses = [model.Course(f"s{i}", [f"C{i % 5}"] + ["C5"] * (i % 7 == 0), f"T{i % 9}", 3, 3, r.randint(15, 30), "lab" * (i % 6 == 0)) for i in range(25)]
    rooms = [model.Room(f"R{k}", 22 + 4 * k if seed % 2 else 30, "lab" * (k > 3)) for k in range(6)]
    closed = {i: set(r.sample(range(30), 5)) for i in range(0, 25, 3)}
    s = model.School(courses, rooms, list("abcde"), 6, weights, closed, {0: {1, 2, 3}, 5: {8}}, 2)
    start = model._place(s, 5, seed, model.by_hand(s), False).at
    best, at = anneal.anneal(model._plain(s, start, 0), 1.0, seed)
    assert best == model.penalty(s, at)["penalty"] < model.penalty(s, start)["penalty"] or best == 0
    spots = [spot for its in at for spot in its]
    assert len(set(spots)) == len(spots) == 75 and not any(p in s.shut.get(k, ()) for p, k in spots)
    for i, its in enumerate(at):
        assert all(p not in closed.get(i, ()) and rooms[k].kind == courses[i].kind and (seed % 2 or rooms[k].seats >= courses[i].students) for p, k in its)
        assert max(Counter(p // 6 for p, _ in its).values()) <= 2
    for teachers in (False, True):
        for its in s.groups(teachers).values():
            periods = [p for i in its for p, _ in at[i]]
            assert len(set(periods)) == len(periods)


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


def test_a_second_engine_agrees_on_what_is_possible():
    """The same small schools, written out in another way, for another engine."""
    model = importlib.import_module(f"{type(solver).__module__.rsplit('.', 1)[0]}.model")
    said = Counter()
    for seed in range(40):
        r = random.Random(seed)
        courses = [model.Course(f"s{i}", [f"C{i % 3}"], f"T{r.randrange(3)}", r.randint(1, 2), 1, r.randint(15, 25)) for i in range(6)]
        s = model.School(courses, [model.Room("a", 20), model.Room("b", 30)], ["Mon", "Tue"], 3, model.Weights(), {i: set(r.sample(range(6), 2)) for i in range(6)}, {0: {r.randrange(6)}}, 1)
        first, second = model._place(s, 20, 0, model.by_hand(s), True).status, model.in_rooms(s).solve("highs", 20).status
        assert (first == "infeasible") == (second == "infeasible"), seed
        said[second] += 1
    assert said["infeasible"] >= 5 and said["infeasible"] <= 35, said
