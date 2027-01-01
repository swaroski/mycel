import copy
import datetime as dt

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "metrics" / "example" / "problem.yaml"
START = dt.date(2026, 3, 2)  # a Monday
WEEK = [100, 102, 98, 101, 99, 60, 58]
solver = Solver.load("metric-watch")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, values, goals=None, skip=(), **parameters):
    (folder / "r.csv").write_text("date,metric,value\n" + "".join(f"{START + dt.timedelta(i)},orders,{v}\n" for i, v in enumerate(values) if i not in skip))
    files = {"readings": str(folder / "r.csv")}
    if goals:
        (folder / "g.csv").write_text("metric,good,low,high,worth\norders," + goals + "\n")
        files["goals"] = str(folder / "g.csv")
    return solver.solve(Problem(datasets=files, parameters=parameters))


def test_example_finds_what_was_planted(example):
    _, r = example
    assert r.status == "solved"
    lasting = {(c["metric"], c["group"]): (c["direction"], c["effect"], c["from"]) for c in r.solution["changes"] if not c["over"]}
    assert lasting == {("orders", "desk lamp"): ("fell", "worse", "2026-11-10"), ("ad spend", "office chair"): ("rose", "worse", "2026-10-26"), ("late deliveries", ""): ("rose", "worse", "2026-11-04")}
    assert {(x["metric"], x["state"]) for x in r.solution["limits"]} == {("late deliveries", "broken"), ("stock", "near")}
    assert [(g["metric"], g["days"]) for g in r.solution["gaps"]] == [("refunds", 3)]
    kinds = {p.kind: p for p in r.problems}
    assert kinds["orders_fell"].certainty == "confirmed" and kinds["orders_fell"].amount > 1000
    assert kinds["low_limit"].certainty == "suspected" and kinds["low_limit"].due


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    first = lambda s: s["changes"][0]  # noqa: E731
    for wrong in ({"after": 1.0}, {"effect": "better"}, {"money": 1.0}, {"over": True}, {"direction": "rose"}, {"compared_with": [r.solution["changes"][0]["from"]] * 9}):
        assert "changes" in failed(lambda s: first(s).update(wrong)), wrong
    assert "complete" in failed(lambda s: s.update(changes=[]))
    assert "limits" in failed(lambda s: s["limits"].pop(0)) and "limits" in failed(lambda s: s["limits"][-1].update(day="2030-01-01"))
    assert "gaps" in failed(lambda s: s.update(gaps=[]))


def test_falls_rises_and_what_is_usual(tmp_path):
    assert ask(tmp_path, WEEK * 8).solution["changes"] == []
    for factor, direction in ((0.5, "fell"), (1.6, "rose")):
        (c,) = ask(tmp_path, WEEK * 5 + [v * factor for v in WEEK * 2]).solution["changes"]
        assert (c["direction"], c["from"], c["effect"], c["over"]) == (direction, str(START + dt.timedelta(35)), "unknown", False)
        assert c["change"] == pytest.approx(factor - 1, abs=1e-3)
    # Below zero a fall is still a fall.
    (c,) = ask(tmp_path, [v - 200 for v in WEEK * 5] + [v - 400 for v in WEEK * 2]).solution["changes"]
    assert c["direction"] == "fell"
    # Without a goal nobody knows whether it is bad, so the problem is only suspected.
    assert ask(tmp_path, WEEK * 5 + [v * 2 for v in WEEK * 2]).problems[0].certainty == "suspected"
    assert ask(tmp_path, WEEK * 5 + [v * 2 for v in WEEK * 2], goals="up,,,").problems == []


def test_limits(tmp_path):
    falling = [200 - 2 * i for i in range(40)]
    r = ask(tmp_path, falling, goals="up,100,,5")
    (x,) = r.solution["limits"]
    assert r.status == "solved" and (x["state"], x["side"], x["day"]) == ("near", "low", str(START + dt.timedelta(50)))
    assert ask(tmp_path, falling, goals="up,100,,5", days_ahead=5).solution["limits"] == []
    assert ask(tmp_path, falling, goals="up,130,,").solution["limits"][0]["state"] == "broken"
    assert ask(tmp_path, WEEK * 6, goals=",20,300,").solution["limits"] == []


def test_what_it_refuses(tmp_path):
    assert "14 days" in ask(tmp_path, WEEK).questions[0]
    assert "one value a day" in ask(tmp_path, WEEK * 6, skip=[i for i in range(1, 41) if i % 7]).questions[0]
    (tmp_path / "r.csv").write_text("date,metric,value\n2026-01-01,a,1\n2026-01-01,a,2\n")
    assert "two values" in solver.solve(Problem(datasets={"readings": str(tmp_path / "r.csv")})).questions[0]
    r = ask(tmp_path, WEEK * 6, skip=[20, 21])
    assert r.status == "solved" and r.solution["changes"] == [] and r.solution["gaps"][0]["days"] == 2
