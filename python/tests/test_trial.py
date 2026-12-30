import copy
import itertools
import math

import pytest

from mycel import Problem, Solver

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
solver = Solver.load("experiment-designer")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, factors, *limits, **parameters):
    (folder / "f.csv").write_text("factor,levels,kind\n" + "".join(f"{n},{v},{k}\n" for n, v, k in factors))
    return solver.solve(Problem(datasets={"factors": str(folder / "f.csv")}, constraints=list(limits), parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["runs"] < 30 and r.metrics["weakest_power"] >= 0.8 and r.baseline["weakest_power"] == 0
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "effects" in failed(lambda s: s["runs"][0].update(mold={"polished": "coated", "coated": "polished"}[s["runs"][0]["mold"]]))
    assert "power" in failed(lambda s: s["effects"][0].update(power=0.95))
    assert "mixed" in failed(lambda s: s["mixed"].pop())
    assert "fewest runs" in failed(lambda s: s["totals"].update(fewest_possible=26))
    assert "runs" in failed(lambda s: s["runs"][3].update(block=3))


def test_no_choice_of_runs_is_better(tmp_path):
    # Three materials and two speeds: every way to pick 5, 7 or 8 runs from the six combinations.
    cells = list(itertools.product(range(3), range(2)))
    rows = np.array([[1, a == 1, a == 2, b] for a, b in cells], dtype=float)
    ways = np.array([[0, 1, 0, 0], [0, 0, 1, 0], [0, 1, -1, 0], [0, 0, 0, 1]], dtype=float)
    for n in (5, 7, 8):
        best = math.inf
        for pick in itertools.combinations_with_replacement(range(6), n):
            x = rows[list(pick)]
            if np.linalg.matrix_rank(x) == 4:
                best = min(best, math.sqrt(np.einsum("ij,jk,ik->i", ways, np.linalg.inv(x.T @ x), ways).max()))
        r = ask(tmp_path, [("material", "a;b;c", ""), ("speed", "1;2", "")], f"runs <= {n}")
        assert r.status == "solved" and r.metrics["largest_error"] <= best + 1e-6, n


def test_known_designs_and_power(tmp_path):
    seven = [(f"x{i}", "low;high", "") for i in range(7)]
    r = ask(tmp_path, seven, "runs <= 8")
    # Resolution three: each factor coincides with three pairs, and nothing is left to measure chance.
    alone = [m for m in r.solution["mixed"] if "*" not in m["effect"]]
    assert r.metrics["candidate"] == "fraction" and len(alone) == 21 and all(m["overlap"] == 1 for m in alone) and r.metrics["weakest_power"] is None
    r = ask(tmp_path, seven, "runs <= 16")
    assert not [m for m in r.solution["mixed"] if "*" not in m["effect"]]
    r = ask(tmp_path, [(f"x{i}", "a;b;c", "") for i in range(4)], "runs <= 9")
    assert r.metrics["efficiency"] == 1
    # Two groups of 64 find half a standard deviation in 80% of cases (Cohen, 1988).
    r = ask(tmp_path, [("dose", "0;1", "")], "runs <= 128", "power >= 0.8", matters=0.5, spread=1)
    assert r.metrics["runs"] == 128 and r.metrics["weakest_power"] == pytest.approx(0.8015, abs=1e-4)


def test_too_few_runs_are_explained(tmp_path):
    two = [("heat", "1;2;3", ""), ("time", "1;2", "")]
    r = ask(tmp_path, two, "runs <= 10", "power >= 0.8", matters=2, spread=2)
    assert r.status == "infeasible" and "runs would do" in r.summary
    enough = int(r.summary.split(" runs would do")[0].split()[-1])
    assert ask(tmp_path, two, f"runs <= {enough}", "power >= 0.8", matters=2, spread=2).metrics["runs"] == enough
    assert ask(tmp_path, two, f"runs <= {enough - 1}", "power >= 0.8", matters=2, spread=2).status == "infeasible"
    assert "at least 4 runs" in ask(tmp_path, two, "runs <= 3").summary


@pytest.mark.parametrize("factors, limits, parameters, words", [
    ([("a", "1", "")], ["runs <= 8"], {}, "two different levels"),
    ([("a", "1;x", "number")], ["runs <= 8"], {}, "is a number"),
    ([("a", "1;2", ""), ("a", "1;2", "")], ["runs <= 8"], {}, "twice"),
    ([("a", "1;2", "")], [], {}, "how many runs"),
    ([("a", "1;2", "")], ["runs <= 8", "power >= 0.8"], {}, "matters"),
    ([("a", "1;2", ""), ("b", "1;2", "")], ["runs <= 8"], {"interactions": ["a * c"]}, "does not name two factors"),
])
def test_it_asks_when_something_is_missing(tmp_path, factors, limits, parameters, words):
    r = ask(tmp_path, factors, *limits, **parameters)
    assert r.status == "needs_input" and words in " ".join(r.questions)
