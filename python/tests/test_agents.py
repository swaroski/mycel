import copy

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN
from mycel.solvers.agents.solver import fisher

solver = Solver.load("agent-review")
EXAMPLE = Problem.from_file(BUILTIN / "agents" / "example" / "problem.yaml")


def test_every_kind_of_problem_is_found_and_nothing_else(tmp_path):
    (tmp_path / "calls.csv").write_text(
        "run,step,tool,input,output,ok\n"
        "loop,1,read,a,1,yes\nloop,2,read,a,1,yes\nloop,3,read,a,1,yes\n"
        "waits,1,read,a,1,yes\nwaits,2,read,a,2,yes\nwaits,3,read,a,3,yes\n"  # the output changes
        "stuck,1,read,a,no,no\nstuck,2,read,a,no,no\nstuck,3,read,b,1,yes\n"
        "ends,2,read,b,no,no\nends,1,read,a,1,yes\n"  # out of order in the file
        "odd,1,fly,a,no,no\nodd,2,read,a,1,yes\n"
    )
    (tmp_path / "tools.csv").write_text("tool\nread\nwrite\n")
    (tmp_path / "expected.csv").write_text("run,tool\nwaits,write\nloop,read\n")
    r = solver.solve(Problem(datasets={k: str(tmp_path / f"{k}.csv") for k in ("calls", "tools", "expected")}))
    assert r.status == "solved" and {(p["run"], p["problem"]) for p in r.solution["problems"]} == {
        ("loop", "going_in_circles"), ("stuck", "same_error_again"), ("ends", "ended_on_an_error"), ("odd", "unknown_tool"), ("waits", "expected_tool_not_used"),
    }
    assert r.metrics["wasted_calls"] == 4


def test_chance_agrees_with_a_known_table():
    # Fisher's tea tasting: 3 of 4 right gives 0.486 on both sides, 4 of 4 gives 0.029.
    assert fisher(3, 4, 1, 4) == pytest.approx(34 / 70) and fisher(4, 4, 0, 4) == pytest.approx(2 / 70)


@pytest.mark.parametrize("change, noticed", [
    (lambda s: s["problems"].pop(), "problems"), (lambda s: s["problems"][0].update(lines=[2]), "evidence"),
    (lambda s: s["tools"][0].update(failed=99), "counts"), (lambda s: s["signs"][0].update(p=0.5), "chance"), (lambda s: s["signs"][1].update(p_adjusted=0.0), "chance"),
])
def test_the_checker_catches_a_changed_review(change, noticed):
    s = copy.deepcopy(solver.solve(EXAMPLE).solution)
    assert all(c.passed for c in solver.check(EXAMPLE, solver.params(EXAMPLE), s))
    change(s)
    assert noticed in {c.name for c in solver.check(EXAMPLE, solver.params(EXAMPLE), s) if not c.passed}
