import copy
import itertools

import pytest

from mycel import Problem, Solver

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
solver = Solver.load("design-optimizer")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, parameters, formulas):
    (folder / "p.csv").write_text("parameter,low,high,step\n" + parameters)
    (folder / "f.csv").write_text("name,formula,aim,least,most\n" + formulas)
    return solver.solve(Problem(datasets={"parameters": str(folder / "p.csv"), "formulas": str(folder / "f.csv")}))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["on_front"] >= 8
    assert r.metrics["weight"] < r.baseline["weight"] and r.metrics["sag"] < r.baseline["sag"]
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_design(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "limits" in failed(lambda s: s["design"][2].update(value=9.5))
    assert "limits" in failed(lambda s: s["design"][0].update(value=500))
    assert "formulas" in failed(lambda s: s["values"][3].update(value=100.0))
    assert "front" in failed(lambda s: s["front"][0].update(sag=1.0))
    assert "front" in failed(lambda s: s["front"].append(copy.deepcopy(s["front"][0])))


def test_a_worse_design_is_noticed_by_the_other_search(tmp_path):
    r = ask(tmp_path, "x,0,4,\ny,0,4,\n", "f,(x-1)^2+(y-2)^2,low,,\ng,x+y,,,2\n")
    assert r.status == "solved" and [d["value"] for d in r.solution["design"]] == pytest.approx([0.5, 1.5], abs=1e-4)
    problem = Problem(datasets={"parameters": str(tmp_path / "p.csv"), "formulas": str(tmp_path / "f.csv")})
    worse = {**r.solution, "design": [{"parameter": "x", "value": 0.0}, {"parameter": "y", "value": 2.0}], "values": [{"name": "f", "value": 1.0, "least": None, "most": None}, {"name": "g", "value": 2.0, "least": None, "most": 2.0}]}
    assert {c.name for c in solver.check(problem, solver.params(problem), worse) if not c.passed} == {"another search"}


def test_known_best_values(tmp_path):
    # Tension spring (Kumar and others, 2020) and three bars, published as 0.012665 and 263.8958.
    r = ask(tmp_path, "d,0.05,2,\nD,0.25,1.3,\nN,2,15,\n", "w,(N+2)*D*d^2,low,,\ng1,1-D^3*N/(71785*d^4),,,0\ng2,(4*D^2-d*D)/(12566*(D*d^3-d^4))+1/(5108*d^2)-1,,,0\ng3,1-140.45*d/(D^2*N),,,0\ng4,(D+d)/1.5-1,,,0\n")
    assert r.status == "solved" and r.metrics["w"] == pytest.approx(0.0126652, abs=1e-7)
    r = ask(tmp_path, "a,0,1,\nb,0,1,\n", "w,(2*sqrt(2)*a+b)*100,low,,\ns,(sqrt(2)*a+b)/(sqrt(2)*a^2+2*a*b)*2,,,2\nt,b/(sqrt(2)*a^2+2*a*b)*2,,,2\nu,1/(a+sqrt(2)*b)*2,,,2\n")
    assert r.status == "solved" and r.metrics["w"] == pytest.approx(263.8958, abs=1e-3)


def test_steps_are_tried_one_and_all(tmp_path):
    f = lambda a, b, c: abs(a * b / c - 1.37) + 0.01 * (a + b)  # noqa: E731
    best = min(f(a, b, c) for a, b, c in itertools.product(range(2, 15), range(2, 15), range(3, 20)))
    r = ask(tmp_path, "a,2,14,1\nb,2,14,1\nc,3,19,1\n", "f,abs(a*b/c-1.37)+0.01*(a+b),low,,\n")
    assert r.status == "solved" and r.metrics["all_tried"] and r.metrics["f"] == pytest.approx(best)


def test_the_front_of_two_parabolas(tmp_path):
    # x^2 against (x - 2)^2: the root of one is 2 less the root of the other.
    r = ask(tmp_path, "x,-5,5,\n", "f,x^2,low,,\ng,-(x-2)^2,high,,\n")
    assert r.status == "solved" and len(r.solution["front"]) >= 8 and r.solution["design"][0]["value"] == pytest.approx(1, abs=1e-3)
    assert all(p["f"] ** 0.5 + (-p["g"]) ** 0.5 == pytest.approx(2, abs=1e-3) for p in r.solution["front"])


def test_limits_that_clash_are_explained(tmp_path):
    r = ask(tmp_path, "r,1,5,\nh,1,5,\n", "area,2*pi*r*(r+h),low,,60\nvolume,pi*r^2*h,,100,\n")
    # A can of 100 needs 119.27 of sheet, and 60 of sheet holds 35.68.
    assert r.status == "infeasible" and "119.2" in r.summary and "35.68" in r.summary


@pytest.mark.parametrize("parameters, formulas, words", [
    ("x,0,1,\n", "f,x+y,low,,\n", "uses y"),
    ("x,0,1,\n", "f,__import__('os'),low,,\n", "calls __import__"),
    ("x,0,1,\n", "f,x.real,low,,\n", "not allowed"),
    ("x,0,1,\n", "f,(lambda: 1)(),low,,\n", "not allowed"),
    ("x,0,1,\n", "f,x +,low,,\n", "cannot be read"),
    ("x,0,1,\n", "f,x,,,\n", "aim"),
    ("x,1,0,\n", "f,x,low,,\n", "above the high end"),
    ("sin,0,1,\n", "f,1,low,,\n", "used already"),
])
def test_it_asks_about_mistakes(tmp_path, parameters, formulas, words):
    r = ask(tmp_path, parameters, formulas)
    assert r.status == "needs_input" and words in " ".join(r.questions)
