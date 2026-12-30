import copy
import itertools

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

stats = pytest.importorskip("scipy.stats")
EXAMPLE = BUILTIN / "experiment" / "example" / "problem.yaml"
solver = Solver.load("experiment-analyst")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, text, earlier="", **parameters):
    (folder / "m.csv").write_text(text)
    files = {"measurements": str(folder / "m.csv")}
    if earlier:
        (folder / "e.csv").write_text(earlier)
        files["earlier"] = str(folder / "e.csv")
    return solver.solve(Problem(datasets=files, parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and (r.metrics["comparisons"], r.metrics["differences_found"]) == (12, 4)
    assert all(c["p_corrected"] >= c["p"] for c in r.solution["comparisons"])
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_changed_numbers(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    first = lambda s: s["comparisons"][0]  # noqa: E731
    assert failed(lambda s: None) == set()
    assert "differences" in failed(lambda s: first(s).update(low=first(s)["low"] + 0.1))
    assert "correction" in failed(lambda s: first(s).update(p_corrected=0.0001))
    assert "averages" in failed(lambda s: s["groups"][0].update(average=30.0))
    assert "variance" in failed(lambda s: s["variance"][0].update(f=9.0))
    assert "complete" in failed(lambda s: s["comparisons"].pop())
    assert failed(lambda s: first(s).update(answer="lower"))


def test_numbers_match_scipy_and_every_possible_shuffle(tmp_path):
    a, b = [12.1, 14.3, 11.8, 15.2, 13.9], [10.2, 11.1, 9.8, 12.0, 10.9]
    text = "group,score\n" + "".join(f"new,{x}\n" for x in a) + "".join(f"old,{x}\n" for x in b)
    r = ask(tmp_path, text, control="old", shuffles=20000)
    c = r.solution["comparisons"][0]
    welch = stats.ttest_ind(a, b, equal_var=False)
    low, high = welch.confidence_interval(0.95)
    assert (c["low"], c["high"]) == pytest.approx((low, high), abs=1e-9)
    # The share of all 252 ways to deal the ten values that give a statistic as large as this one.
    whole, seen = a + b, abs(welch.statistic)
    ways = [abs(stats.ttest_ind([whole[i] for i in pick], [x for i, x in enumerate(whole) if i not in pick], equal_var=False).statistic) >= seen - 1e-9 for pick in itertools.combinations(range(10), 5)]
    assert c["p"] == pytest.approx(sum(ways) / len(ways), abs=0.01)


def test_units_are_paired_and_earlier_studies_are_pooled(tmp_path):
    text = "group,unit,score\n" + "".join(f"after,p{i},{50 + 9 * i + 2 + i % 2}\nbefore,p{i},{50 + 9 * i}\n" for i in range(8))
    r = ask(tmp_path, text, earlier="study,difference,standard_error\nA,2.0,0.5\nB,3.0,0.5\n", control="before")
    # People differ by far more than the change, which only shows when each is compared with themself.
    assert r.status == "solved" and r.solution["comparisons"][0]["answer"] == "higher" and r.solution["pooled"]["low"] > 1.5
    assert ask(tmp_path, text.replace("group,unit", "group,person"), control="before", outcomes=["score"]).solution["comparisons"][0]["answer"] not in ("higher", "lower")


@pytest.mark.parametrize("text, parameters, words", [
    ("group,score\na,1\na,2\na,3\n", {}, "only one group"),
    ("group,score\na,1\na,2\nb,3\nb,4\n", {"control": "c"}, "no group called"),
    ("group\na\nb\n", {}, "what was measured"),
    ("group,score\na,1\na,2\nb,3\nb,4\n", {"outcomes": ["height"]}, "no column called"),
])
def test_it_asks_when_the_question_is_open(tmp_path, text, parameters, words):
    r = ask(tmp_path, text, **parameters)
    assert r.status == "needs_input" and words in " ".join(r.questions)
