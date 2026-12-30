import copy
import datetime as dt
import itertools

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("pricing-optimizer")
MOVES = [5, 6, 8, 7, 4, 5, 9, 6]


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, sales, items, constraints=(), **parameters):
    """`sales` gives each item's prices and a function from price to units."""
    rows = [f"{dt.date(2025, 1, 6) + dt.timedelta(7 * t)},{name},{p},{units(p)}" for name, (prices, units) in sales.items() for t, p in enumerate(prices)]
    (folder / "h.csv").write_text("date,item,price,units\n" + "\n".join(rows) + "\n")
    (folder / "i.csv").write_text("item,cost,stock\n" + "".join(f"{n},{c},{s}\n" for n, c, s in items))
    return solver.solve(Problem(datasets={"history": str(folder / "h.csv"), "items": str(folder / "i.csv")}, constraints=list(constraints), parameters=parameters))


def prices(r):
    return {p["item"]: p["price"] for p in r.solution["prices"]}


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["profit"] > r.baseline["profit"]
    effects = {e["item"]: e["effect"] for e in r.solution["effects"]}
    # Neither ever had more than one new price.
    assert effects["Sea salt"] == effects["Pasta sauce"] == "hardly varied"
    assert all(p["price"] == p["price_now"] for p in r.solution["prices"] if effects[p["item"]] != "known")
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "limits" in failed(lambda s: s["prices"][0].update(price=9.0))
    assert "profit" in failed(lambda s: s["prices"][0].update(units=1.0))
    assert "effects" in failed(lambda s: s["effects"][6].update(effect="known"))
    assert "most profit" in failed(lambda s: s["prices"][0].update(price=s["prices"][0]["price"] + 0.05))
    assert "test" in failed(lambda s: s["test"].update(with_price=1.0))
    assert "complete" in failed(lambda s: s["prices"].pop())


def test_the_textbook_price_is_found(tmp_path):
    # With units = 3600 / price squared, the best price is twice the cost.
    r = ask(tmp_path, {"a": (MOVES * 4, lambda p: 3600 / p**2)}, [("a", 3.5, "")], price_step=0.25, periods=2)
    assert r.status == "solved" and prices(r) == {"a": 7.0}
    assert r.solution["effects"][0]["elasticity"] == pytest.approx(-2, abs=1e-3)
    assert r.metrics["profit"] == pytest.approx(2 * 3.5 * 3600 / 49, abs=0.01)
    # 40 left to sell go best at the price at which exactly 40 are asked for, 13.4, or the highest one ever tried.
    assert prices(ask(tmp_path, {"a": (MOVES * 4, lambda p: 3600 / p**2)}, [("a", 3.5, 40)], price_step=0.25, periods=2)) == {"a": 9.0}


def test_few_changes_go_where_they_earn_most(tmp_path):
    size = {"a": 900, "b": 2500, "c": 1600}
    cost = {"a": 2.2, "b": 2.9, "c": 4.1}
    sales = {n: (MOVES * 4, lambda p, k=k: k / p**2) for n, k in size.items()}
    grid = [k / 2 for k in range(8, 19)]
    earns = lambda n, p: (p - cost[n]) * size[n] / p**2  # noqa: E731
    best = max(sum(earns(n, p) for n, p in zip(size, pick)) for pick in itertools.product(grid, repeat=3) if sum(p != 6 for p in pick) <= 2)
    r = ask(tmp_path, sales, [(n, c, "") for n, c in cost.items()], ["changes <= 2"], price_step=0.5, periods=1)
    assert r.status == "solved" and r.metrics["prices_changed"] == 2
    assert r.metrics["profit"] == pytest.approx(best, abs=0.01)


def test_nothing_is_claimed_where_nothing_varied(tmp_path):
    r = ask(tmp_path, {"a": ([5] * 20 + [6] * 20, lambda p: 100 / p)}, [("a", 2, "")])
    assert r.status == "solved" and prices(r) == {"a": 6} and "no price is recommended" in r.summary
    assert r.solution["effects"][0]["elasticity"] is None


def test_limits_that_cannot_hold_and_bad_files(tmp_path):
    sales = {"a": (MOVES * 4, lambda p: 3600 / p**2)}
    far = ask(tmp_path, sales, [("a", 5, "")], ["margin >= 50%", "change <= 20%"])
    assert far.status == "infeasible" and "at least 66.7%" in far.summary
    assert ask(tmp_path, sales, [("a", 5, "")], ["margin >= 50%", "change <= 66.7%"]).status == "solved"
    assert "no history" in ask(tmp_path, sales, [("a", 5, ""), ("b", 1, "")]).questions[0]
    (tmp_path / "h.csv").write_text("date,item,price,units\n2025-01-01,a,2,3\n2025-01-01,a,3,3\n")
    twice = solver.solve(Problem(datasets={"history": str(tmp_path / "h.csv"), "items": str(tmp_path / "i.csv")}))
    assert "Lines 2 and 3" in twice.questions[0]
