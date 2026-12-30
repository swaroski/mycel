import copy
import math

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("failure-predictor")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, history, machines, **parameters):
    (folder / "h.csv").write_text("machine,date,event\n" + "".join(f"{m},{d},{e}\n" for m, d, e in history))
    (folder / "m.csv").write_text("machine,type,planned_cost,failure_cost\n" + "".join(f"{m},{t},{p},{f}\n" for m, t, p, f in machines))
    return solver.solve(Problem(datasets={"history": str(folder / "h.csv"), "machines": str(folder / "m.csv")}, parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["yearly_cost"] < r.baseline["yearly_cost"]
    wear = {t["type"]: t["wear"] for t in r.solution["types"]}
    # Boards were drawn without wear, and no valve ever failed.
    assert wear["control board"] == "no wear shown" and wear["vacuum valve"] == "too few failures" and wear["conveyor bearing"] == "wears out"
    assert all(m["replace_on"] is None for m in r.solution["machines"] if wear[m["type"]] != "wears out")
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    first = next(i for i, m in enumerate(r.solution["machines"]) if m["replace_at_days"])
    assert failed(lambda s: None) == set()
    assert "no better age" in failed(lambda s: s["machines"][first].update(replace_at_days=30))
    assert "machines" in failed(lambda s: s["machines"][0].update(risk=0.99))
    assert "machines" in failed(lambda s: s["machines"].pop())
    assert "lifetimes" in failed(lambda s: s["types"][1].update(shape=2.0))
    assert "earlier dates" in failed(lambda s: s["tests"][0].update(failed=0))


def test_lives_that_have_not_ended_count(tmp_path):
    # Three fail after 100, 200 and 300 days, and seven still run after 300.
    history = [(f"m{i}", "2024-01-01", "installed") for i in range(10)] + [("m0", "2024-04-10", "failed"), ("m1", "2024-07-19", "failed"), ("m2", "2024-10-27", "failed")]
    r = ask(tmp_path, history, [(f"m{i}", "a", 1, 5) for i in range(10)], today="2024-10-27")
    t, ages = r.solution["types"][0], [100, 200, 300] + [300] * 7 + [200, 100]
    assert r.status == "solved" and (t["lives"], t["failures"]) == (12, 3)

    def likely(k, scale):
        return sum(math.log(k / scale * (a / scale) ** (k - 1)) for a in ages[:3]) - sum((a / scale) ** k for a in ages)

    best = max(((k / 200, s) for k in range(100, 600) for s in range(300, 1500, 5)), key=lambda p: likely(*p))
    assert (t["shape"], t["scale_days"]) == pytest.approx(best, rel=0.02)
    # Three failures cannot show wear.
    assert t["wear"] == "no wear shown" and "No planned replacement" in r.summary


def test_a_plan_only_where_a_failure_costs_more(tmp_path):
    history = [(f"m{i}", "2024-01-01", "installed") for i in range(8)] + [(f"m{i}", f"2024-0{4 + i % 3}-{10 + i}", "failed") for i in range(8)]
    dear, cheap = (ask(tmp_path, history, [(f"m{i}", "a", 100, f) for i in range(8)], today="2024-07-01") for f in (2000, 100))
    assert dear.status == cheap.status == "solved"
    assert all(m["replace_at_days"] and m["saving_low"] > 0 for m in dear.solution["machines"])
    assert not any(m["replace_at_days"] for m in cheap.solution["machines"])


def test_it_asks_about_bad_files(tmp_path):
    machine = [("a", "x", 1, 5)]
    assert "not one of installed" in ask(tmp_path, [("a", "2024-01-01", "oiled")], machine).questions[0]
    assert "not in machines" in ask(tmp_path, [("b", "2024-01-01", "installed")], machine).questions[0]
    assert "installed again" in ask(tmp_path, [("a", "2024-01-01", "installed"), ("a", "2024-02-01", "installed")], machine).questions[0]
    assert "dated after" in ask(tmp_path, [("a", "2024-01-01", "installed")], machine, today="2023-01-01").questions[0]
