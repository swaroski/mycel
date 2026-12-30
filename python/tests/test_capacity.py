import copy
import itertools

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
EXAMPLE = BUILTIN / "capacity" / "example" / "problem.yaml"
solver = Solver.load("architecture-simulator")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, services, calls, traffic, *constraints, **parameters):
    texts = {"services": ("service,ms,replicas,workers,spread,cost", services), "calls": ("from,to,per_call", calls), "traffic": ("service,per_second", traffic)}
    for name, (head, rows) in texts.items():
        (folder / f"{name}.csv").write_text(head + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows))
    problem = Problem(datasets={n: str(folder / f"{n}.csv") for n in texts}, constraints=list(constraints), parameters=parameters)
    return problem, solver.solve(problem)


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["cost"] < r.baseline["cost"] and r.metrics["p95"] <= 400
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_changed_numbers(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "services" in failed(lambda s: s["services"].pop())
    assert "queues" in failed(lambda s: s["services"][1].update(wait_ms=0.1))
    assert "queues" in failed(lambda s: s["services"][1].update(replicas=7))
    assert "latency" in failed(lambda s: s["entries"][0].update(p95=100.0))
    assert "latency" in failed(lambda s: s.update(gives_out_first="mail"))
    assert "latency" in failed(lambda s: s["totals"].update(grows_until=2.0))


def test_one_queue_is_as_in_the_textbook(tmp_path):
    # One worker at 80%: 50 ms in all, of which 40 waiting. The time is exponential, so 95 of 100 take under 149.8 ms.
    _, r = ask(tmp_path, [("a", 10, 1, 1, 1, 1), ("b", 1, 1, 1, 1, 1)], [("a", "b", 0)], [("a", 80)])
    e = r.solution["entries"][0]
    assert (e["average"], e["p95"]) == (pytest.approx(50), pytest.approx(149.787, abs=0.01)) and r.metrics["can_grow"] == 1.25
    # Two workers with a load of 1: Erlang's formula gives one third, and 10 / 3 ms of waiting.
    _, r = ask(tmp_path, [("a", 10, 2, 1, 1, 1), ("b", 1, 1, 1, 1, 1)], [("a", "b", 0)], [("a", 100)])
    assert r.solution["services"][0]["wait_ms"] == pytest.approx(10 / 3)
    # Without any spread one worker makes calls wait half as long.
    _, r = ask(tmp_path, [("a", 10, 1, 1, 0, 1), ("b", 1, 1, 1, 1, 1)], [("a", "b", 0)], [("a", 80)])
    assert r.solution["services"][0]["wait_ms"] == pytest.approx(20)


def test_it_finds_the_cheapest_of_every_mix(tmp_path):
    services = [("a", 10, 1, 1, 1, 3), ("b", 25, 1, 2, 1, 1), ("c", 40, 1, 1, 0.5, 2)]
    for limit in ("latency <= 70", "latency <= 95", "p95 <= 190", "p95 <= 260"):
        problem, r = ask(tmp_path, services, [("a", "b", 1), ("b", "c", 0.5)], [("a", 150)], limit)
        net, best = solver.prepare(problem, solver.params(problem)).net, None
        for mix in itertools.product(range(1, 12), repeat=3):
            average, p95 = net.latency(list(mix))[0]
            if (average if "latency" in limit else p95) <= float(limit.split()[-1]):
                cost = 3 * mix[0] + mix[1] + 2 * mix[2]
                best = cost if best is None else min(best, cost)
        assert r.status == "solved" and r.metrics["cost"] == best, limit


def test_limits_that_cannot_hold_are_explained(tmp_path):
    net = [("a", 10, 1, 1, 1, 1), ("b", 30, 1, 1, 1, 1)], [("a", "b", 2)], [("a", 5)]
    _, r = ask(tmp_path, *net, "latency <= 60")
    assert r.status == "infeasible" and "takes 70 ms" in r.summary and "largest part is b" in r.summary
    # One service by itself: 95 of 100 exponential times of 10 ms are under 29.96 ms.
    alone = [("a", 10, 1, 1, 1, 1), ("b", 1, 1, 1, 1, 1)], [("a", "b", 0)], [("a", 5)]
    _, r = ask(tmp_path, *alone, "p95 <= 28")
    assert r.status == "infeasible" and "with no waiting" in r.summary
    assert "too close" in ask(tmp_path, *alone, "p95 <= 29.9")[1].questions[0]
    _, r = ask(tmp_path, net[0], net[1], [("a", 50)])
    assert r.status == "solved" and "cannot keep up" in r.summary and r.metrics["average"] is None


def test_it_asks_when_something_does_not_fit(tmp_path):
    two = [("a", 10, 1, 1, 1, 1), ("b", 30, 1, 1, 1, 1)]
    assert "circle" in ask(tmp_path, two, [("a", "b", 1), ("b", "a", 1)], [("a", 5)])[1].questions[0]
    assert "not in services" in ask(tmp_path, two, [("a", "z", 1)], [("a", 5)])[1].questions[0]
    assert "busy" in ask(tmp_path, two, [("a", "b", 1)], [("a", 5)], "busy <= 1")[1].questions[0]
