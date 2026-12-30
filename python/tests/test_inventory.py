import csv
import itertools
import sys

import numpy as np
import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

FOLDER = BUILTIN / "inventory" / "example"
SOLVER = Solver.load("inventory-optimizer")
PACKAGE = type(SOLVER).__module__.rsplit(".", 1)[0]
model, check = sys.modules[f"{PACKAGE}.model"], sys.modules[f"{PACKAGE}.check"]


def problem(**changes):
    base = {"datasets": {"sales": str(FOLDER / "sales.csv"), "inventory": str(FOLDER / "inventory.csv")}, "constraints": ["service_level >= 95%"], "parameters": {"until": "2011-09-09"}, "seed": 1}
    return Problem(**{**base, **changes})


@pytest.fixture(scope="module")
def solved():
    return SOLVER.solve(problem())


def item(**changes):
    return model.Item(**{"sku": "a", "location": "", "on_hand": 0, "on_order": 0, "unit_cost": 4.0, "order_cost": 10, "lead": 2, "min_order": 1, "pack": 1, "supplier": "", **changes})


def test_the_two_simulators_agree():
    pick = np.random.default_rng(0)
    for lead, minimum, pack in itertools.product((0, 1, 4), (1, 30), (1, 12)):
        demand = pick.poisson(9, size=(1, 13)).astype(float)
        thing = item(lead=lead, min_order=minimum, pack=pack)
        ran = model.simulate(thing, np.array([20]), np.array([55]), demand, 0.25)
        met, held, orders = check.run_policy(list(demand[0]), 20, 55, lead, minimum, pack)
        assert ran["met"][0] == pytest.approx(met)
        assert ran["cost"][0] == pytest.approx(held * 13 * 4.0 * 0.25 * 7 / 365 + orders * 10)


def test_a_week_worked_out_by_hand():
    # Stock 10, sell 6, order up to 10 (6 units) at the end of week 1; one week of
    # lead time, so they are there in week 3. Week 2 has only 4 of the 5 asked for,
    # and orders nothing, because the 6 on their way count.
    met, held, orders = check.run_policy([6, 5, 1], 4, 10, 1, 1, 1)
    assert (met, orders) == (6 + 4 + 1, 1)
    assert held == pytest.approx(((10 + 4) / 2 + (4 + 0) / 2 + (6 + 5) / 2) / 3)


@pytest.mark.parametrize("engine", ["highs", "cpsat"])
def test_the_choice_of_policies_is_the_best_one_by_brute_force(engine):
    pick = np.random.default_rng(3)
    options = []
    for _ in range(5):
        level = np.sort(pick.integers(10, 90, size=5))
        met = np.sort(pick.uniform(50, 100, size=5)).round(1)
        options.append(model.Choice(item(unit_cost=2.0), np.zeros(13), level - 5, level, met, np.sort(pick.uniform(5, 80, size=5)).round(2), np.zeros((1, 13)), 100.0))
    for budget in (None, 420.0, 380.0):
        every = [c for c in itertools.product(range(5), repeat=5)
                 if sum(o.met[j] for o, j in zip(options, c)) >= 0.85 * 500 and (budget is None or sum(o.level[j] * 2.0 for o, j in zip(options, c)) <= budget)
                 and all(o.met[j] >= min(60, o.met.max()) for o, j in zip(options, c))]
        got = model.optimize(options, 0.85, 0.6, budget, 20, engine)
        price = lambda c: sum(o.cost[j] for o, j in zip(options, c))  # noqa: E731
        assert (got is None) == (not every)
        if got:
            assert price(got.index) <= min(map(price, every)) * 1.0002


def test_a_quarter_it_had_not_seen(solved):
    assert solved.status == "solved", solved.summary
    assert solved.metrics["backtest_service_level"] >= 0.95 and solved.metrics["service_level"] >= 0.95
    # An advisory check that fails is said out loud.
    missed = {c.name for c in solved.verification if c.passed is False}
    assert all(any(f.status == "uncertain" and name in f.text for f in solved.findings) for name in missed)
    assert solved.solution["backtest"]["decided_on"] == "2011-06-10"


def test_the_backtest_does_not_depend_on_the_weeks_it_is_tested_on(solved, tmp_path):
    rows = list(csv.DictReader((FOLDER / "sales.csv").open()))
    for r in rows:
        if "2011-06-10" < r["date"] <= "2011-09-09":
            r["quantity"] = "7"
    with (tmp_path / "sales.csv").open("w", newline="") as f:
        out = csv.DictWriter(f, rows[0].keys())
        out.writeheader()
        out.writerows(rows)
    other = SOLVER.solve(problem(datasets={"sales": str(tmp_path / "sales.csv"), "inventory": str(FOLDER / "inventory.csv")}))
    assert other.solution["backtest"]["policies"] == solved.solution["backtest"]["policies"]
    assert other.solution["policies"] != solved.solution["policies"]


def test_a_missed_target_is_never_signed_off(tmp_path):
    # In the last quarter people suddenly buy four times as much, which nothing before it shows.
    with open(FOLDER / "sales.csv", newline="") as f:
        rows = [{**r, "quantity": float(r["quantity"]) * (4 if r["date"] > "2011-06-10" else 1)} for r in csv.DictReader(f)]
    with open(tmp_path / "sales.csv", "w", newline="") as f:
        out = csv.DictWriter(f, rows[0].keys())
        out.writeheader()
        out.writerows(rows)
    result = SOLVER.solve(problem(datasets={"sales": str(tmp_path / "sales.csv"), "inventory": str(FOLDER / "inventory.csv")}))
    assert result.status == "unverified" and result.metrics["backtest_service_level"] < 0.95
    assert not any(f.status == "verified" for f in result.findings)


def test_a_budget_is_kept_or_the_shortfall_is_named(solved):
    value = solved.metrics["stock_value_max"]
    tight = SOLVER.solve(problem(constraints=["service_level >= 90%", f"inventory_budget <= {value * 0.8:.0f}"]))
    assert tight.metrics["stock_value_max"] <= value * 0.8
    assert next(c for c in tight.verification if c.name == "inventory_budget").passed
    broke = SOLVER.solve(problem(constraints=["service_level >= 95%", "inventory_budget <= 5000"]))
    assert broke.status == "infeasible" and broke.solution["budget_needed"] > 5000 and broke.verification[0].passed


def test_a_monthly_budget_is_kept_or_what_it_takes_is_named(solved, monkeypatch):
    # As in the first example of the SDK: files by name, and both limits.
    monkeypatch.chdir(FOLDER)
    given = {"objective": "Minimize warehouse inventory costs", "datasets": ["inventory.csv", "sales.csv"]}
    ample = SOLVER.solve(Problem(**given, constraints=["service_level >= 0.98", "monthly_budget <= 100000"]), verify=True, max_iterations=20)
    assert next(c for c in ample.verification if c.name == "monthly_budget").passed and ample.metrics["annual_cost"] <= 1_200_000
    month = solved.metrics["annual_cost"] / 12
    short = SOLVER.solve(problem(constraints=["service_level >= 95%", f"monthly_budget <= {month / 3:.0f}"]))
    assert short.status == "infeasible" and short.solution["monthly_budget_needed"] > month / 3 and short.verification[0].passed


def test_wrong_answers_are_caught(solved):
    params = SOLVER.params(problem())
    for change, noticed in (
        (lambda s: s["policies"].pop(), "products"),
        (lambda s: s["policies"][0].update(order_now=10**6), "orders_now"),
        (lambda s: s["backtest"].update(service_level=0.999), "backtest_totals"),
        (lambda s: [p.update(reorder_point=0, order_up_to=1) for p in s["backtest"]["policies"]], "service_level"),
    ):
        solution = {**solved.solution, "policies": [dict(p) for p in solved.solution["policies"]], "backtest": {**solved.solution["backtest"], "policies": [dict(p) for p in solved.solution["backtest"]["policies"]]}}
        change(solution)
        assert noticed in {c.name for c in SOLVER.check(problem(), params, solution) if c.passed is False}


def test_too_little_history_is_a_question(tmp_path):
    (tmp_path / "sales.csv").write_text("date,sku,quantity\n2025-01-01,a,5\n2025-03-01,a,5\n")
    (tmp_path / "inventory.csv").write_text("sku,on_hand,unit_cost,lead_time_days\na,1,2,7\n")
    result = SOLVER.solve(Problem(datasets={r: str(tmp_path / f"{r}.csv") for r in ("sales", "inventory")}))
    assert result.status == "needs_input" and "39 are needed" in result.questions[0]
