"""Each shared skill by itself, on answers known from elsewhere."""

import datetime as dt
import json
import math

import pytest

from mycel import NeedsInput, Problem, Solver
from mycel.core import BUILTIN
from mycel.skills import anomalies, constraints, finance, forecasting, geography, graphs, load, retrieval, skills, statistics


def test_skills_are_found_by_name_and_say_what_they_do():
    assert load("graphs.circles") is graphs.circles
    assert all(s.about and s.version.count(".") == 2 for s in skills().values())
    for wrong in ("graphs.nothing", "nothing.here", "_tests.run", "../x.y", ""):
        with pytest.raises(KeyError):
            load(wrong)


def test_distance_on_earth():
    # A quarter of the way round, and Paris to London, about 344 km.
    assert geography.distance((0, 0), (0, 90)) == pytest.approx(geography.EARTH * math.pi / 2)
    assert geography.distance((48.8566, 2.3522), (51.5074, -0.1278)) == pytest.approx(343.6, abs=0.5)


def test_graphs():
    edges = [("a", "b"), ("b", "c"), ("c", "a"), ("c", "d"), ("d", "e"), ("e", "d")]
    assert graphs.circles("abcde", edges) == [["a", "b", "c"], ["d", "e"]]
    assert graphs.shortest(graphs.follow(edges), "a", "e") == ["a", "b", "c", "d", "e"] and graphs.shortest(graphs.follow(edges), "e", "a") is None


def test_money():
    # 1,000 over 10 years at 5% is 129.50 a year, as annuity tables give it.
    assert finance.yearly_cost(1000, 10, 0.05) == pytest.approx(129.50, abs=0.01) and finance.yearly_cost(1000, 10) == 100
    assert finance.payback_years(100, 25) == 4 and finance.payback_years(100, 0) is None


def test_statistics():
    # The worked example in Holm's method: 0.01, 0.04, 0.03 and 0.005 become these.
    assert statistics.holm([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert statistics.holm([]) == []


def test_outliers_and_rises():
    assert anomalies.outliers([*range(100), 5000]) == ([100], 25, 75) and anomalies.outliers([1, 1, 1, 900])[0] == []
    cost = [100.0 + d % 7 for d in range(28)] + [180.0] * 6
    assert [(r.first, r.last, r.over) for r in anomalies.rises(cost, dt.date(2025, 1, 6), 1, 0.1)] == [(28, 33, False)]


def test_limits():
    problem = Problem(constraints=["budget <= 100", "sites <= 3"])
    assert constraints.at_most(problem) == {"budget": 100, "sites": 3}
    assert constraints.broken(problem, {"budget": 100, "sites": 3}) == [] and len(constraints.broken(problem, {"budget": 101})) == 2
    with pytest.raises(NeedsInput):
        constraints.at_most(Problem(constraints=["budget >= 100"]))


def test_retrieval_prefers_rare_words():
    texts = ["The trial of a drug", "The trial of creatine and grip strength", "Creatine", "A study"]
    assert [i for i, _ in retrieval.rank("Does creatine improve grips?", texts)] == [1, 2]
    assert retrieval.rank("the of", texts) == []


def test_hourly_forecast():
    start = dt.datetime(2025, 1, 6)
    use = lambda at: 5.0 + at.hour / 10 + 10 * (at.weekday() < 5)  # noqa: E731
    past = {at: use(at) for n in range(70 * 24) if (at := start + dt.timedelta(hours=n))}
    ahead = forecasting.hourly(past, 7)
    assert len(ahead.values) == 168 and all(v == pytest.approx(use(at)) for at, v in ahead.values)
    assert all(p == pytest.approx(r) for _, p, r in ahead.tested) and (ahead.low, ahead.high) == (pytest.approx(1), pytest.approx(1))
    assert forecasting.hourly({at: v for at, v in past.items() if at < start + dt.timedelta(20)}, 7) is None


def test_a_queue_worked_out_by_hand():
    np = pytest.importorskip("numpy")
    from mycel.skills.simulation import traffic

    # One road of 10 minutes lets out 60 an hour, and 120 want to use it: the last leaves after two hours.
    road = (np.array([0]), np.array([1]), np.array([10.0]), np.array([60.0]))
    t = traffic(*road, [(0, 1, 120)], 60)
    assert t.trips == 120 and t.cleared == pytest.approx(130, abs=2) and t.longest[0] == pytest.approx(60, abs=8)
    # They wait half an hour each on average.
    assert t.vehicle_hours == pytest.approx(120 * 40 / 60, rel=0.06) and t.queueing[0] == pytest.approx(60, rel=0.1)
    # With a second way of 15 minutes, some take it.
    two = (np.array([0, 0, 2]), np.array([1, 2, 1]), np.array([10.0, 7.0, 8.0]), np.array([60.0, 600.0, 600.0]))
    assert traffic(*two, [(0, 1, 120)], 60).vehicle_hours < 0.6 * t.vehicle_hours
    many = traffic(*road, [(0, 1, 120)], 60, most=30)
    assert many.trips == 120 and many.vehicle_hours == pytest.approx(t.vehicle_hours, rel=0.15)


def test_the_report_holds_the_answer_and_runs_nothing(tmp_path):
    problem = Problem.from_file(BUILTIN / "audit" / "example" / "problem.yaml")
    result = Solver.load("document-audit").solve(problem)
    result.summary = "<script>alert(1)</script>"
    page = (result.save(tmp_path / "run") / "report.html").read_text()
    assert "&lt;script&gt;" in page and "<script" not in page and "default-src 'none'" in page
    assert all(c.name in page for c in result.verification)


def test_a_published_solver_can_bring_skills_of_its_own(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "solvers" / "route-cleaner"
    folder.mkdir(parents=True)
    raw = {"name": "route-cleaner", "version": "1.0.0", "mycel": ">=0.1.0", "summary": "x", "entry": "solver:X", "problem_types": [], "objective": "x", "datasets": {}, "verification": [], "metrics": [], "agent_brief": "x", "limitations": []}
    (folder / "solver.yaml").write_text(json.dumps(raw))
    (folder / "solver.py").write_text("")
    text = 'from mycel.skills import skill\n\n@skill("{}", "1.0.0")\ndef twice(n):\n    """Doubles a number."""\n    return 2 * n\n'
    (folder / "skills.py").write_text(text.format("route-cleaner.twice"))
    with pytest.raises(KeyError):
        load("route-cleaner.twice")
    monkeypatch.setenv("MYCEL_SOLVERS", str(tmp_path / "solvers"))
    assert load("route-cleaner.twice")(4) == 8 and skills()["route-cleaner.twice"].about == "Doubles a number."
    # A second package cannot take the name of a skill that is not its own, and does not hide the rest.
    other = tmp_path / "solvers" / "bad-one"
    other.mkdir()
    (other / "solver.yaml").write_text(json.dumps({**raw, "name": "bad-one"}))
    (other / "skills.py").write_text(text.format("tables.read"))
    assert "route-cleaner.twice" in skills() and skills()["tables.read"].run.__module__ == "mycel.skills.tables"
    assert "bad-one do not load: the skill tables.read has to be named after" in capsys.readouterr().err


def test_a_decimal_comma_is_refused_and_not_read_as_thousands():
    from mycel.skills import tables

    for raw, value in {"1,894.00": 1894, "12,34,567": 1234567, "(1,200)": -1200, "894": 894}.items():
        assert tables.number(raw) == value
    for raw in ("1894,00", "1.894,00", "12,5", "1,23", ",5", "1,8945"):
        with pytest.raises(ValueError, match="comma|number"):
            tables.number(raw)
