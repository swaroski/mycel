import copy
import itertools
import math
import random
from datetime import date, timedelta

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

FOLDER = BUILTIN / "learning"
solver = Solver.load(str(FOLDER))
START = date(2026, 3, 2)


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(FOLDER / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def course(folder, topics, days, **parameters):
    (folder / "t.csv").write_text("topic,hours,value,after,known,must\n" + "\n".join(topics), "utf-8")
    (folder / "d.csv").write_text("date,hours\n" + "\n".join(f"{START + timedelta(i)},{h}" for i, h in enumerate(days)), "utf-8")
    return Problem(datasets={"topics": str(folder / "t.csv"), "days": str(folder / "d.csv")}, parameters=parameters)


def test_example_covers_more_than_taking_the_best_rate_first(example):
    _, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"]
    assert r.metrics["value"] == 74 and r.baseline["value"] == 59


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    review = next(i for i, x in enumerate(r.solution["sessions"]) if x["kind"] == "review 1")
    assert failed(lambda s: None) == set()
    assert "time" in failed(lambda s: s["sessions"][0].update(hours=9))
    assert "order and hours" in failed(lambda s: s["sessions"].pop(0))
    assert "reviews" in failed(lambda s: s["sessions"].pop(review))
    assert "order and hours" in failed(lambda s: s.update(sessions=[x for x in s["sessions"] if x["topic"] != "Probability rules"]))
    assert "figures" in failed(lambda s: s["topics"][-1].update(why=""))
    assert "figures" in failed(lambda s: s["totals"].update(value=80))


def test_one_topic_by_hand(tmp_path):
    # Two hours are learned on days 0 and 1. The review on day 3 has no time, so it moves to day 4.
    r = solver.solve(course(tmp_path, ["A,2,5,,,", "B,4,5,A,,"], [1, 1, 1, 0, 1, 1], gaps=[2], review_share=0.25))
    assert [(x["date"][-1], x["topic"], x["kind"], x["hours"]) for x in r.solution["sessions"]] == [("2", "A", "learn", 1), ("3", "A", "learn", 1), ("6", "A", "review 1", 0.5)]
    assert r.solution["topics"][1]["state"] == "left out"


def test_small_courses_against_every_choice_of_days(tmp_path):
    rng = random.Random(2)
    for _ in range(25):
        room = [rng.choice([0.5, 1, 1.5, 2]) for _ in range(6)]
        need = [rng.randint(2, 9) / 4 for _ in range(4)]
        value = [rng.randint(1, 9) for _ in range(4)]
        after = [None, rng.choice([None, 0]), rng.choice([None, 0, 1]), rng.choice([None, 1, 2])]
        review = [max(0.25, math.ceil(h * 0.2 * 4 - 1e-9) / 4) for h in need]
        best = 0
        for end in itertools.product([None, 0, 1, 2, 3], repeat=4):  # a review two days later is on day 5 at most
            got = [i for i in range(4) if end[i] is not None]
            if any(after[i] is not None and (end[after[i]] is None or end[after[i]] > end[i]) for i in got):
                continue
            free = list(room)
            for i in got:
                free[end[i] + 2] -= review[i]
            # A quarter of an hour on the last day, and the rest between the end of the one before and then.
            jobs = [(end[i], end[i], 0.25) for i in got] + [(end[after[i]] if after[i] is not None else 0, end[i], need[i] - 0.25) for i in got]
            if min(free) >= 0 and all(sum(n for s, e, n in jobs if s >= a and e <= b) <= sum(free[a : b + 1]) + 1e-9 for a in range(6) for b in range(a, 6)):
                best = max(best, sum(value[i] for i in got))
        rows = [f"T{i},{need[i]},{value[i]},{'' if after[i] is None else f'T{after[i]}'},," for i in range(4)]
        r = solver.solve(course(tmp_path, rows, room, gaps=[2], review_share=0.2))
        assert r.status == "solved" and r.metrics["value"] == best


def test_what_must_be_learned_may_not_fit_and_bad_input(tmp_path):
    r = solver.solve(course(tmp_path, ["A,4,5,,,yes"], [1, 1, 1, 1], gaps=[1]))
    assert r.status == "infeasible" and "With 1.5 times" in r.summary
    assert "wait for each other" in solver.solve(course(tmp_path, ["A,1,5,B,,", "B,1,5,A,,"], [1, 1])).questions[0]
    assert "comes after X" in solver.solve(course(tmp_path, ["A,1,5,X,,"], [1, 1])).questions[0]
    assert "line 2" in solver.solve(course(tmp_path, ["A,1,5,,150%,"], [1, 1])).questions[0]
    assert "exam" in solver.solve(course(tmp_path, ["A,1,5,,,"], [1, 1], exam="June")).questions[0]
