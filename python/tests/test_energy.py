import copy
import datetime as dt
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "energy" / "example" / "problem.yaml"
solver = Solver.load("energy-saver")


def solve(folder, readings, tariffs="tariff,price\nflat,0.5\n", measures="", **more):
    files = {}
    for role, text in (("readings", readings), ("tariffs", tariffs), ("measures", measures)):
        if text:
            (folder / f"{role}.csv").write_text(text)
            files[role] = str(folder / f"{role}.csv")
    return solver.solve(Problem(datasets=files, **more))


def hourly(days, use=lambda at: 1.0, step=60):
    at, rows = dt.datetime(2025, 1, 6), ["timestamp,kwh"]
    for _ in range(days * 24 * 60 // step):
        rows.append(f"{at:%Y-%m-%d %H:%M},{use(at)}")
        at += dt.timedelta(minutes=step)
    return "\n".join(rows) + "\n"


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def test_example_finds_the_weekend_the_fan_was_left_on(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["yearly_saving"] > 0 and r.metrics["upfront_cost"] <= 5000
    first = r.solution["unusual"][0]
    assert first["from"] == "2025-06-13 18:00" and first["to"] == "2025-06-16 07:00"
    assert solver.solve(problem).solution == r.solution


def test_bills_worked_out_by_hand(tmp_path):
    # 1 kWh each hour for 28 days: a year is 8,760 kWh. By day (07 to 23) 16 of 24 hours.
    tariffs = "tariff,price,from,to,standing_per_day\nflat,0.30,,,0.10\nsplit,0.36,07:00,23:00,0\nsplit,0.12,23:00,07:00,0\n"
    r = solve(tmp_path, hourly(28), tariffs)
    costs = {t["tariff"]: t["yearly_cost"] for t in r.solution["tariffs"]}
    assert costs == {"flat": 2664.5, "split": 2452.8} and r.solution["tariff"] == "split"
    assert solve(tmp_path, hourly(28, lambda at: 0.25, 15), tariffs).solution["tariffs"] == r.solution["tariffs"]
    weekend = "tariff,price,days\nflat,0.3,\nw,0.35,weekdays\nw,0.07,weekends\n"
    assert solve(tmp_path, hourly(28), weekend).solution["tariffs"][1]["yearly_cost"] == round(8760 * (5 * 0.35 + 2 * 0.07) / 7, 2)


def test_overlapping_measures_and_limits_by_hand(tmp_path):
    # 4,380 a year. Two halves in a row leave a quarter, so the second saves 1,095 and not 2,190.
    measures = "measure,saves_percent,cost,years\na,50,1000,10\nb,50,10000,10\nc,50,12000,10\n"
    r = solve(tmp_path, hourly(28), measures=measures)
    assert r.solution["measures"] == ["a", "b"] and r.metrics["yearly_cost"] == 1095
    assert solve(tmp_path, hourly(28), measures=measures, constraints=["budget <= 10500"]).solution["measures"] == ["a"]
    assert solve(tmp_path, hourly(28), measures=measures, constraints=["payback_years <= 0.4"]).solution["measures"] == []
    assert r.metrics["net_yearly_saving"] == 4380 - 1095 - 1100


@pytest.mark.parametrize("seed", range(6))
def test_picks_the_best_of_all_combinations(tmp_path, seed):
    r = random.Random(seed)
    rows = [(f"m{i}", r.randint(3, 40), r.randint(100, 9000), r.randint(3, 15), *r.choice([(0, 24), (8, 18), (22, 6)])) for i in range(6)]
    measures = "measure,saves_percent,cost,years,from,to\n" + "".join(f"{n},{s},{c},{y},{a}:00,{b}:00\n" for n, s, c, y, a, b in rows)
    found = solve(tmp_path, hourly(28), measures=measures, constraints=["budget <= 9000"])

    def net(picks):
        cost = 0.0
        for h in range(24):
            use = 1.0
            for _, s, _, _, a, b in picks:
                if a <= h < b or (a > b and (h >= a or h < b)):
                    use *= 1 - s / 100
            cost += use * 0.5 * 365
        return cost + sum(c / y for _, _, c, y, _, _ in picks)

    best = min((p for n in range(7) for p in itertools.combinations(rows, n) if sum(x[2] for x in p) <= 9000), key=net)
    assert found.status == "solved" and set(found.solution["measures"]) == {p[0] for p in best}


def test_a_steady_building_has_nothing_unusual_and_a_fault_shows(tmp_path):
    def office(at, fault=False):
        k = 5.0 if at.weekday() < 5 and 8 <= at.hour < 18 else 1.0
        return round((k + (3 if fault and dt.datetime(2025, 3, 8) <= at < dt.datetime(2025, 3, 9) else 0)) * (1 + 0.03 * ((at.day * 7 + at.hour * 5) % 11 - 5) / 5), 3)

    assert solve(tmp_path, hourly(84, office)).solution["unusual"] == []
    events = solve(tmp_path, hourly(84, lambda at: office(at, True))).solution["unusual"]
    assert [(e["from"], e["to"]) for e in events] == [("2025-03-08 00:00", "2025-03-08 23:00")]


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed}

    assert failed(lambda s: None) == set()
    assert "bill" in failed(lambda s: s["totals"].update(yearly_cost=1.0))
    assert "bill" in failed(lambda s: s["totals"].update(yearly_saving=9999.0))
    assert "tariffs" in failed(lambda s: s["tariffs"][0].update(yearly_cost=1.0))
    assert "limits" in failed(lambda s: s["measures"].append("Heat pump instead of electric heaters"))
    assert "no_better_neighbor" in failed(lambda s: s["measures"].pop(1))
    assert "known" in failed(lambda s: s["measures"].append("Magic"))
    assert "unusual" in failed(lambda s: s["unusual"][0].update(kwh=1.0))


def test_bad_input_is_asked_about(tmp_path):
    assert "no prices for Monday 00:00" in solve(tmp_path, hourly(28), "tariff,price,from,to\nx,1,07:00,23:00\n").questions[0]
    assert "2 prices" in solve(tmp_path, hourly(28), "tariff,price\nx,1\nx,2\n").questions[0]
    assert "two weeks" in solve(tmp_path, hourly(3)).questions[0]
    assert "hour or less" in solve(tmp_path, "timestamp,kwh\n2025-01-01,5\n2025-01-02,5\n").questions[0]
    assert "own time" in solve(tmp_path, hourly(28) + hourly(28).split("\n", 1)[1]).questions[0]
    assert "between 0 and 100" in solve(tmp_path, hourly(28), measures="measure,saves_percent,cost,years\na,150,1,1\n").questions[0]


def test_the_forecast_is_tested_on_days_it_had_not_seen(example, tmp_path):
    problem, r = example
    f = r.solution["forecast"]
    assert len(f["days"]) == len(f["tested"]) == 14 and f["days"][0]["from"] == "2026-01-01 00:00"

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s["forecast"])
        return "forecast" in {c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed}

    assert not failed(lambda f: None)
    assert failed(lambda f: f.update(error=0.01)) and failed(lambda f: f["tested"][0].update(used=1.0)) and failed(lambda f: f["days"][0].update(kwh=f["days"][0]["kwh"] * 3)) and failed(lambda f: f["days"].pop(3))
    # Nine weeks that repeat, at 0.5 a kWh: the next week costs what each one did.
    r = solve(tmp_path, hourly(63, lambda at: 2.0 if at.weekday() < 5 else 1.0), parameters={"forecast_days": 7})
    assert (r.solution["forecast"]["kwh"], r.solution["forecast"]["cost"], r.solution["forecast"]["error"]) == (288, 144, 0)
    assert solve(tmp_path, hourly(21), parameters={"forecast_days": 14}).solution["forecast"] is None


def test_interest_makes_a_measure_dearer(tmp_path):
    # 8,760 kWh at 0.5 is 4,380 a year, and 10% of it 438. Over 10 years 4,000 costs 400 a year, and 518 with 5% interest.
    measures = "measure,saves_percent,cost,years\nlamps,10,4000,10\n"
    assert solve(tmp_path, hourly(28), measures=measures).solution["measures"] == ["lamps"]
    r = solve(tmp_path, hourly(28), measures=measures, parameters={"interest_percent": 5})
    assert r.status == "solved" and r.solution["measures"] == []
