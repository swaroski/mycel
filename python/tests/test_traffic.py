import copy
import json
from pathlib import Path

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
EXAMPLE = BUILTIN / "traffic" / "example" / "problem.yaml"
solver = Solver.load("traffic-planner")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, roads, trips, constraints=()):
    (folder / "r.csv").write_text("from,to,capacity,minutes,b,power,add,cost\n" + "".join(",".join(map(str, r)) + "\n" for r in roads))
    (folder / "t.csv").write_text("from,to,trips\n" + "".join(f"{a},{b},{n}\n" for a, b, n in trips))
    return solver.solve(Problem(datasets={"roads": str(folder / "r.csv"), "trips": str(folder / "t.csv")}, constraints=list(constraints)))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["hours_saved"] > 0 and r.metrics["cost"] <= 16_500_000
    before, after = r.solution["simulation"]
    assert after["vehicle_hours"] < before["vehicle_hours"] and after["minutes_until_clear"] > 60
    assert r.solution["tried_every_set"] and solver.solve(problem).solution == r.solution


def test_the_checker_catches_changed_flows(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    def everyone_on_empty_roads(s):
        s["roads"], s["totals"] = r_free["roads"], {**r_free["totals"], "gap": 0.0}
        s["works"] = []

    data = solver.prepare(problem, solver.params(problem))
    r_free = solver.baseline(data).solution
    assert failed(lambda s: None) == set()
    assert "traffic adds up" in failed(lambda s: s["roads"][0].update(flow=s["roads"][0]["flow"] + 50))
    assert "times" in failed(lambda s: s["totals"].update(hours_lost=1.0))
    assert "works" in failed(lambda s: s["roads"][next(i for i, x in enumerate(s["roads"]) if x["widened"])].update(widened=False))
    assert "simulation today" in failed(lambda s: s["simulation"][0].update(vehicle_hours=3000)) and "simulation today" in failed(lambda s: s["simulation"][0].update(trips=9))
    assert "saving" in failed(lambda s: s["today"].update(vehicle_hours=s["today"]["vehicle_hours"] * 2))
    # The trips all arrive, and drivers would still change their way.
    assert "nobody gains by switching" in failed(everyone_on_empty_roads) and "traffic adds up" not in failed(everyone_on_empty_roads)


# Braess's network: 6 vehicles, and a road that makes everyone later.
def braess(middle):
    # minutes = free * (1 + b * flow): 10 * flow, and 50 + flow.
    slow, wide = ("1", "0.0001", "100000", "1"), ("1", "50", "0.02", "1")
    return [("s", "a", *slow, "", ""), ("s", "b", *wide, "", ""), ("a", "t", *wide, "", ""), ("b", "t", *slow, "", ""), ("a", "b", 1 if middle else 0.0001, 10, 0.1, 1, 5 if not middle else "", 100 if not middle else "")]


def test_a_new_road_can_make_everyone_later(tmp_path):
    without, with_ = ask(tmp_path, braess(True)[:4], [("s", "t", 6)]), ask(tmp_path, braess(True), [("s", "t", 6)])
    assert without.metrics["vehicle_hours"] == pytest.approx(6 * 83 / 60, abs=0.02)
    assert with_.metrics["vehicle_hours"] == pytest.approx(6 * 92 / 60, abs=0.02)
    # Offered as works, it is not bought, and the answer says why.
    offer = ask(tmp_path, braess(False), [("s", "t", 6)], ["budget <= 1000"])
    assert offer.status == "solved" and offer.metrics["cost"] == 0
    assert any("would cost drivers" in f.text for f in offer.findings)


def test_two_roads_between_the_same_places_share_the_traffic(tmp_path):
    r = ask(tmp_path, [("a", "b", 100, 10, 1, 1, "", ""), ("a", "b", 100, 10, 1, 1, "", "")], [("a", "b", 100)])
    assert r.status == "solved" and [x["flow"] for x in r.solution["roads"]] == pytest.approx([50, 50], abs=0.1)


def test_what_cannot_be_answered_is_explained(tmp_path):
    road = ("a", "b", 100, 10, "", "", "", "")
    assert "b to a" in ask(tmp_path, [road], [("b", "a", 5)]).summary
    assert "no road goes there" in ask(tmp_path, [road], [("a", "c", 5)]).questions[0]
    assert "nothing to spend it on" in ask(tmp_path, [road], [("a", "b", 5)], ["budget <= 5"]).questions[0]
    assert "both" in ask(tmp_path, [("a", "b", 100, 10, "", "", 5, "")], [("a", "b", 5)]).questions[0]
    assert "above zero" in ask(tmp_path, [("a", "b", 0, 10, "", "", "", "")], [("a", "b", 5)]).questions[0]


def test_the_example_notebook_runs_and_shows_what_it_prints(capsys):
    path = Path(__file__).parents[1] / "examples" / "first-solve.ipynb"
    names = {}
    for cell in json.loads(path.read_text("utf-8"))["cells"]:
        if cell["cell_type"] == "code":
            exec("".join(cell["source"]), names)
            assert capsys.readouterr().out == "".join(cell["outputs"][0]["text"])
