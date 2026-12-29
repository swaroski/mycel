import copy

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "incident" / "example" / "problem.yaml"
solver = Solver.load("incident-finder")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def test_example_names_the_service_at_fault_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.solution["suspects"][0]["service"] == "stock"
    # The front of the shop is where the incident shows, so the highest peak alone points there or elsewhere.
    assert abs(r.solution["started"] - 1773324360) <= 120 and "PoolExhausted" in r.solution["suspects"][0]["crash"]["text"]
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "ranking" in failed(lambda s: s["suspects"].reverse())
    assert "ranking" in failed(lambda s: s["suspects"][1].update(score=99.0))
    assert "signals" in failed(lambda s: s["suspects"][0]["signals"][0].update(after=0.0))
    assert "log lines" in failed(lambda s: s["suspects"][0]["crash"].update(before=40))
    assert "ranking" in failed(lambda s: s["suspects"].pop())


def table(rows):
    return "time,service,metric,value\n" + "".join(f"{t},{s},{m},{v}\n" for t, s, m, v in rows)


def ask(folder, rows, **parameters):
    (folder / "m.csv").write_text(table(rows))
    return solver.solve(Problem(datasets={"metrics": str(folder / "m.csv")}, parameters=parameters))


def wave(service, metric, level, jump, begins=60, until=120):
    return [(60 * i, service, metric, level + i % 3 + (jump if i >= begins else 0)) for i in range(until)]


def test_a_rise_in_demand_is_not_a_fault_and_quiet_data_asks(tmp_path):
    rows = wave("web", "requests_per_second", 100, 400) + wave("db", "latency_ms", 20, 60) + wave("mail", "latency_ms", 20, 0)
    r = ask(tmp_path, rows, started="3600")
    assert r.status == "solved" and r.solution["suspects"][0]["service"] == "db"
    quiet = ask(tmp_path, wave("web", "latency_ms", 20, 0) + wave("db", "latency_ms", 30, 0))
    assert quiet.status == "needs_input" and "started" in quiet.questions[0]
    late = ask(tmp_path, rows, started="1970-01-01 09:00")
    assert late.status == "needs_input" and "before" in late.questions[0]
    assert ask(tmp_path, rows, started="noon").status == "needs_input"


def test_calls_with_other_names_are_an_error(tmp_path):
    (tmp_path / "m.csv").write_text(table(wave("web", "latency_ms", 20, 90)))
    (tmp_path / "c.csv").write_text("caller,callee\nWeb-1,Db-1\n")
    r = solver.solve(Problem(datasets={"metrics": str(tmp_path / "m.csv"), "calls": str(tmp_path / "c.csv")}))
    assert r.status == "needs_input" and "same names" in r.questions[0]
