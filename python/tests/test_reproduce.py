import copy
import itertools
import statistics

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("research-reproducer")
DATA = "arm,x,y\n" + "".join(f"{a},{x},{y}\n" for a, x, y in (("a", 1, 2), ("a", 2, 1), ("a", 3, 4), ("a", 4, 6), ("b", 4, 5), ("b", 6, 9), ("b", 8, ""), ("b", 9, 8)))


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, *claims, data=DATA):
    """Each claim is statistic, reported, column, with, equals, by, groups, given."""
    (folder / "data.csv").write_text(data)
    (folder / "claims.csv").write_text("claim,statistic,reported,column,with,equals,by,groups,given\n" + "".join(f"c{i}," + ",".join(c) + "," * (7 - len(c)) + "\n" for i, c in enumerate(claims)))
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in ("claims", "data")}))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["differ"] == 5 < r.baseline["differ"] and r.metrics["other_way"] == 5 and r.metrics["not_checked"] == 1 and r.metrics["turned"] == 1
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s["claims"])
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert failed(lambda s: s[4].update(verdict="matches")) == {"verdicts"}
    assert failed(lambda s: s[4].update(value=16.7)) == {"numbers"}
    assert failed(lambda s: s[14].update(verdict="matches")) == {"verdicts"}
    assert failed(lambda s: s[13].update(turned=False)) == {"verdicts"}
    assert failed(lambda s: s.pop()) == {"complete"}


def test_numbers_from_data_by_hand(tmp_path):
    r = ask(
        tmp_path, ("mean", "4.6", "x"), ("mean", "2.50", "x", "", "", "arm", "a"), ("count", "7", "y"), ("percent", "50", "arm", "", "a"), ("median", "4.0", "x"),
        ("difference", "4.25", "x", "", "", "arm", "b; a"), ("difference", "4.25", "x", "", "", "arm", "a; b"), ("sum", "38", "x"), ("mean", "4.7", "x"), ("mean", "1", "z"), ("mean", "1", "arm"),
    )
    assert [c["verdict"] for c in r.solution["claims"]] == ["matches"] * 6 + ["matches another way", "differs", "differs", "cannot check", "cannot check"]
    assert r.solution["claims"][8]["value"] == 4.625 and r.solution["claims"][2]["rows"] == 7


def test_p_values_against_a_table(tmp_path):
    cases = [("0.050", "t=2.048; df=28"), ("0.050", "chi2=18.307; df=10"), ("0.050", "z=1.960"), ("0.050", "f=3.10; df1=3; df2=20"), ("<0.05", "t=2.10; df=28"), ("<0.05", "t=2.00; df=28"), ("0.03", "t=2.00; df=28")]
    r = ask(tmp_path, *(("p", p, "", "", "", "", "", g) for p, g in cases))
    assert [c["verdict"] for c in r.solution["claims"]] == ["matches"] * 5 + ["matches another way"] * 2
    r = ask(tmp_path, ("p", "<0.05", "", "", "", "", "", "t=2.00; df=28; tails=2"), ("p", ">0.05", "", "", "", "", "", "t=5; df=28"), ("p", "0.2", "", "", "", "", "", "t=5; df=28"))
    assert [(c["verdict"], c["turned"]) for c in r.solution["claims"]] == [("differs", True)] * 3


def test_possible_means_and_spreads_by_trying_all_answers(tmp_path):
    # Every set of 5 whole numbers from 0 to 6 gives a mean and a spread that must be called possible.
    seen = {}
    for v in itertools.combinations_with_replacement(range(7), 5):
        seen.setdefault(f"{statistics.mean(v):.1f}", set()).add(f"{statistics.stdev(v):.2f}")
    claims = [("sd", sd, "", "", "", "", "", f"n=5; mean={m}; items=1") for m in ("2.0", "2.4", "3.2") for sd in sorted(seen[m])]
    assert all(c["verdict"] == "matches" for c in ask(tmp_path, *claims).solution["claims"])
    r = ask(tmp_path, ("mean", "2.4", "", "", "", "", "", "n=5; items=1"), ("mean", "2.5", "", "", "", "", "", "n=5; items=1"), ("percent", "33.4", "", "", "", "", "", "n=6"), ("mean", "2.45", "", "", "", "", "", "n=200; items=1"), ("sd", "0.60", "", "", "", "", "", "n=5; mean=2.4; items=1"))
    assert [c["verdict"] for c in r.solution["claims"]] == ["matches", "differs", "differs", "cannot check", "differs"]


@pytest.mark.parametrize("claim, words", [
    (("mean", "about 4", "x"), "not a number as printed"),
    (("kurtosis", "4.1", "x"), "not one of count"),
    (("p", "0.04", "", "", "", "", "", "t=2.1; dof=28"), "not one of"),
    (("p", "0.04", "", "", "", "", "", "r=1.4; n=28"), "cannot be"),
])
def test_it_asks_about_mistakes(tmp_path, claim, words):
    r = ask(tmp_path, claim)
    assert r.status == "needs_input" and words in " ".join(r.questions)
