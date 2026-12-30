import copy
import datetime as dt

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("renewable-planner")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, equipment, constraints=(), skip=None, sun=1.0, **parameters):
    """Three days that need 1 kWh every hour, with sun from 6 to 18."""
    start = dt.datetime(2025, 6, 1)
    rows = [f"{start + dt.timedelta(hours=i)},1,{sun if 6 <= i % 24 < 18 else 0}" for i in range(72) if i != skip]
    (folder / "h.csv").write_text("time,demand,solar\n" + "\n".join(rows) + "\n")
    (folder / "e.csv").write_text("item,cost,years\n" + equipment)
    return solver.solve(Problem(datasets={"hours": str(folder / "h.csv"), "equipment": str(folder / "e.csv")}, constraints=list(constraints), parameters={"price": 0.5, "battery_efficiency": 1, **parameters}))


def test_the_example_beats_round_sizes_and_keeps_its_limits(example):
    _, r = example
    assert r.status == "solved" and r.metrics["gap"] < 1e-5 and r.metrics["yearly_cost"] < r.baseline["yearly_cost"]
    assert r.metrics["upfront_cost"] <= 150_000.01 and r.metrics["renewable_share"] >= 0.6
    # Knowing the weather ahead can only help.
    assert r.solution["simple_rule"]["yearly_cost"] >= r.metrics["yearly_cost"] - 0.01


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed}

    assert failed(lambda s: None) == set()
    assert "hours" in failed(lambda s: s["hours"][30].update(grid=0.0, stored=0.0))
    assert "equipment" in failed(lambda s: s["sizes"][0].update(size=900.0))
    assert "cost" in failed(lambda s: s["totals"].update(yearly_cost=1.0))
    assert "bound" in failed(lambda s: s["hours"][30].update(stored_worth=0.0))
    assert "curve" in failed(lambda s: s["curve"].pop())


def test_it_finds_the_sizes_known_by_hand(tmp_path):
    # One kW covers the day. A second one fills 12 kWh for the night, which costs 100 + 120 a year and saves 2,190.
    alone = ask(tmp_path, "solar,1000,10\n")
    assert alone.status == "solved" and alone.solution["sizes"][0]["size"] == pytest.approx(1) and alone.metrics["yearly_cost"] == pytest.approx(100 + 2190)
    both = ask(tmp_path, "solar,1000,10\nbattery,100,10\n")
    assert [s["size"] for s in both.solution["sizes"]] == [pytest.approx(2), pytest.approx(12)]
    assert both.metrics["yearly_cost"] == pytest.approx(320) and both.metrics["renewable_share"] == 1
    # At 20 times the price the grid is cheaper.
    assert ask(tmp_path, "solar,50000,10\n").summary.startswith("Buy nothing")


def test_limits_that_cannot_hold_are_explained(tmp_path):
    r = ask(tmp_path, "solar,1000,10\nbattery,100,10\n", ["budget <= 1000", "renewable_share >= 100%"])
    assert r.status == "infeasible" and "3,200" in r.summary and "at most 50%" in r.summary
    assert "at most 50%" in ask(tmp_path, "solar,1000,10\n", ["renewable_share >= 60%"]).summary


def test_files_with_mistakes_are_asked_about(tmp_path):
    assert "one hour after" in ask(tmp_path, "solar,1000,10\n", skip=30).questions[0]
    assert "per kW" in ask(tmp_path, "solar,1000,10\n", sun=40).questions[0]
    assert "needs the columns wind" in ask(tmp_path, "wind,1000,10\n").questions[0]
    assert "`most`" in ask(tmp_path, "solar,1000,10\n", feed_in=0.4).questions[0]
    assert "feed_in" in ask(tmp_path, "solar,1000,10\n", feed_in=0.6).questions[0]
