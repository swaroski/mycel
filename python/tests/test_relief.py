import copy
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
FOLDER = BUILTIN / "relief"
solver = Solver.load(str(FOLDER))


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(FOLDER / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, depots, needs, roads, constraints=(), **parameters):
    heads = {"depots": "depot,item,tons,period", "needs": "place,item,tons,priority,period", "roads": "from,to,hours,tons_per_period,opens"}
    files = {}
    for role, rows in (("depots", depots), ("needs", needs), ("roads", roads)):
        files[role] = str(folder / f"{role}.csv")
        (folder / f"{role}.csv").write_text(heads[role] + "\n" + "\n".join(rows) + "\n")
    return solver.solve(Problem(datasets=files, constraints=list(constraints), parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["weighted_waiting"] < r.baseline["weighted_waiting"] and r.metrics["lowest_share"] >= 0.4
    assert not any("Carrow > Eskdale" in d["route"] for d in r.solution["deliveries"])
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    first = next(d for d in r.solution["deliveries"] if d["route"].count(">") == 1)
    at = r.solution["deliveries"].index(first)
    assert failed(lambda s: None) == set()
    assert "roads and stock" in failed(lambda s: s["deliveries"][at].update(tons=500.0))
    assert "roads and stock" in failed(lambda s: s["deliveries"][at].update(route=f"{first['depot']} > Eskdale > {first['place']}"))
    assert "no better plan" in failed(lambda s: s["deliveries"].pop(at))
    assert "no better plan" in failed(lambda s: s.update(bound=s["bound"] * 1.01))
    assert "figures" in failed(lambda s: s["places"][0].update(share=0.5))


def test_answers_known_by_hand(tmp_path):
    depots, needs, roads = ["D,water,10,"], ["A,water,8,2,", "B,water,8,1,"], ["D,A,1,,", "D,B,1,,"]
    # Six tons a period: all to A first, then the other two to A and the last two to B.
    r = ask(tmp_path, depots, needs, roads, ["truck_hours <= 12"], periods=2, load=1)
    assert r.status == "solved" and r.metrics["weighted_waiting"] == pytest.approx(18)
    # With half for everybody, B gets four and A stays two short.
    r = ask(tmp_path, depots, needs, roads, ["truck_hours <= 12", "lowest_share >= 50%"], periods=2, load=1)
    assert r.metrics["weighted_waiting"] == pytest.approx(20) and r.metrics["lowest_share"] == pytest.approx(0.5)
    # A road that opens in period 2 makes B wait for one period, and a narrow one lets three tons a period through.
    r = ask(tmp_path, ["D,water,99,"], needs, ["D,A,1,3,", "D,B,1,,2"], periods=3, load=1)
    assert r.metrics["weighted_waiting"] == pytest.approx(2 * (5 + 2) + 8)


def test_limits_that_cannot_hold_are_explained(tmp_path):
    depots, needs, roads = ["D,water,10,"], ["A,water,8,2,", "B,water,8,1,"], ["D,A,1,,", "D,B,1,,"]
    r = ask(tmp_path, depots, needs, roads, ["lowest_share >= 70%"], periods=2)
    assert r.status == "infeasible" and "62.5%" in r.summary
    r = ask(tmp_path, depots, needs, roads, ["lowest_share >= 60%", "truck_hours <= 1"], periods=2, load=1)
    assert r.status == "infeasible" and "9.6 truck hours" in r.summary
    r = ask(tmp_path, depots, needs, ["D,A,1,,", "D,B,1,,never"], ["lowest_share >= 10%"])
    assert r.status == "infeasible" and "B (water)" in r.summary
    assert ask(tmp_path, depots, needs, ["D,A,1,,", "D,B,1,,never"]).status == "solved"
    assert "no road leads to C" in ask(tmp_path, depots, ["C,water,1,,"], roads).questions[0]
    assert "twice" in ask(tmp_path, depots, needs, [*roads, "B,D,2,,"]).questions[0]


def test_random_networks_are_proven_best(tmp_path):
    luck = random.Random(3)
    for _ in range(12):
        towns = [f"t{k}" for k in range(9)]
        roads = [f"{towns[luck.randrange(k)]},{towns[k]},{luck.randint(1, 5)},{luck.choice(['', luck.randint(5, 30)])},{luck.choice(['', 1, 2, 'never' if k > 5 else 1])}" for k in range(1, 9)]
        roads += [f"t{a},t{a + 3},{luck.randint(1, 9)},," for a in range(0, 6, 2) if not any(r.startswith((f"t{a},t{a + 3},", f"t{a + 3},t{a},")) for r in roads)]
        depots = [f"t{luck.randrange(3)},{i},{luck.randint(5, 60)},{luck.randint(1, 2)}" for i in "xy" for _ in range(2)]
        needs = [f"{t},{i},{luck.randint(1, 20)},{luck.randint(1, 5)},{luck.randint(1, 3)}" for t in towns[3:] for i in "xy"]
        r = ask(tmp_path, depots, needs, roads, [f"truck_hours <= {luck.randint(10, 60)}"], periods=4, load=2)
        assert r.status == "solved" and r.metrics["weighted_waiting"] <= r.baseline["weighted_waiting"] + 1e-3, r.summary
