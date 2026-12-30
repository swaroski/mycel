import copy
import datetime as dt
import importlib
import itertools
import random
from collections import Counter

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("ortools")
EXAMPLE = BUILTIN / "project" / "example" / "problem.yaml"
solver = Solver.load("project-planner")


def write(folder, tasks, resources="", quotes="", **more):
    files = {}
    for role, text in (("tasks", tasks), ("resources", resources), ("quotes", quotes)):
        if text:
            (folder / f"{role}.csv").write_text(text)
            files[role] = str(folder / f"{role}.csv")
    return Problem(datasets=files, **more)


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["finish_days"] == r.metrics["critical_path_days"]
    assert solver.solve(problem).solution == r.solution
    cheapest = next(a for a in r.alternatives if a.name == "cheapest")
    assert cheapest.verified and cheapest.metrics["cost"] < r.metrics["cost"] and cheapest.metrics["finish_days"] > r.metrics["finish_days"]
    chairs = next(t for t in r.solution["tasks"] if t["task"] == "Dental chairs delivered")
    assert chairs["starts"] >= "2026-04-27" and all(dt.date.fromisoformat(t["starts"]).weekday() < 5 for t in r.solution["tasks"])


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example
    params = solver.params(problem)

    def failed(change):
        s = copy.deepcopy(r.solution)
        change({t["task"]: t for t in s["tasks"]}, s)
        return {c.name for c in solver.check(problem, params, s) if not c.passed}

    def move(name, by):
        def change(t, s):
            t[name]["first_day"] += by
            t[name]["last_day"] += by
        return change

    assert failed(lambda t, s: None) == set()
    assert "every_task" in failed(lambda t, s: s["tasks"].pop())
    assert "order" in failed(move("Painting", -3))
    assert "resources" in failed(move("Strip out", 1000)) or "finish" in failed(move("Strip out", 1000))
    assert "lengths" in failed(lambda t, s: t["Painting"].update(days=2))
    assert "dates" in failed(lambda t, s: t["Painting"].update(starts="2026-01-01"))
    assert "cost" in failed(lambda t, s: t["Flooring"].update(amount=1.0))
    assert "cost" in failed(lambda t, s: s["totals"].update(cost=1.0))
    assert "finish" in failed(lambda t, s: s["totals"].update(finish_days=50))
    assert "can_slip" in failed(lambda t, s: t["Skip hire"].update(can_slip_days=0))


@pytest.mark.parametrize("seed", range(5))
def test_matches_every_order_tried_by_hand(tmp_path, seed):
    """Some order of starting each task as early as it fits is a best plan, so all are tried."""
    r = random.Random(seed)
    names = "abcdef"
    days = {n: r.randint(1, 6) for n in names}
    crew = {n: r.randint(1, 3) for n in names}
    after = {n: [m for m in names[:i] if r.random() < 0.25] for i, n in enumerate(names)}
    best = 10**9
    for order in itertools.permutations(names):
        ends, used = {}, {}
        for n in order:
            if any(a not in ends for a in after[n]):
                break
            s = max([0, *(ends[a] for a in after[n])])
            while any(used.get(d, 0) + crew[n] > 4 for d in range(s, s + days[n])):
                s += 1
            for d in range(s, s + days[n]):
                used[d] = used.get(d, 0) + crew[n]
            ends[n] = s + days[n]
        else:
            best = min(best, max(ends.values()))
    found = solver.solve(write(tmp_path, "task,days,depends_on,needs\n" + "".join(f"{n},{days[n]},{';'.join(after[n])},crew:{crew[n]}\n" for n in names), "resource,capacity\ncrew,4\n"))
    assert (found.status, found.metrics["finish_days"], found.metrics["proven_optimal"]) == ("solved", best, True)


TWO = "task,days,depends_on\ndig,,\nbuild,5,dig\n"
OFFERS = "task,supplier,amount,days\ndig,Slow Co,100,10\ndig,Fast Co,900,3\n"


def test_time_is_traded_for_money_through_the_offers(tmp_path):
    fast = solver.solve(write(tmp_path, TWO, quotes=OFFERS))
    assert (fast.metrics["finish_days"], fast.metrics["cost"]) == (8, 900)
    cheap = solver.solve(write(tmp_path, TWO, quotes=OFFERS, parameters={"priority": "cheapest"}))
    assert (cheap.metrics["finish_days"], cheap.metrics["cost"]) == (15, 100)
    # Site hire of 200 a day makes the fast offer the cheap one: 900 + 8 x 200 against 100 + 15 x 200.
    hire = solver.solve(write(tmp_path, TWO, quotes=OFFERS, parameters={"priority": "cheapest", "overhead_per_day": 200}))
    assert (hire.metrics["finish_days"], hire.metrics["cost"]) == (8, 2500)


def test_impossible_limits_are_explained(tmp_path):
    r = solver.solve(write(tmp_path, TWO, quotes=OFFERS, constraints=["deadline_days <= 7"]))
    assert r.status == "infeasible" and "8 days even with endless crews" in r.summary
    r = solver.solve(write(tmp_path, TWO, quotes=OFFERS, constraints=["deadline_days <= 10", "budget <= 500"]))
    assert r.status == "infeasible" and r.solution == {"earliest_finish_days": 15, "lowest_cost": 900}
    assert [c.passed for c in r.verification if c.kind == "cross_solver"] == [True]
    r = solver.solve(write(tmp_path, "task,days,needs\na,2,crane:2\n", "resource,capacity\ncrane,1\n"))
    assert r.status == "infeasible" and "a needs 2 of crane" in r.summary


def test_simulation_agrees_with_what_can_be_worked_out(tmp_path):
    # Shortest 2, usual 5, longest 8: symmetric, so half of the runs take at most 5 days, and none over 8.
    r = solver.solve(write(tmp_path, "task,days,min_days,max_days\na,5,2,8\n", constraints=["deadline_days <= 8"], parameters={"simulations": 20000}))
    assert abs(r.metrics["finish_days_p50"] - 5) <= 0.1 and r.metrics["chance_of_deadline"] == 1
    # P(finish <= 7) for that triangle is 1 - (8-7)^2 / ((8-2)(8-5)) = 0.944.
    r = solver.solve(write(tmp_path, "task,days,min_days,max_days\na,5,2,8\n", constraints=["deadline_days <= 7"], parameters={"simulations": 20000}))
    assert abs(r.metrics["chance_of_deadline"] - 17 / 18) < 0.01


def test_a_task_that_takes_longer_costs_more(tmp_path):
    # Two people at 100 a day for 5 days, 500 for materials and 50 a day for the site: 1750. Every day more is 250.
    tasks, crew = "task,days,needs,cost,min_days,max_days\na,5,labor:2,500,2,8\nb,1,,0,1,3\n", "resource,capacity,cost_per_day\nlabor,2,100\n"
    r = solver.solve(write(tmp_path, tasks, crew, constraints=["budget <= 2250"], parameters={"simulations": 20000, "overhead_per_day": 50}))
    assert r.metrics["cost"] == 1750 and abs(r.metrics["cost_p50"] - 1750) < 25
    # Within the budget means at most 7 days: 17 in 18, as above.
    assert abs(r.metrics["chance_of_budget"] - 17 / 18) < 0.01
    assert r.solution["overruns"] == [{"task": "a", "extra_days": 3, "later_finish_days": 3.0, "extra_cost": 750.0}, {"task": "b", "extra_days": 2, "later_finish_days": 0.0, "extra_cost": 0.0}]
    problem = Problem(datasets={"tasks": str(tmp_path / "tasks.csv"), "resources": str(tmp_path / "resources.csv")}, constraints=["budget <= 2250"], parameters={"overhead_per_day": 50})
    for change in (lambda s: s["overruns"][0].update(extra_cost=1.0), lambda s: s["overruns"].pop(), lambda s: s["simulated"][-1].update(cost=1e6)):
        s = copy.deepcopy(r.solution)
        change(s)
        assert [c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False] == ["overruns"]


def test_bad_input_is_asked_about(tmp_path):
    def asked(*a, **k):
        r = solver.solve(write(tmp_path, *a, **k))
        assert r.status == "needs_input"
        return " ".join(r.questions)

    assert "wait for each other" in asked("task,days,depends_on\na,1,b\nb,1,c\nc,1,b\n")
    assert "not a task" in asked("task,days,depends_on\na,1,z\n")
    assert "resources does not list" in asked("task,days,needs\na,1,crane\n")
    assert "needs days, or a quote" in asked("task,days\na,\n")
    assert "rising order" in asked("task,days,min_days,max_days\na,5,6,8\n")
    assert "start date" in asked("task,days,not_before\na,5,2026-01-01\n")


def test_a_second_engine_agrees_on_what_is_possible():
    """The same small projects, written out in another way, for another engine."""
    model = importlib.import_module(f"{type(solver).__module__.rsplit('.', 1)[0]}.model")
    said = Counter()
    for seed in range(40):
        r = random.Random(seed)
        tasks = [model.Task(f"t{i}", [model.Way("", r.randint(0, 4), r.randint(0, 9)) for _ in range(r.randint(1, 2))], [j for j in range(i) if r.random() < 0.3], {"crew": r.randint(1, 2)}, r.choice([0, 0, 2])) for i in range(5)]
        p = model.Project(tasks, {"crew": 3}, {"crew": 1}, 2, r.randint(5, 11), r.randint(30, 60))
        first, second = model.schedule(p, False, 20, 0).status, model.by_day(p).solve("highs", 20, gap=1.0).status
        assert (first == "infeasible") == (second == "infeasible"), seed
        said[second] += 1
    assert said["infeasible"] >= 5 and said["infeasible"] <= 35
