import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
EXAMPLE = BUILTIN / "distribution" / "example" / "problem.yaml"
solver = Solver.load("distribution-planner")


def ask(folder, houses, customers, lanes, constraints=()):
    (folder / "w.csv").write_text("warehouse,capacity,running_cost,keep\n" + "".join(f"{n},{c},{f},{k}\n" for n, c, f, k in houses))
    (folder / "c.csv").write_text("customer,demand\n" + "".join(f"{n},{d}\n" for n, d in customers))
    (folder / "l.csv").write_text("warehouse,customer,cost_per_unit,days\n" + "".join(f"{a},{b},{c},{d}\n" for a, b, c, d in lanes))
    return solver.solve(Problem(datasets={"warehouses": str(folder / "w.csv"), "customers": str(folder / "c.csv"), "lanes": str(folder / "l.csv")}, constraints=list(constraints)), time_limit=10)


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["cost"] < r.baseline["cost"]
    assert "Hamburg" in [o["warehouse"] for o in r.solution["open"]]
    assert solver.solve(problem).solution == r.solution


def test_no_other_choice_of_warehouses_is_cheaper(tmp_path):
    """Against every set of warehouses, each shipped by handing out single units in all orders of two customers."""
    rng = random.Random(3)
    for _ in range(6):
        houses = [(f"w{i}", rng.randint(4, 9), rng.randint(0, 15), "") for i in range(4)]
        customers = [("a", rng.randint(2, 6)), ("b", rng.randint(2, 6))]
        price = {(w[0], c[0]): rng.randint(1, 9) for w in houses for c in customers}
        r = ask(tmp_path, houses, customers, [(w, c, p, 1) for (w, c), p in price.items()])
        best = None
        for split in itertools.product(*(range(h[1] + 1) for h in houses)):
            if sum(split) != customers[0][1]:
                continue
            # Fill b with the cheapest use of what is left; opening costs make the order matter, so try every set.
            for on in itertools.product((0, 1), repeat=4):
                if any(s and not o for s, o in zip(split, on)):
                    continue
                need, cost = customers[1][1], sum(h[2] for h, o in zip(houses, on) if o) + sum(s * price[h[0], "a"] for h, s in zip(houses, split))
                for h, s, o in sorted(zip(houses, split, on), key=lambda t: price[t[0][0], "b"]):
                    take = min(need, h[1] - s) if o else 0
                    need, cost = need - take, cost + take * price[h[0], "b"]
                if not need and (best is None or cost < best):
                    best = cost
        assert r.status == "solved" and r.metrics["cost"] == pytest.approx(best)


@pytest.mark.parametrize("change, noticed", [
    (lambda s: s["shipments"].pop(), "supply"),
    (lambda s: s["shipments"][0].update(warehouse="Atlantis"), "lanes"),
    (lambda s: s["totals"].update(shipping=1.0), "costs"),
    (lambda s: s["failures"].pop(), "failures"),
    (lambda s: s["prices"]["customers"].update(Berlin=0.0), "cheapest_shipping"),
    (lambda s: s["open"].pop(0), "open"),
])
def test_the_checker_catches_a_changed_plan(example, change, noticed):
    problem, r = example
    s = copy.deepcopy(r.solution)
    change(s)
    assert noticed in {c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed}


def test_what_cannot_be_supplied_is_said(tmp_path):
    houses, customers = [("w", 5, 1, ""), ("v", 5, 1, "")], [("a", 4), ("b", 4)]
    r = ask(tmp_path, houses, customers, [("w", "a", 1, 1), ("v", "b", 1, 5)], ["days <= 2"])
    assert r.status == "infeasible" and "b within 2 days" in r.summary
    r = ask(tmp_path, houses, customers, [("w", "a", 1, 1), ("v", "b", 1, 1)], ["warehouses <= 1"])
    assert r.status == "infeasible" and "8 units are needed" in r.summary
    r = ask(tmp_path, houses, [("a", 4), ("b", 4)], [("w", "a", 1, 1), ("w", "b", 1, 1)])
    assert r.status == "infeasible" and "3 units are missing" in r.summary
    assert ask(tmp_path, houses, customers, [("w", "nobody", 1, 1)]).status == "needs_input"
