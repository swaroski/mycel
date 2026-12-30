import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN, Constraint, NeedsInput
from mycel.sensitivity import sensitivity, values


def test_values_stay_sensible():
    assert values(Constraint.parse("budget <= 1000")) == [800, 900, 1100, 1200]
    assert values(Constraint.parse("sites <= 3")) == [2, 4]
    assert values(Constraint.parse("service_level >= 98%")) == pytest.approx([0.976, 0.978, 0.982, 0.984])
    assert all(v >= 0 for v in values(Constraint.parse("late <= 0")))


def test_a_looser_limit_never_makes_the_best_plan_worse():
    solver, problem = Solver.load("site-planner"), Problem.from_file(BUILTIN / "siting" / "example" / "problem.yaml")
    found = sensitivity(solver, problem, time_limit=10)
    assert found.status == "solved" and found.trials
    for t in found.trials:
        assert t.limit.endswith("<=")
        if t.status == "solved" and not t.time_limited and not found.time_limited:
            better = t.change["average_distance"]
            assert better <= 1e-6 if t.tried > t.given else better >= -1e-6
    assert any(t.change.get("average_distance") for t in found.trials)


def test_there_has_to_be_a_limit():
    with pytest.raises(NeedsInput):
        sensitivity(Solver.load("site-planner"), Problem())
