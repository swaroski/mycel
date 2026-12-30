import copy
import random

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("demand-forecaster")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, rows, **parameters):
    (folder / "s.csv").write_text("date,item,quantity\n" + "".join(f"{d},{i},{q}\n" for d, i, q in rows))
    return solver.solve(Problem(datasets={"sales": str(folder / "s.csv")}, parameters=parameters))


def month(n):
    return f"{2020 + n // 12}-{n % 12 + 1:02d}-01"


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["tested_error"] < r.metrics["simple_error"]
    assert r.solution["too_new"] == ["Compost bin"]
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_changed_numbers(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "forecasts" in failed(lambda s: s["forecasts"][3].update(high=s["forecasts"][3]["high"] + 5))
    assert "choice" in failed(lambda s: s["items"][0].update(method="same period a year before"))
    assert "backtest" in failed(lambda s: s["tests"][0].update(inside_range=s["tests"][0]["inside_range"] + 1))
    assert "backtest" in failed(lambda s: s["totals"].update(tested_error=0.05))
    assert "items" in failed(lambda s: s["items"][2].update(sold_before=1))
    assert "complete" in failed(lambda s: s["forecasts"].pop())


def test_what_follows_a_rule_is_forecast_exactly(tmp_path):
    shape = [5, 9, 14, 30, 42, 50, 38, 27, 20, 11, 7, 4]
    r = ask(tmp_path, [(month(n), item, q) for n in range(48) for item, q in (("yearly", shape[n % 12]), ("steady", 12))], horizon=6)
    said = {(f["item"], f["period"]): (f["low"], f["forecast"], f["high"]) for f in r.solution["forecasts"]}
    assert r.status == "solved"
    for n in range(48, 54):
        assert said["steady", month(n)] == pytest.approx((12, 12, 12))
        assert said["yearly", month(n)] == pytest.approx((shape[n % 12],) * 3, abs=1e-3)


@pytest.mark.parametrize("period, horizon", [("day", 7), ("week", 4), ("month", 3)])
def test_single_sales_are_added_up_and_an_unfinished_period_is_left_out(tmp_path, period, horizon):
    import datetime as dt

    luck, start = random.Random(3), dt.date(2024, 1, 3)
    rows = [(start + dt.timedelta(d), item, luck.randint(1, 9)) for d in range(500) for item in "abc" if luck.random() < 0.8]
    r = ask(tmp_path, rows, period=period, horizon=horizon)
    assert r.status == "solved"
    # The sales end on Friday, 16 May 2025.
    assert r.solution["forecasts"][0]["period"] == {"day": "2025-05-17", "week": "2025-05-19", "month": "2025-05-01"}[period]
    # With nothing to learn, the range should still hold most of the time.
    assert r.metrics["inside_range"] > 0.6


def test_it_asks_when_there_is_too_little(tmp_path):
    short = ask(tmp_path, [(month(n), "a", 5) for n in range(10)], horizon=6)
    assert short.status == "needs_input" and "needs 20 whole months" in short.questions[0]
    assert "line 2" in ask(tmp_path, [("03/04/2025", "a", 5)]).questions[0]
    assert "no sales up to" in ask(tmp_path, [(month(3), "a", 5)], until="2019-01-01").questions[0]
