import copy

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "spending" / "example" / "problem.yaml"
solver = Solver.load("spending-review")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, contracts, projects="", **parameters):
    (folder / "c.csv").write_text(contracts)
    files = {"contracts": str(folder / "c.csv")}
    if projects:
        (folder / "p.csv").write_text(projects)
        files["projects"] = str(folder / "p.csv")
    return solver.solve(Problem(datasets=files, parameters=parameters))


def test_example_is_solved_and_accuses_nobody(example):
    problem, r = example
    assert r.status == "solved" and r.solution["counts"] == {"over_cost": 2, "split": 3, "one_bid": 10, "repeated": 1, "late": 2}
    said = (r.summary + " ".join(f.text for f in r.findings) + str(r.solution)).lower()
    assert not any(word in said for word in ("fraud", "corrupt", "illegal", "guilty", "crime"))
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_question_without_evidence(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    split = lambda s: next(q for q in s["questions"] if q["kind"] == "split")  # noqa: E731
    assert failed(lambda s: None) == set()
    assert "evidence" in failed(lambda s: split(s)["contract_lines"].pop())
    assert "evidence" in failed(lambda s: split(s).update(who="Someone Else Ltd"))
    assert "evidence" in failed(lambda s: s["questions"][0].update(amount=1.0))
    assert "complete" in failed(lambda s: s["questions"].remove(split(s)))
    assert "totals" in failed(lambda s: s["totals"].update(amount=1.0))


def test_the_edges_of_every_rule(tmp_path):
    head = "contract,supplier,amount,buyer,date\n"

    def kinds(rows, **parameters):
        return ask(tmp_path, head + rows, **parameters).solution["counts"]

    # Together exactly at the limit, and on the last day that counts.
    pair = "1,Ash Ltd,600,Roads,2025-01-01\n2,ASH LTD ,400,Roads,2025-01-31\n"
    assert kinds(pair, tender_limit=1000, split_days=30) == {"split": 1}
    assert kinds(pair, tender_limit=1000, split_days=29) == {}
    assert kinds(pair, tender_limit=1000.01) == {} and kinds(pair) == {}
    # Two buyers, or one purchase that already went to tender, are no split.
    assert kinds("1,Ash,600,Roads,2025-01-01\n2,Ash,600,Parks,2025-01-02\n", tender_limit=1000) == {}
    assert kinds("1,Ash,1000,Roads,2025-01-01\n2,Ash,600,Roads,2025-01-02\n", tender_limit=1000) == {}
    # One contract over two rows is not entered twice.
    assert kinds("7,Ash,50,Roads,2025-01-01\n7,Ash,50,Roads,2025-01-01\n") == {}
    assert kinds("7,Ash,50,Roads,2025-01-01\n8,Ash,50,Roads,2025-01-01\n") == {"repeated": 1}


def test_projects_need_a_date_to_be_late(tmp_path):
    contracts, projects = "contract,supplier,amount\n1,Ash,5\n", "project,planned_cost,planned_end\nBridge,100,2025-06-01\n"
    r = ask(tmp_path, contracts, projects)
    assert r.status == "needs_input" and "today" in r.questions[0]
    assert ask(tmp_path, contracts, projects, today="2025-12-01").solution["counts"] == {"late": 1}
    assert ask(tmp_path, contracts, projects, today="last week").status == "needs_input"
    assert ask(tmp_path, contracts, projects + "bridge,5,\n", today="2025-12-01").status == "needs_input"
