import copy
from itertools import combinations

import pytest

from mycel import Problem, Solver

solver = Solver.load("waste-reduction")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, uses, items="item,cost\nsoup,2\n", constraints=(), measures=None, thrown=0, name="soup"):
    (folder / "weeks.csv").write_text("item,week,bought,used,thrown\n" + "".join(f"{name},{i},{u + thrown},{u},{thrown}\n" for i, u in enumerate(uses)))
    (folder / "items.csv").write_text(items)
    files = {"weeks": str(folder / "weeks.csv"), "items": str(folder / "items.csv")}
    if measures:
        (folder / "measures.csv").write_text(measures)
        files["measures"] = str(folder / "measures.csv")
    return solver.solve(Problem(datasets=files, constraints=list(constraints)))


def test_the_example_wastes_less_than_ordering_for_the_busiest_week(example):
    _, r = example
    assert r.status == "solved" and r.metrics["waste_then"] < 0.85 * r.baseline["waste_then"] < r.metrics["waste_now"]
    assert all(o["short_weeks"] <= 0.1 * o["weeks"] for o in r.solution["orders"]) and r.metrics["measures_cost"] <= 60


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "promise" in failed(lambda s: s["orders"][0].update(order_up_to=1.0))
    assert "no lower level" in failed(lambda s: s["orders"][0].update(order_up_to=900.0))
    assert "figures" in failed(lambda s: s["orders"][3].update(thrown_then=0.0))
    assert "test" in failed(lambda s: s["tests"][2].update(short_weeks=9))
    assert "money" in failed(lambda s: s["totals"].update(saved_per_week=9999.0))
    assert failed(lambda s: s["measures"][0].update(chosen=not s["measures"][0]["chosen"]))


def test_the_level_counted_by_hand(tmp_path):
    # Of 19 weeks one may need more when 10% may fall short: (1 + 1) / 20. So the second highest counts.
    r = ask(tmp_path, range(1, 20))
    o = r.solution["orders"][0]
    # Below 18 the rest is thrown: 17 + 16 + ... + 1 = 153 in 19 weeks.
    assert r.status == "solved" and o["order_up_to"] == 18 and o["short_weeks"] == 1 and o["thrown_then"] == pytest.approx(153 / 19, abs=1e-3)


def test_what_keeps_is_used_later(tmp_path):
    uses = [10, 4] * 10
    fresh = ask(tmp_path, uses).solution["orders"][0]
    kept = ask(tmp_path, uses, "item,cost,keeps_weeks\nsoup,2,3\n").solution["orders"][0]
    assert fresh["thrown_then"] == pytest.approx(3) and kept["thrown_then"] == 0


def test_the_best_measures_by_brute_force(tmp_path):
    cuts = {"a": (50, 3.0), "b": (40, 2.5), "c": (30, 1.0), "d": (10, 4.0)}
    table = "measure,cuts_percent,cost_per_week\n" + "".join(f"{m},{c},{p}\n" for m, (c, p) in cuts.items())
    r = ask(tmp_path, range(1, 20), measures=table, constraints=["budget <= 4"])
    waste = 2 * 153 / 19

    def cost(pick):
        left = waste
        for m in pick:
            left *= 1 - cuts[m][0] / 100
        return left + sum(cuts[m][1] for m in pick)

    best = min((p for k in range(5) for p in combinations(cuts, k) if sum(cuts[m][1] for m in p) <= 4), key=cost)
    assert {m["measure"] for m in r.solution["measures"] if m["chosen"]} == set(best)
    assert r.metrics["waste_then"] + r.metrics["measures_cost"] == pytest.approx(cost(best), abs=0.02)


def test_too_few_weeks_and_mistakes(tmp_path):
    r = ask(tmp_path, range(1, 13), constraints=["short_weeks <= 5%"])
    assert r.status == "infeasible" and "7.7%" in r.summary and "19 weeks" in r.summary
    assert ask(tmp_path, range(1, 13), constraints=["short_weeks <= 7.7%"]).status == "solved"
    assert "8 are the least" in ask(tmp_path, [1, 2]).questions[0]
    assert "not in items" in ask(tmp_path, range(1, 20), name="tea").questions[0]
    assert "not a percentage" in ask(tmp_path, range(1, 20), measures="measure,cuts_percent\na,140\n").questions[0]
