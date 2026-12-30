import copy
from statistics import NormalDist

import pytest

from mycel import Problem, Solver

pytest.importorskip("numpy")
solver = Solver.load("business-simulator")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, flows, changes="", limits=(), **parameters):
    (folder / "f.csv").write_text("name,kind,amount,low,high,swing,delay_days,delay_high,start,end,every,of,change\n" + flows)
    (folder / "c.csv").write_text("change,name,by,delay_days,from\n" + changes)
    given = {"cash": 100, "first": "2026-11", "months": 4} | parameters
    return solver.solve(Problem(datasets={"flows": str(folder / "f.csv")} | ({"changes": str(folder / "c.csv")} if changes else {}), constraints=list(limits), parameters={k: v for k, v in given.items() if v is not None}))


def middle(r):
    return [m["middle"] for m in r.solution["months"]]


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["risk"] < r.baseline["risk"] and r.metrics["changes_made"] == 2
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "cash" in failed(lambda s: s["months"][3].update(out_by_then=0.0))
    assert "cash" in failed(lambda s: s["totals"].update(extra_cash=s["totals"]["extra_cash"] + 1))
    assert "what helps" in failed(lambda s: s["levers"].pop())
    assert "no better plan" in failed(lambda s: [c.update(made=False) for c in s["changes"]])


def test_payments_by_hand(tmp_path):
    # Payment after one month, for sales that begin now, and for sales that have always run.
    late = "Sales,income,100,,,,30.4375,,{},,,,\nRent,cost,60,,,,,,,,,,\n"
    assert middle(ask(tmp_path, late.format("2026-11"))) == [40, 80, 120, 160]
    assert middle(ask(tmp_path, late.format(""))) == [140, 180, 220, 260]
    # Half a month late: half of it comes in the same month. Tax is due in December and March, and fees are 10% of sales.
    r = ask(tmp_path, "Sales,income,100,,,,15.21875,,2026-11,2026-12,,,\nTax,cost,30,,,,,,2026-12,,3,,\nFees,cost,10%,,,,,,,,,Sales,\n", months=5)
    assert middle(r) == [140, 200, 250, 250, 220]
    # From January on, a fifth more is sold and paid at once, for a new cost of 10 a month: 620 at the end in place of 500.
    r = ask(tmp_path, "Sales,income,100,,,,30.4375,,,,,,\nDesk,cost,10,,,,,,2027-01,,,,go\n", "go,Sales,20%,0,2027-01\n")
    assert r.status == "solved" and r.solution["changes"][0]["end_cash_gain"] == 120


def test_the_chance_is_the_known_one(tmp_path):
    # Four months of a cost that is 25 on average and above 30 in one case of ten, with 100 in the bank and 8 a month coming in.
    r = ask(tmp_path, "Sales,income,8,,,,,,,,,,\nCosts,cost,25,20,30,,,,,,,,\n", cash=80)
    spread = 5 / NormalDist().inv_cdf(0.9)
    assert r.status == "solved" and r.metrics["risk"] == pytest.approx(1 - NormalDist(25, spread).cdf(28), abs=0.01)


def test_a_limit_that_cannot_be_met_says_what_would_do(tmp_path):
    flows = "Sales,income,50,40,60,20%,,,,,,,\nCosts,cost,70,,,,,,,,,,\n"
    r = ask(tmp_path, flows, limits=["risk <= 5%"])
    assert r.status == "infeasible" and "more at the start" in str(r.model_dump())
    extra = solver.solve(Problem(datasets={"flows": str(tmp_path / "f.csv")}, parameters={"cash": 100, "first": "2026-11", "months": 4})).metrics["extra_cash"]
    assert ask(tmp_path, flows, limits=["risk <= 5%"], cash=100 + extra).status == "solved"


def test_it_asks_about_bad_files(tmp_path):
    def question(flows, changes="", **parameters):
        r = ask(tmp_path, flows, changes, **parameters)
        assert r.status == "needs_input"
        return " ".join(r.questions)

    assert "between low and high" in question("Sales,income,100,110,120,,,,,,,,\n")
    assert "as percentages" in question("Sales,income,100,,,,,,,,,,\nFees,cost,10,,,,,,,,,Sales,\n")
    assert "has to name an income" in question("Fees,cost,10%,,,,,,,,,Sales,\n")
    assert "give a start" in question("Tax,cost,10,,,,,,,,3,,\n")
    assert "not in flows" in question("Sales,income,100,,,,,,,,,,\n", "more,Sale,10%,,\n")
    assert "not a month" in question("Sales,income,100,,,,,,,,,,\n", first="January")
    assert "cash" in question("Sales,income,100,,,,,,,,,,\n", cash=None)
