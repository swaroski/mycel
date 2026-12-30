import copy
import datetime as dt

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "billing" / "example" / "problem.yaml"
START = dt.date(2025, 3, 3)  # a Monday
solver = Solver.load("cloud-costs")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, rows, head="date,service,cost", **parameters):
    (folder / "b.csv").write_text(head + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows))
    return solver.solve(Problem(datasets={"bill": str(folder / "b.csv")}, parameters=parameters))


def days(service, costs, *more):
    return [(START + dt.timedelta(i), service, c, *more) for i, c in enumerate(costs)]


def test_example_finds_each_planted_rise(example):
    problem, r = example
    assert r.status == "solved" and solver.solve(problem).solution == r.solution
    found = {x["service"]: (x["from"], next(p["name"] for p in x["parts"] if p["kind"] == "resource")) for x in r.solution["rises"]}
    assert found == {"Compute": ("2025-02-14", "compute-1"), "Database": ("2025-02-22", "database-3"), "Object storage": ("2025-02-18", "object-storage-3"), "Logging": ("2025-02-01", "logging-2")}
    assert not any(x["over"] for x in r.solution["rises"])


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "rises" in failed(lambda s: s["rises"][0].update(extra=1.0))
    assert "rises" in failed(lambda s: s["rises"][0].update(over=True))
    assert "rises" in failed(lambda s: s["rises"][0].update({"compared_with": [s["rises"][0]["from"]] * 14}))
    assert "where" in failed(lambda s: s["rises"][0]["parts"][0].update(name="elsewhere"))
    assert "where" in failed(lambda s: s["rises"][0]["usage"].update(price_after=9.0))
    assert "complete" in failed(lambda s: (s["rises"].pop(0), s["totals"].update(rises=3)))
    assert "totals" in failed(lambda s: s["services"][0].update(total=1.0)) and "totals" in failed(lambda s: s["chart"][0]["points"][0].update(cost=1.0))
    assert "totals" in failed(lambda s: s.update(credits=[5, 5]))


def test_a_spike_a_step_on_a_step_and_what_is_usual(tmp_path):
    week = [10, 10, 10, 10, 10, 2, 2]
    # Weekends are cheap every week, and that is no rise.
    assert ask(tmp_path, days("a", week * 6)).solution["rises"] == []
    spike = ask(tmp_path, days("a", week * 3 + [10, 40, 40] + week[3:] + week * 2)).solution["rises"]
    assert [(x["from"], x["to"], x["over"], x["extra"]) for x in spike] == [("2025-03-25", "2025-03-26", True, 60)]
    steps = ask(tmp_path, days("a", [10] * 30 + [20] * 30 + [40] * 20)).solution["rises"]
    assert [(x["from"], x["before_per_day"], x["after_per_day"], x["over"]) for x in steps] == [("2025-05-02", 20, 40, False), ("2025-04-02", 10, 20, False)]
    new = ask(tmp_path, days("a", [10] * 40) + [(START + dt.timedelta(d), "b", 7) for d in range(25, 40)]).solution["rises"]
    assert [(x["service"], x["before_per_day"], x["extra"]) for x in new] == [("b", 0, 105)]


def test_monthly_fees_and_credits(tmp_path):
    monthly = [("2025-01-01", "plan", 500), ("2025-02-01", "plan", 500), ("2025-03-01", "plan", 500), ("2025-04-01", "plan", 900)]
    daily = [(dt.date(2025, 1, 1) + dt.timedelta(d), "a", 10) for d in range(100)]
    assert [(x["service"], x["from"], x["before_per_day"]) for x in ask(tmp_path, daily + monthly).solution["rises"]] == [("plan", "2025-04-01", 0)]
    r = ask(tmp_path, daily + [("2025-01-10", "a", -9)])
    assert r.status == "solved" and r.solution["rises"] == [] and r.metrics["total"] == 991


def test_a_dearer_price_is_told_from_more_use(tmp_path):
    rows = days("a", [10] * 20, 5, "GB") + [(START + dt.timedelta(d), "a", 15, 5, "GB") for d in range(20, 40)]
    r = ask(tmp_path, rows, "date,service,cost,usage,unit")
    u = r.solution["rises"][0]["usage"]
    assert (u["before_per_day"], u["after_per_day"], u["price_before"], u["price_after"]) == (5, 5, 2, 3)
    assert any("+50%" in f.text for f in r.findings)


def test_focus_files_and_bad_bills(tmp_path):
    head = "BilledCost,ChargePeriodStart,ServiceName,RegionId,BillingCurrency"
    rows = [(10 if d < 20 else 30, f"{START + dt.timedelta(d)}T00:00:00Z", "VMs", "eu" if n else "NULL", "EUR") for d in range(40) for n in range(2)]
    r = ask(tmp_path, rows, head)
    assert r.status == "solved" and r.solution["rises"][0]["extra"] == 800 and r.solution["currency"] == "EUR"
    assert "14" in ask(tmp_path, days("a", [1] * 14)).questions[0]
    assert "one currency" in ask(tmp_path, [*days("a", [1] * 20, "EUR"), *days("b", [1] * 20, "USD")], "date,service,cost,currency").questions[0]
    assert "cost" in ask(tmp_path, days("a", ["much"] * 20)).questions[0]
