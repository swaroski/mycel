import copy
import itertools
import random

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("urban-heat-analyzer")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, districts, measures, constraints, **parameters):
    (folder / "d.csv").write_text("district,people,vulnerable,heat\n" + districts)
    (folder / "m.csv").write_text("measure,district,cost,cooling,most\n" + measures)
    return solver.solve(Problem(datasets={"districts": str(folder / "d.csv"), "measures": str(folder / "m.csv")}, constraints=constraints, parameters=parameters))


def test_the_example_helps_more_than_starting_with_the_hottest(example):
    _, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["cost"] <= 6_000_000
    assert r.metrics["relief_vulnerable"] > 1.5 * r.baseline["relief_vulnerable"]


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "limits" in failed(lambda s: s["plan"][0].update(units=50))
    assert "figures" in failed(lambda s: s["plan"].pop())
    assert "figures" in failed(lambda s: s["totals"].update(relief_vulnerable=1.0))
    assert "other plans" in failed(lambda s: s["others"][0]["units"].pop())


def test_it_finds_the_best_of_every_choice(tmp_path):
    luck = random.Random(8)
    for _ in range(5):
        places = [(luck.randint(50, 200), luck.randint(0, 50), luck.randint(1, 4)) for _ in range(3)]
        things = [(luck.randint(2, 9), luck.randint(1, 15) / 10, 2) for _ in range(2)]
        best = 0.0
        for n in itertools.product(range(3), repeat=6):
            if sum(k * things[i % 2][0] for i, k in enumerate(n)) <= 20:
                best = max(best, sum((p + 2 * v) * min(h, n[2 * j] * things[0][1] + n[2 * j + 1] * things[1][1]) for j, (p, v, h) in enumerate(places)))
        r = ask(tmp_path, "".join(f"d{i},{p},{v},{h}\n" for i, (p, v, h) in enumerate(places)), "".join(f"m{i},,{c},{t},{m}\n" for i, (c, t, m) in enumerate(things)), ["budget <= 20"])
        assert r.status == "solved" and r.solution["totals"]["relief_weighted"] == pytest.approx(best, abs=0.01)


def test_the_weight_decides_who_comes_first(tmp_path):
    # One unit is affordable. A has more people, B more vulnerable ones.
    districts, measures = "A,100,0,3\nB,60,30,3\n", "shade,,10,1,\n"
    assert ask(tmp_path, districts, measures, ["budget <= 10"], vulnerable_weight=1).solution["plan"][0]["district"] == "A"
    assert ask(tmp_path, districts, measures, ["budget <= 10"], vulnerable_weight=3).solution["plan"][0]["district"] == "B"


def test_limits_that_cannot_hold_are_explained(tmp_path):
    districts, measures = "A,100,10,3\nB,60,30,2\n", "shade,,10,1,2\n"
    r = ask(tmp_path, districts, measures, ["budget <= 20", "hottest <= 1"])
    # A needs two units and B one. Two units leave one of them 2 degrees too hot.
    assert r.status == "infeasible" and "at least 2 degrees" in r.summary and "at least 30." in r.summary
    assert "too few units" in ask(tmp_path, districts, measures, ["budget <= 90", "hottest <= 0.5"]).summary


def test_files_with_mistakes_are_asked_about(tmp_path):
    assert "more vulnerable" in ask(tmp_path, "A,10,20,3\n", "shade,,10,1,2\n", ["budget <= 20"]).questions[0]
    assert "names C" in ask(tmp_path, "A,10,2,3\n", "shade,C,10,1,2\n", ["budget <= 20"]).questions[0]
    assert "budget" in ask(tmp_path, "A,10,2,3\n", "shade,,10,1,2\n", []).questions[0]
