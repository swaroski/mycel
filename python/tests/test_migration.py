import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
EXAMPLE = BUILTIN / "migration" / "example" / "problem.yaml"
solver = Solver.load("migration-planner")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem, time_limit=120)


def ask(folder, systems, links, constraints, days=5, freezes="", **parameters):
    texts = {
        "systems": "system,team,days,risk,back_hours\n" + "".join(",".join(map(str, s)) + "\n" for s in systems),
        "links": "system,needs,rule,cost\n" + "".join(",".join(map(str, x)) + "\n" for x in links), "teams": f"team,days_per_week\nt,{days}\n",
    } | ({"freezes": "from,to\n" + freezes} if freezes else {})
    for name, text in texts.items():
        (folder / f"{name}.csv").write_text(text)
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in texts}, constraints=constraints, parameters={"start": "2027-01-04", "settle": 1, **parameters}))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["bridge_cost"] == 56 < r.baseline["bridge_cost"]
    assert solver.solve(problem, time_limit=120).metrics["bridge_cost"] == 56


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "systems" in failed(lambda s: s["systems"].pop())
    assert "rules" in failed(lambda s: s["systems"][0].update(week=12))
    assert "waves" in failed(lambda s: s["waves"][0].update(no_way_back="nothing"))
    assert "waves" in failed(lambda s: s["waves"][1].update(back="nothing"))
    assert "bridges" in failed(lambda s: s["bridges"].pop())
    assert "bridges" in failed(lambda s: s["totals"].update(bridge_cost=1.0))


def test_it_finds_the_best_of_every_plan(tmp_path):
    rng = random.Random(8)
    for round_ in range(5):
        systems = [(n, "t", rng.randint(1, 5), rng.randint(1, 3), 1) for n in "abcde"]
        links = [(x, y, rng.choice(["", "", "first"]), rng.randint(1, 4)) for y, x in itertools.combinations("abcde", 2) if rng.random() < 0.6]
        best = None
        for weeks in itertools.product([1, 2, 4, 5, 6], repeat=5):  # week 3 is in a freeze
            at = dict(zip("abcde", weeks))
            if any(rule and at[y] > at[x] for x, y, rule, _ in links):
                continue
            if any(sum(s[3] for s in systems if at[s[0]] == w) > 5 or sum(s[2] for s in systems if at[s[0]] <= w) > 4 * w for w in weeks):
                continue
            cost = sum(c * abs(at[x] - at[y]) for x, y, _, c in links)
            best = min((cost, max(weeks)), best or (999, 99))
        r = ask(tmp_path, systems, links, ["risk <= 5", "weeks <= 6"], days=4, freezes="2027-01-20,2027-01-21\n")
        assert r.status == "solved" and (r.metrics["bridge_cost"], r.metrics["weeks"]) == best, round_


def test_limits_that_cannot_hold_are_explained(tmp_path):
    two = [("a", "t", 5, 3, 1), ("b", "t", 10, 3, 1)]
    r = ask(tmp_path, two, [("b", "a", "", 1)], ["risk <= 9", "weeks <= 2"])
    assert r.status == "infeasible" and "15 days of work" in r.summary and "3 weeks would do" in r.summary
    r = ask(tmp_path, two, [("b", "a", "together", 1)], ["risk <= 5"])
    assert r.status == "infeasible" and "bring 6 of risk" in r.summary
    # Each needs the other first, so they move together.
    r = ask(tmp_path, two, [("b", "a", "first", 1), ("a", "b", "first", 1)], ["risk <= 9"])
    assert r.status == "solved" and r.metrics["waves"] == 1


def test_it_asks_when_something_is_missing(tmp_path):
    one = [("a", "t", 5, 3, 1)]
    assert "how much may move" in ask(tmp_path, one, [("a", "a", "", 1)], []).questions[0]
    assert "start" in ask(tmp_path, one, [("a", "a", "", 1)], ["risk <= 9"], start="").questions[0]
    assert "not in systems" in ask(tmp_path, one, [("a", "z", "", 1)], ["risk <= 9"]).questions[0]
    assert "no days in teams" in ask(tmp_path, [("a", "x", 5, 3, 1)], [("a", "a", "", 1)], ["risk <= 9"]).questions[0]
