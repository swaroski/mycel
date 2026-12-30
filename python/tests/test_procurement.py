import copy
import itertools
import random

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("procurement-optimizer")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, needs, offers, suppliers=(), constraints=()):
    files = {"needs": ("item,quantity,within_days", needs), "offers": ("supplier,item,price,from_quantity,min_order,capacity,lead_days", offers), "suppliers": ("supplier,reliability,order_cost,min_value", suppliers)}
    for name, (head, rows) in files.items():
        (folder / f"{name}.csv").write_text("\n".join([head, *(",".join(map(str, r)) for r in rows)]) + "\n")
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in files if n != "suppliers" or suppliers}, constraints=list(constraints)))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["cost"] < r.baseline["cost"]
    assert r.metrics["largest_share"] <= 0.4 and r.metrics["reliability"] >= 0.9
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "orders" in failed(lambda s: s["orders"][0].update(quantity=1))
    assert "orders" in failed(lambda s: s["orders"][0].update(price=0.01))
    assert "orders" in failed(lambda s: s["orders"].pop())
    assert "figures" in failed(lambda s: s["totals"].update(cost=1.0))
    assert "figures" in failed(lambda s: s["suppliers"][0].update(share=0.1))


def test_it_finds_the_best_of_every_choice(tmp_path):
    luck = random.Random(2)
    for round_ in range(5):
        need = {f"i{k}": luck.randint(4, 9) for k in range(3)}
        cost = {s: luck.randint(0, 25) for s in "abc"}
        price = {(s, i): luck.randint(5, 12) for s in "abc" for i in need}
        # From 6 units on, every unit is 2 cheaper.
        each = lambda s, i, n: (price[s, i] - 2 * (n >= 6)) * n  # noqa: B023, E731
        splits = {i: [q for q in itertools.product(range(max(n, 6) + 1), repeat=3) if n <= sum(q) <= n + 6] for i, n in need.items()}
        cheap = {}
        for used in itertools.chain.from_iterable(itertools.combinations(range(3), k) for k in (1, 2, 3)):
            cheap[used] = sum(cost["abc"[k]] for k in used) + sum(min(sum(each("abc"[k], i, q[k]) for k in used) for q in splits[i] if all(k in used or not q[k] for k in range(3))) for i in need)
        r = ask(tmp_path, [(i, n, "") for i, n in need.items()], [(s, i, p - 2 * (f > 0), f, "", "", "") for (s, i), p in price.items() for f in (0, 6)], [(s, "", c, "") for s, c in cost.items()])
        assert r.status == "solved" and r.metrics["cost"] == pytest.approx(min(cheap.values())), round_


def test_limits_that_cannot_hold_are_explained(tmp_path):
    needs, offers = [("x", 100, 10)], [("a", "x", 2, "", "", "", 5), ("b", "x", 3, "", "", 30, 5), ("c", "x", 1, "", "", "", 20)]
    r = ask(tmp_path, needs, offers)
    # c is the cheapest and comes too late.
    assert r.status == "solved" and [(o["supplier"], o["quantity"]) for o in r.solution["orders"]] == [("a", 100)]
    split = ask(tmp_path, needs, offers, constraints=["item_share <= 60%"])
    assert split.status == "infeasible" and "70%" in split.summary
    assert ask(tmp_path, needs, offers, constraints=["item_share <= 70%"]).status == "solved"
    poor = ask(tmp_path, needs, offers, constraints=["budget <= 150"])
    assert poor.status == "infeasible" and "at least 200" in poor.summary
    assert "suppliers together offer 30" in ask(tmp_path, needs, offers[1:]).summary


def test_it_asks_about_bad_files(tmp_path):
    offers = [("a", "x", 2, "", "", "", "")]
    assert "reliability of every supplier" in ask(tmp_path, [("x", 5, "")], offers, constraints=["reliability >= 90%"]).questions[0]
    assert "only once" in ask(tmp_path, [("x", 5, ""), ("x", 6, "")], offers).questions[0]
    assert "two prices" in ask(tmp_path, [("x", 5, "")], offers * 2).questions[0]
    assert "whole number" in ask(tmp_path, [("x", 5.5, "")], offers).questions[0]
