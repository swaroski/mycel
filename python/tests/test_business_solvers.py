"""The solvers for contracts, customers, working hours and profit."""
import copy

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

NAMES = {"contracts": "contract-calendar", "customers": "customer-watch", "hours": "hours-review", "profit": "profit-finder"}


@pytest.fixture(scope="module", params=NAMES)
def example(request):
    solver, problem = Solver.load(NAMES[request.param]), Problem.from_file(BUILTIN / request.param / "example" / "problem.yaml")
    return request.param, solver, problem, solver.solve(problem)


def ask(name, folder, parameters=None, **files):
    for role, text in files.items():
        (folder / f"{role}.csv").write_text(text)
    return Solver.load(NAMES[name]).solve(Problem(datasets={r: str(folder / f"{r}.csv") for r in files}, parameters=parameters or {}))


def test_the_examples_find_what_was_planted(example):
    name, _, _, r = example
    assert r.status == "solved"
    found = {p.kind for p in r.problems}
    assert found == {
        "contracts": {"notice_due", "paid_after_end", "covered_twice", "document_missing", "contract_ends"},
        "customers": {"customer_quiet", "customer_buys_less"},
        "hours": {"steady_overtime", "rest_too_short", "week_too_long", "day_too_long", "hours_clash"},
        "profit": {"product_loses_money", "sold_below_cost", "comes_back_often", "customer_costs_money"},
    }[name]
    if name == "hours":  # everybody's load is in the answer, and only overtime is a problem
        assert [p.subject for p in r.problems if p.kind == "steady_overtime"] == ["Amira Castell"] and len(r.solution["load"]) == 8


def test_the_checker_catches_a_changed_answer(example):
    _, solver, problem, r = example
    params = solver.params(problem)
    assert all(c.passed is not False for c in solver.check(problem, params, r.solution))
    for key, rows in r.solution.items():
        if isinstance(rows, list) and rows:
            less, changed = copy.deepcopy(r.solution), copy.deepcopy(r.solution)
            less[key].pop()
            number = next(k for k, v in rows[0].items() if isinstance(v, (int, float)) and not isinstance(v, bool)) if any(isinstance(v, (int, float)) for v in rows[0].values()) else None
            assert any(c.passed is False for c in solver.check(problem, params, less)), key
            if number:
                changed[key][0][number] += 3
                assert any(c.passed is False for c in solver.check(problem, params, changed)), (key, number)


def test_notice_dates_at_the_end_of_a_month(tmp_path):
    head = "contract,party,end,renews_months,notice_days\n"
    r = ask("contracts", tmp_path, {"today": "2027-02-01"}, contracts=head + "A,x,2026-08-31,6,10\nB,x,2026-01-31,1,0\nC,x,2027-02-11,12,11\nD,x,2027-02-11,12,10\n")
    notice = {n["contract"]: (n["notice_by"], n["renews_on"], n["renews_until"]) for n in r.solution["notice"]}
    # Six months after 31 August is the last day of February, and the term after that ends on the 31st again.
    assert r.status == "solved" and notice["A"] == ("2027-02-18", "2027-02-28", "2027-08-31") and notice["B"] == ("2027-02-28", "2027-02-28", "2027-03-31")
    assert [m["contract"] for m in r.solution["missed"]] == ["C"] and notice["D"][0] == "2027-02-01"
    assert "How many days" in ask("contracts", tmp_path, contracts="contract,party,end,renews_months\nA,x,2027-01-01,12\n").questions[0]
    assert "twice" in ask("contracts", tmp_path, contracts=head + "A,x,2027-01-01,,\nA,x,2028-01-01,,\n").questions[0]


def test_a_slow_customer_is_not_called_quiet(tmp_path):
    days = lambda step, last: [f"2026-{1 + d // 28:02d}-{1 + d % 28:02d}" for d in range(0, last, step)]  # noqa: E731
    rows = [(d, "weekly", 10) for d in days(7, 250)] + [(d, "slow", 10) for d in days(56, 300)] + [(d, "steady", 10) for d in days(7, 330)]
    r = ask("customers", tmp_path, orders="date,customer,amount\n" + "".join(f"{d},{c},{a}\n" for d, c, a in sorted(rows)))
    assert r.status == "solved" and [q["customer"] for q in r.solution["quiet"]] == ["weekly"]
    short = "date,customer,amount\n" + "".join(f"2026-01-{d:02d},a,1\n" for d in range(1, 9))
    assert "cover 7 days" in ask("customers", tmp_path, orders=short).questions[0]


def test_night_shifts_and_split_days(tmp_path):
    head = "name,date,start,end,break_minutes\n"
    # A night ends at six. Ten hours later is too early, and a split day has its rest measured from the last end.
    r = ask("hours", tmp_path, hours=head + "N,2026-03-02,22:00,06:00,30\nN,2026-03-03,16:00,22:00,0\nS,2026-03-02,08:00,12:00,0\nS,2026-03-02,15:00,21:30,0\nS,2026-03-03,08:30,12:00,0\n")
    assert r.status == "solved" and {(x["name"], x["hours"]) for x in r.solution["rest"]} == {("N", 10.0)}
    assert not r.solution["clashes"] and r.solution["load"] == []
    assert "same way" in ask("hours", tmp_path, hours=head + "Ann,2026-03-02,08:00,12:00,0\n", staff="name,weekly_hours\nAnne,40\n").questions[0]
    assert "no working time" in ask("hours", tmp_path, hours=head + "A,2026-03-02,08:00,08:20,30\n").questions[0]


def test_what_a_product_really_leaves(tmp_path):
    sales = "date,product,quantity,price,discount\n2026-01-01,A,10,10,0\n2026-12-31,A,10,10,30\n2026-06-01,B,1,5,0\n"
    costs = "product,unit_cost,handling,return_cost\nA,6,1,2\nB,6,0,0\n"
    r = ask("profit", tmp_path, sales=sales, costs=costs, returns="date,product,quantity,refund,resold\n2026-12-31,A,5,50,5\n")
    a = next(p for p in r.solution["products"] if p["product"] == "A")
    # 200 less 30 and 50 comes in. 15 units stay sold at 6, 20 are sent at 1, and 5 come back at 2.
    assert r.status == "solved" and (a["revenue"], a["cost"], a["profit"]) == (120, 120, 0)
    assert [(x["product"], x["loss"], x["because"]) for x in r.solution["losses"]] == [("B", 1, "the price")]
    assert "no row for B" in ask("profit", tmp_path, sales=sales, costs="product,unit_cost\nA,6\n").questions[0]
    assert "percentage" in ask("profit", tmp_path, sales="date,product,quantity,price,discount\n2026-01-01,A,1,5,10\n", costs=costs).questions[0]
