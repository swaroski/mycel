import copy
import itertools
import random

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("water-optimizer")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, constraints=(), parameters=None, **tables):
    for name, text in tables.items():
        (folder / f"{name}.csv").write_text(text)
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in tables}, constraints=list(constraints), parameters=parameters or {}))


def test_the_example_beats_the_same_cut_for_everyone(example):
    _, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["net_value"] > 1.1 * r.baseline["net_value"]
    values = [s["net_value"] for s in r.solution["scenarios"] if s["possible"]]
    assert len(values) == 3 and values == sorted(values)  # more water never brings less


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed}

    assert failed(lambda s: None) == set()
    assert "deliveries" in failed(lambda s: s["deliveries"][0].update(source="Nowhere"))
    assert "sources" in failed(lambda s: s["deliveries"].pop())
    assert "value" in failed(lambda s: s["totals"].update(value=1.0))
    assert "scenarios" in failed(lambda s: s["scenarios"][-1].update(net_value=1.0))


def test_it_finds_the_best_of_every_whole_plan(tmp_path):
    luck = random.Random(3)
    for _ in range(6):
        want = {(u, p): (luck.randint(1, 5), luck.randint(1, 9)) for u in "AB" for p in "12"}
        comes, holds, price = [luck.randint(1, 6), luck.randint(0, 3)], luck.randint(0, 4), luck.randint(0, 3)
        best = max(
            sum(g * (want[k][1] - price) for k, g in zip(want, got))
            for got in itertools.product(*(range(d + 1) for d, _ in want.values()))
            # A in 1 and 2, then B in 1 and 2.
            if (first := got[0] + got[2]) <= comes[0] and got[1] + got[3] <= comes[1] + min(holds, comes[0] - first)
        )
        r = ask(
            tmp_path, demands="user,period,demand,value\n" + "".join(f"{u},{p},{d},{v}\n" for (u, p), (d, v) in want.items()),
            sources=f"source,period,available,cost\nlake,1,{comes[0]},{price}\nlake,2,{comes[1]},{price}\n", storage=f"source,capacity\nlake,{holds}\n",
        )
        assert r.status == "solved" and r.solution["totals"]["net_value"] == pytest.approx(best, abs=1e-3)


def test_a_field_is_given_up_when_half_the_water_ruins_two(tmp_path):
    # Each field loses 1.5 times the missing share. Half the water each leaves 25, all of it to one leaves 100.
    tables = {"demands": "user,period,demand,response\nA,1,10,1.5\nB,1,10,1.5\n", "harvests": "user,harvest\nA,100\nB,100\n"}
    r = ask(tmp_path, sources="source,period,available\nriver,1,10\n", **tables)
    assert r.status == "solved" and r.metrics["net_value"] == 100 and sorted(u["value"] for u in r.solution["users"]) == [0, 100]
    both = ask(tmp_path, ["served >= 0.5"], sources="source,period,available\nriver,1,10\n", **tables)
    assert both.status == "solved" and both.metrics["net_value"] == 50


def test_without_values_the_shortage_is_shared(tmp_path):
    r = ask(tmp_path, demands="user,period,demand\nA,1,30\nB,1,10\n", sources="source,period,available\nriver,1,20\n")
    assert r.solution["goal"] == "shortage" and [u["share"] for u in r.solution["users"]] == [pytest.approx(0.5, abs=1e-4)] * 2


def test_limits_that_cannot_hold_are_explained(tmp_path):
    tables = {"demands": "user,period,demand,minimum\nA,1,30,15\nB,1,10,10\n", "sources": "source,period,available,cost\nriver,1,20,2\n"}
    r = ask(tmp_path, **tables)
    assert r.status == "infeasible" and "5 m³ more" in r.summary
    tables["sources"] = tables["sources"].replace("20,2", "30,2")
    assert "costs 50.00" in ask(tmp_path, ["budget <= 40"], **tables).summary
    # B needs its 10, so A can get 20 of its 30.
    assert "at most 66.6%" in ask(tmp_path, ["served >= 0.9"], **tables).summary
    assert ask(tmp_path, ["served <= 0.9"], **tables).status == "needs_input"


def test_files_with_mistakes_are_asked_about(tmp_path):
    sources = "source,period,available\nriver,1,20\nriver,2,5\n"
    assert "period 3" in ask(tmp_path, demands="user,period,demand\nA,3,30\n", sources=sources).questions[0]
    assert "above the demand" in ask(tmp_path, demands="user,period,demand,minimum\nA,1,3,4\n", sources=sources).questions[0]
    assert "each of the 2 periods" in ask(tmp_path, demands="user,period,demand\nA,1,3\n", sources=sources + "well,2,5\n").questions[0]
    assert "worth to B" in ask(tmp_path, demands="user,period,demand,value\nA,1,3,4\nB,1,3,\n", sources=sources).questions[0]
