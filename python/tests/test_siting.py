import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
EXAMPLE = BUILTIN / "siting" / "example" / "problem.yaml"
solver = Solver.load("site-planner")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    # A computer that is busy with other work still gets to finish each scenario.
    return problem, solver.solve(problem, time_limit=300)


def ask(folder, places, sites, constraints, **parameters):
    (folder / "p.csv").write_text("place,people,x,y\n" + "".join(f"{n},{w},{x},{y}\n" for n, w, x, y in places))
    (folder / "s.csv").write_text("site,x,y,cost,open\n" + "".join(f"{n},{x},{y},{c},{o}\n" for n, x, y, c, o in sites))
    return solver.solve(Problem(datasets={"places": str(folder / "p.csv"), "sites": str(folder / "s.csv")}, constraints=constraints, parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["cost"] <= 1_500_000
    assert r.metrics["average_distance"] < r.baseline["average_distance"]
    assert solver.solve(problem, time_limit=300).solution == r.solution
    # The plan is one of the scenarios, and more money never makes the way longer.
    ways = {s["limit"]: s["average_distance"] for s in r.solution["scenarios"]}
    assert ways[1_500_000] == r.metrics["average_distance"] and list(ways.values()) == sorted(ways.values(), reverse=True)


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "ways" in failed(lambda s: s["places"][0].update(distance=1.0))
    assert "ways" in failed(lambda s: s["totals"].update(average=5.0))
    assert "bound" in failed(lambda s: s.update(bound=s["totals"]["total_distance"]))
    assert "sites" in failed(lambda s: s["open"][0].update(site="Nowhere"))
    assert failed(lambda s: s["open"].pop())


def test_it_finds_the_best_of_every_choice(tmp_path):
    rng = random.Random(4)
    for round_ in range(6):
        places = [(f"p{i}", rng.randint(1, 90), rng.randint(0, 40), rng.randint(0, 40)) for i in range(12)]
        sites = [(f"s{i}", rng.randint(0, 40), rng.randint(0, 40), rng.randint(3, 9), "yes" if i == 0 else "") for i in range(7)]
        budget = 14
        best = min(
            sum(w * min(((x - sites[k][1]) ** 2 + (y - sites[k][2]) ** 2) ** 0.5 for k in (0, *pick)) for _, w, x, y in places)
            for n in range(7) for pick in itertools.combinations(range(1, 7), n) if sum(sites[k][3] for k in pick) <= budget
        )
        r = ask(tmp_path, places, sites, [f"budget <= {budget}"])
        assert r.status == "solved" and r.solution["totals"]["total_distance"] == pytest.approx(best), round_
        assert any(s["site"] == "s0" and not s["new"] for s in r.solution["open"])


def test_limits_that_cannot_hold_are_explained(tmp_path):
    places, sites = [("a", 5, 0, 0), ("b", 5, 100, 0)], [("s", 1, 0, 2, ""), ("t", 99, 0, 2, "")]
    assert ask(tmp_path, places, sites, ["sites <= 2", "farthest <= 5"]).status == "solved"
    one = ask(tmp_path, places, sites, ["sites <= 1", "farthest <= 5"])
    assert one.status == "infeasible" and "2" in one.summary
    assert [c.passed for c in one.verification if c.kind == "cross_solver"] == [True]
    never = ask(tmp_path, places, sites, ["sites <= 2", "farthest <= 0.5"])
    assert never.status == "infeasible" and "can reach no site" in never.summary
    assert "budget" in ask(tmp_path, places, sites, []).questions[0]
    assert "own name" in ask(tmp_path, places, sites + sites[:1], ["sites <= 1"]).questions[0]
