import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
EXAMPLE = BUILTIN / "gpu" / "example" / "problem.yaml"
solver = Solver.load("gpu-planner")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, jobs, servers, *constraints, **parameters):
    (folder / "jobs.csv").write_text("job,gpus,memory,hours,deadline,earliest\n" + "".join(",".join(map(str, j)) + "\n" for j in jobs))
    (folder / "servers.csv").write_text("server,gpus,memory,price,count,speed\n" + "".join(",".join(map(str, s)) + "\n" for s in servers))
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in ("jobs", "servers")}, constraints=list(constraints), parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["cost"] < r.baseline["cost"]
    assert solver.solve(problem).metrics["cost"] == r.metrics["cost"]


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    big = next(i for i, j in enumerate(r.solution["jobs"]) if j["job"] == "large model run")
    assert failed(lambda s: None) == set()
    assert "jobs" in failed(lambda s: s["jobs"].pop())
    assert "deadlines" in failed(lambda s: s["jobs"][big].update(start=60.0))
    assert "room" in failed(lambda s: s["jobs"][big].update(server="rented 4x48"))
    assert "bill" in failed(lambda s: s["totals"].update(cost=1.0))
    assert "budget" in {c.name for c in solver.check(problem.model_copy(update={"constraints": ["budget <= 5"]}), solver.params(problem), r.solution) if c.passed is False}


def test_a_plan_with_a_cheaper_move_does_not_pass(tmp_path):
    # Two jobs that fit side by side, put one after the other.
    r = ask(tmp_path, [("a", 1, 8, 2, 6, 0), ("b", 1, 8, 2, 6, 0)], [("s", 2, 16, 3, "", "")])
    assert r.metrics["cost"] == 6 and r.metrics["proven_optimal"]
    s = copy.deepcopy(r.solution)
    s["jobs"][1].update(start=2.0, end=4.0)
    s["servers"][0].update(hours=4.0, cost=12.0, used=0.5)
    s["totals"].update(cost=12.0, server_hours=4.0)
    problem = Problem(datasets={n: str(tmp_path / f"{n}.csv") for n in ("jobs", "servers")})
    assert [c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed] == ["no cheaper move"]


def test_it_finds_the_best_of_every_plan(tmp_path):
    rng = random.Random(3)
    servers = [("small", 2, 16, 2, 1, ""), ("large", 4, 32, 3, 1, 2)]
    for round_ in range(6):
        jobs = [(f"j{i}", rng.randint(1, 3), rng.choice([8, 8, 24]), rng.randint(1, 4), rng.randint(5, 7), rng.randint(0, 1)) for i in range(4)]
        places = []
        for _, gpus, memory, hours, deadline, earliest in jobs:
            fit = [(k, t, -(-hours // s[5]) if s[5] else hours) for k, s in enumerate(servers) for t in range(earliest, deadline) if s[1] >= gpus and s[2] >= memory]
            places.append([p for p in fit if p[1] + p[2] <= deadline])
        best = None
        for pick in itertools.product(*places):
            use = {}
            for (k, t, d), j in zip(pick, jobs):
                for u in range(t, t + d):
                    use[k, u] = use.get((k, u), 0) + j[1]
            if all(n <= servers[k][1] for (k, _), n in use.items()):
                cost = sum(servers[k][3] for k, _ in use)
                best = cost if best is None else min(best, cost)
        r = ask(tmp_path, jobs, servers)
        assert (r.metrics.get("cost"), r.status) == ((best, "solved") if best is not None else (None, "infeasible")), round_


def test_limits_that_cannot_hold_are_explained(tmp_path):
    one = [("s", 2, 16, 3, 1, "")]
    assert "no server has that" in ask(tmp_path, [("a", 4, 8, 2, 6, 0)], one).summary
    assert "before hour 5" in ask(tmp_path, [("a", 1, 8, 4, 4, 1)], one).summary
    full = ask(tmp_path, [(f"j{i}", 2, 8, 2, 4, 0) for i in range(3)], one)
    assert full.status == "infeasible" and "2 hours later" in full.summary
    money = ask(tmp_path, [("a", 1, 8, 2, 6, 0)], one, "budget <= 5")
    assert money.status == "infeasible" and "6.00" in money.summary
    assert "whole" in ask(tmp_path, [("a", 1.5, 8, 2, 6, 0)], one).questions[0]
    assert "second time" in ask(tmp_path, [("a", 1, 8, 2, 6, 0)] * 2, one).questions[0]
