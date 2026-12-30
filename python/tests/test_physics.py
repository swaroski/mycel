import copy
import math

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("physics-simulator")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, states, quantities="", constants="", **parameters):
    files = {}
    heads = {"states": "state,start,rate", "quantities": "quantity,formula,rule,least,most", "constants": "constant,value"}
    for name, text in (("states", states), ("quantities", quantities), ("constants", constants)):
        if text:
            (folder / f"{name}.csv").write_text(heads[name] + "\n" + text)
            files[name] = str(folder / f"{name}.csv")
    return solver.solve(Problem(datasets=files, parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["largest_error"] < 1e-6 < r.baseline["largest_error"] and r.metrics["rules_kept"] == "2 of 2"
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "another method" in failed(lambda s: s["curve"][40].update(b=s["curve"][40]["b"] + 0.01))
    assert "ranges" in failed(lambda s: s["ranges"][3].update(highest=460.0))
    assert "ranges" in failed(lambda s: s["ranges"][3].update(highest_at=20.7))
    assert "rules" in failed(lambda s: s["rules"][0].update(largest_change=0.5))
    assert "moments" in failed(lambda s: s["passed"][0].update(passed_at=9.5))
    assert "moments" in failed(lambda s: s["passed"][0].update(passed_at=None))
    assert "complete" in failed(lambda s: s["curve"].pop())


def test_a_thrown_ball_follows_the_formula(tmp_path):
    r = ask(tmp_path, "height,2,speed\nspeed,15,-g\n", "energy,g * height + speed^2 / 2,same,,\nh,height,,0,\ntop,height,,,20\n", "g,9.81\n", until=4)
    end = 2 + 15 * 4 - 9.81 * 8
    ranges = {x["name"]: x for x in r.solution["ranges"]}
    assert r.status == "solved" and ranges["height"]["end"] == pytest.approx(end) and ranges["height"]["highest"] == pytest.approx(2 + 15**2 / (2 * 9.81), abs=1e-5)
    ground, top = r.solution["passed"]
    assert ground["passed_at"] == pytest.approx((15 + math.sqrt(15**2 + 4 * 9.81)) / 9.81) and top["passed_at"] is None


def test_a_wrong_sign_breaks_what_is_conserved(tmp_path):
    r = ask(tmp_path, "a,1,-0.5 * a\nb,0,-0.5 * a\n", "total,a + b,same,,\n", until=5)
    assert r.status == "infeasible" and "total should stay the same" in r.summary and "wrong sign" in r.summary


def test_growth_without_end_is_told(tmp_path):
    # x' = x^2 from 1 has no value at t = 1.
    r = ask(tmp_path, "x,1,x^2\n", until=3)
    assert r.status == "infeasible" and "beyond t = 1" in r.summary


def test_chaos_ends_the_answer_early(tmp_path):
    r = ask(tmp_path, "x,1,10 * (y - x)\ny,1,x * (28 - z) - y\nz,1,x * y - 8 / 3 * z\n", until=100)
    assert r.status == "solved" and 10 < r.metrics["trusted_until"] < 60 and any("nobody can say" in f.text for f in r.findings)


def test_a_sudden_jump_is_no_error(tmp_path):
    # The stiff oscillator of van der Pol, with the reference end of the Test Set for IVP Solvers.
    r = ask(tmp_path, "y1,2,y2\ny2,0,((1 - y1^2) * y2 - y1) / 1e-6\n", until=2)
    assert r.status == "solved" and r.metrics["trusted_until"] == 2 and r.solution["ranges"][0]["end"] == pytest.approx(1.706167732170483, abs=1e-7)


@pytest.mark.parametrize("states, words", [
    ("x,1,-k * x\n", "uses k, which is not known there"),
    ("x,1,x.real\n", "not allowed"),
    ("t,1,-t\n", "'t' is used already"),
    ("x,0,1 / x\n", "no value at the start"),
    ("x,1,-x\nx,2,-x\n", "'x' is used already"),
])
def test_it_asks_about_mistakes(tmp_path, states, words):
    r = ask(tmp_path, states, until=1)
    assert r.status == "needs_input" and words in " ".join(r.questions)
