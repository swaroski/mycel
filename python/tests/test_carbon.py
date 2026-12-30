import copy
import itertools
import random

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("carbon-optimizer")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, measures, constraints=(), plan=None, **parameters):
    (folder / "m.csv").write_text(measures)
    datasets = {"measures": str(folder / "m.csv")}
    if plan:
        (folder / "p.csv").write_text(plan)
        datasets["plan"] = str(folder / "p.csv")
    return solver.solve(Problem(datasets=datasets, constraints=list(constraints), parameters=parameters))


def test_the_example_is_cheaper_than_going_down_the_list(example):
    _, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["total_cost"] < 0.5 * r.baseline["total_cost"]
    start = {m["measure"]: m["start"] for m in r.solution["measures"] if m["start"]}
    assert start["Roof insulation"] <= start["Solar roof"]


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    def start(s, name, year):
        next(m for m in s["measures"] if m["measure"] == name)["start"] = year

    assert failed(lambda s: None) == set()
    assert "rules" in failed(lambda s: start(s, "Roof insulation", None))
    assert "no cheaper neighbor" in failed(lambda s: start(s, "New windows", "2030"))
    assert "figures" in failed(lambda s: s["totals"].update(total_cost=1.0))
    assert "curve" in failed(lambda s: s["curve"][-1].update(total_cost=1.0))


def test_it_finds_the_best_of_every_choice(tmp_path):
    luck = random.Random(5)
    for _ in range(5):
        rows = [(luck.randint(10, 60), luck.randint(3, 20), luck.randint(2, 9), luck.randint(-6, 6), luck.choice(["", "", "g"])) for _ in range(6)]
        budgets, target = (luck.randint(50, 120), luck.randint(50, 120)), luck.randint(20, 35)
        best = None
        for pick in itertools.product((None, 0, 1), repeat=6):
            taken = [(r, t) for r, t in zip(rows, pick) if t is not None]
            if pick[1] is not None and (pick[0] is None or pick[0] > pick[1]):  # the second comes after the first
                continue
            if sum(r[4] == "g" for r, _ in taken) > 1 or sum(r[1] for r, _ in taken) < target or any(sum(r[0] for r, t in taken if t == y) > budgets[y] for y in (0, 1)):
                continue
            cost = sum((r[0] / r[2] + r[3]) * (2 - t) for r, t in taken)
            best = cost if best is None else min(best, cost)
        text = "measure,cost,tonnes,years,yearly,after,group\n" + "".join(f"m{i},{c},{t},{y},{o},{'m0' if i == 1 else ''},{g}\n" for i, (c, t, y, o, g) in enumerate(rows))
        r = ask(tmp_path, text, plan=f"year,budget,target\n1,{budgets[0]},\n2,{budgets[1]},{target}\n")
        assert (r.status, r.metrics.get("total_cost")) == (("infeasible", None) if best is None else ("solved", pytest.approx(best, abs=0.01)))


def test_a_target_out_of_reach_is_explained(tmp_path):
    text = "measure,cost,tonnes,years\na,100,10,10\nb,300,20,10\n"
    assert ask(tmp_path, text, ["tonnes >= 30"]).metrics["upfront"] == 400
    r = ask(tmp_path, text, ["tonnes >= 30", "budget <= 350"])
    assert r.status == "infeasible" and "at most 20 tonnes" in r.summary and "at least 400" in r.summary
    assert "Add measures" in ask(tmp_path, text, ["tonnes >= 31"]).summary


def test_files_with_mistakes_are_asked_about(tmp_path):
    text = "measure,cost,tonnes,years,after,from\na,100,10,10,c,\n"
    assert "c in `after`" in ask(tmp_path, text, ["tonnes >= 5"]).questions[0]
    assert "2031" in ask(tmp_path, text.replace("c,", ",2031"), ["tonnes >= 5"], plan="year\n2030\n").questions[0]
    assert "how many tonnes" in ask(tmp_path, text.replace("c,", ",")).questions[0]
