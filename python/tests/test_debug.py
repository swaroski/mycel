import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "debug" / "example" / "problem.yaml"
solver = Solver.load("agent-debugger")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, runs, **parameters):
    """Each run is a list of tool, input, output and ok. Names that start with bad have failed."""
    rows = [f'{name},{t},"{i}","{o}",{ok}\n' for name, calls in runs.items() for t, i, o, ok in calls]
    (folder / "calls.csv").write_text("run,tool,input,output,ok\n" + "".join(rows))
    (folder / "runs.csv").write_text("run,passed\n" + "".join(f"{n},{'no' if n.startswith('bad') else 'yes'}\n" for n in runs))
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in ("calls", "runs")}, parameters=parameters))


def calls(text):
    """`a:1>x` is tool a with input 1 and output x, and `!` marks one that failed."""
    return [(c.split(":")[0], c.split(":")[1].split(">")[0], c.split(">")[1].rstrip("!"), "no" if c.endswith("!") else "yes") for c in text.split()]


def test_example_is_solved_and_repeats(example):
    problem, r = example
    top = r.solution["causes"][0]
    assert r.status == "solved" and (r.solution["left_at"], top["kind"], top["what"], top["here"], top["there"]) == (4, "argument", "status", "open", "delivered")
    assert r.metrics["unexplained"] == 1 and r.baseline["first_step"] == 7
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_changed_answers(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "differences" in failed(lambda s: s["causes"].pop())
    assert "differences" in failed(lambda s: s["causes"][0].update(there="closed"))
    assert "ranking" in failed(lambda s: s["causes"][2].update(because_of=0))
    assert "ranking" in failed(lambda s: s["causes"].reverse())
    assert "matching" in failed(lambda s: s["path"][3]["matched"].popitem())
    assert "runs" in failed(lambda s: s.update(run="run 1"))


def test_each_kind_of_difference_is_found(tmp_path):
    good = {f"g{i}": calls(f"a:1>x b:2>y{i} c:3>z d:4>w") for i in range(3)}
    found = lambda text: [(c["step"], c["kind"], c["tool"]) for c in ask(tmp_path, {"bad": calls(text), **good}).solution["causes"]]  # noqa: E731
    assert found("a:1>x b:2>y9 c:3>z d:4>w") == []  # b answers differently in every run
    assert found("a:1>x b:7>y9 c:3>z d:4>w") == [(2, "argument", "b")]
    assert found("a:1>x b:2>y9 c:3>q d:4>w") == [(3, "result", "c")]
    assert found("a:1>x b:2>y9 c:3>no! d:4>w") == [(3, "error", "c")]
    assert found("a:1>x b:2>y9 d:4>w") == [(3, "skipped", "c")]
    assert found("a:1>x e:5>v b:2>y9 c:3>z d:4>w") == [(2, "extra", "e")]
    assert found("a:1>x b:2>y9 c:3>z") == [(4, "skipped", "d")]


def test_the_matching_is_the_closest_of_all(tmp_path):
    rng = random.Random(2)
    for _ in range(20):
        a, b = ([(rng.choice("ab"), rng.choice("12"), "x", "yes") for _ in range(rng.randint(2, 5))] for _ in "ab")
        best = min(
            1000 * (len(a) + len(b) - 2 * n) + sum(0 if a[i][1] == b[j][1] else 400 for i, j in zip(left, right))
            for n in range(min(len(a), len(b)) + 1) for left in itertools.combinations(range(len(a)), n) for right in itertools.combinations(range(len(b)), n)
            if all(a[i][0] == b[j][0] for i, j in zip(left, right))
        )
        r = ask(tmp_path, {"bad": a, "g": b, "h": b})
        assert r.status == "solved" and r.solution["good_runs"][0]["distance"] == best


def test_it_asks_when_runs_are_missing(tmp_path):
    one = calls("a:1>x")
    assert "At least 2 good runs" in ask(tmp_path, {"bad": one, "g": one}).questions[0]
    assert "nothing to explain" in ask(tmp_path, {"f": one, "g": one}).questions[0]
    assert "Say which run" in ask(tmp_path, {"bad": one, "bad2": one, "g": one, "h": one}).questions[0]
    assert ask(tmp_path, {"bad": one, "bad2": one, "g": one, "h": one}, run="bad2").status == "solved"
    assert "not a failed run" in ask(tmp_path, {"bad": one, "g": one, "h": one}, run="g").questions[0]
