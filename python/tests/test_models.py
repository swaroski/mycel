import copy

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
EXAMPLE = BUILTIN / "models" / "example" / "problem.yaml"
solver = Solver.load("llm-optimizer")
HEAD = "kind,item,model,quality,tokens_in,tokens_out,seconds,accepted\n"


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, right, constraints=("quality >= 0.8",), accepted=False, items=100, prices="small,0,1\nlarge,0,10\n", **parameters):
    """`right` is how many of the items each model gets right. The small one fails the last items."""
    rows = [f"a,{i},{m},{int(i < n)},0,1000,{2 if m == 'small' else 5},{('yes' if i < n else 'no') if accepted else ''}\n" for m, n in right.items() for i in range(items)]
    texts = {"results": HEAD + "".join(rows), "prices": "model,input,output\n" + prices, "tasks": "kind,calls\na,1000\n"}
    for name, text in texts.items():
        (folder / f"{name}.csv").write_text(text)
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in texts}, constraints=list(constraints), parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["cost"] < r.baseline["cost"] and r.metrics["pairs_used"] == 1
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_choice(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "limits" in failed(lambda s: s["choices"][1].update(first="wren"))
    assert "cheapest" in failed(lambda s: s["choices"][0].update(first="albatross"))
    assert "measured" in failed(lambda s: s["options"][0].update(quality=0.99))
    assert "luck" in failed(lambda s: s["options"][-1].update(doubt=0.5))
    assert "complete" in failed(lambda s: s["options"].pop())
    assert "bill" in failed(lambda s: s["totals"].update(cost=1.0))


def test_a_good_average_on_few_items_is_not_enough(tmp_path):
    # 85 of 100 right happens by luck in 12.9% of cases at a true 80%, and 90 of 100 in 0.6%.
    r = ask(tmp_path, {"small": 85, "large": 98})
    assert r.status == "solved" and r.solution["choices"][0]["first"] == "large" and r.metrics["cost"] == 10
    assert {o["first"]: round(o["doubt"], 3) for o in r.solution["options"]}["small"] == 0.129
    assert ask(tmp_path, {"small": 90, "large": 98}).solution["choices"][0]["first"] == "small"
    assert ask(tmp_path, {"small": 340, "large": 392}, items=400).solution["choices"][0]["first"] == "small"


def test_a_pair_costs_what_both_calls_cost(tmp_path):
    r = ask(tmp_path, {"small": 70, "large": 98}, accepted=True, check_cost=0.0001)
    c = r.solution["choices"][0]
    # All pay 0.001 for the small one, 30 in 100 also 0.01 for the large one, and all the check.
    assert (c["first"], c["then"], c["quality"], c["sent_on"], c["seconds"]) == ("small", "large", 0.98, pytest.approx(0.3), pytest.approx(3.5))
    assert c["cost_per_call"] == pytest.approx(0.001 + 0.3 * 0.01 + 0.0001)
    assert ask(tmp_path, {"small": 70, "large": 98}, ["quality >= 0.8", "seconds <= 2.5"], accepted=True).status == "infeasible"


def test_limits_that_cannot_hold_are_explained(tmp_path):
    r = ask(tmp_path, {"small": 60, "large": 82})
    assert r.status == "infeasible" and "about" in r.summary and "would do" in r.summary
    floor = float(r.summary.split("floor of ")[1].split()[0])
    assert ask(tmp_path, {"small": 60, "large": 82}, [f"quality >= {floor}"]).status == "solved"
    assert ask(tmp_path, {"small": 60, "large": 82}, [f"quality >= {floor + 0.002:.3f}"]).status == "infeasible"
    assert "fastest takes 2" in ask(tmp_path, {"small": 90, "large": 98}, ["quality >= 0.8", "seconds <= 1"]).summary


def test_it_asks_when_a_price_or_a_floor_is_missing(tmp_path):
    assert "no price" in ask(tmp_path, {"small": 90, "large": 98}, prices="small,0,1\n").questions[0]
    assert "how good" in ask(tmp_path, {"small": 90, "large": 98}, []).questions[0]
