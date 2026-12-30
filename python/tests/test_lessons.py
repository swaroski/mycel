from test_core import TINY, TINY_YAML

import pytest

from mycel import Problem, Solver, classify
from mycel.cli import main
from mycel.lessons import leaning, lessons, saved, trial

SLOW = TINY.replace('metrics={"number": number}, score=number)', 'metrics={"number": number}, score=number, time_limited=True)')


@pytest.fixture
def runs(tmp_path):
    (tmp_path / "tiny").mkdir()
    (tmp_path / "tiny" / "solver.yaml").write_text(TINY_YAML)
    (tmp_path / "tiny" / "solver.py").write_text(SLOW)
    solver = Solver.load(str(tmp_path / "tiny"))
    for i, (limit, rounds) in enumerate([(7, 5), (8, 5), (9, 1), (10, 1)]):
        solver.solve(Problem(constraints=[f"at_least >= {limit}"]), max_iterations=rounds, time_limit=30).save(tmp_path / "runs" / str(i))
    (tmp_path / "runs" / "broken").mkdir()
    (tmp_path / "runs" / "broken" / "result.json").write_text("{")
    return tmp_path


def test_what_went_wrong_twice_becomes_advice(runs):
    found = [r for _, r in saved(runs / "runs")]
    (one,) = lessons(found)
    assert (one.runs, one.solved, one.stopped_on_time) == (4, 2, 4) and list(one.failed_checks.values()) == [2]
    assert "--time-limit 60" in one.advice[0] and "failed in 2 of 4" in one.advice[1]
    assert leaning(found) == {"tiny": 0.0} and leaning(found[:2]) == {} and lessons([]) == []


def test_past_success_only_settles_close_calls():
    problem = Problem(objective="plan the deliveries of our vans")
    plain = classify(problem)
    assert classify(problem, {plain[0][0]: -0.2})[0][0] == plain[0][0] or plain[0][1] - plain[1][1] < 0.2
    assert dict(classify(problem, {"vehicle-router": 0.1}))["vehicle-router"] == pytest.approx(dict(plain)["vehicle-router"] + 0.1)


def test_a_change_is_tried_on_saved_problems_and_leaves_them_alone(runs, capsys):
    before = {p: p.read_bytes() for p in (runs / "runs").rglob("*.json")}
    done = trial(Solver.load(str(runs / "tiny")), runs / "runs")
    assert [(t.before, t.after) for t in done] == [("solved", "solved")] * 2 + [("unverified", "solved")] * 2 and [t.same_answer for t in done] == [True, True, False, False]
    assert before == {p: p.read_bytes() for p in (runs / "runs").rglob("*.json")}
    assert main(["lessons", "--runs", str(runs / "runs")]) == 0 and "2 of 4 runs solved" in capsys.readouterr().out
    assert main(["trial", str(runs / "tiny"), "--runs", str(runs / "runs"), "--most", "1"]) == 0 and "unverified before, solved now" in capsys.readouterr().out
