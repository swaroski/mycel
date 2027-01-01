import copy

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "taxes" / "example" / "problem.yaml"
solver = Solver.load("tax-records")
PAID = "transaction_id,date,payee,amount\n"


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, **files):
    parameters = files.pop("parameters", {})
    for name, text in files.items():
        (folder / f"{name}.csv").write_text(text)
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in files}, parameters=parameters))


def test_example_finds_what_was_planted(example):
    _, r = example
    s = r.solution
    assert r.status == "solved" and [e["sale"] for e in s["tax_errors"]] == ["INV-210"]
    assert s["periods"][0]["difference"] == -418.6 and len(s["periods"]) == 1
    missing = {m["payee"]: m for m in s["missing"]}
    assert len(missing) == 5 and missing["LENSWORKS CAMERA"]["amount"] == 1894 and missing["MARSH JOINERY"]["possible"]
    # Two rules fit, and the one that says more wins.
    assert not s["uncategorized"] and next(c for c in s["categories"] if c["category"] == "rent")["payments"] == 3
    assert {p.kind for p in r.problems} == {"receipt_missing", "return_differs", "sales_tax_wrong", "receipt_without_payment"}


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert {"missing", "unused"} <= failed(lambda s: s["pairs"].pop())
    assert "pairs" in failed(lambda s: s["pairs"][0].update(receipt=s["pairs"][1]["receipt"]))
    assert "missing" in failed(lambda s: s["missing"].pop()) and "missing" in failed(lambda s: s["missing"][0].update(amount=1))
    assert "sales_tax" in failed(lambda s: s.update(tax_errors=[])) and "returns" in failed(lambda s: s["periods"][0].update(records=1))
    assert "categories" in failed(lambda s: s["categories"][0].update(documented=1)) and "unused" in failed(lambda s: s.update(unused=[]))


def test_receipts_are_shared_out_so_that_most_payments_have_one(tmp_path):
    paid = PAID + "A,2026-01-05,Cafe Roma,12\nB,2026-01-10,Cafe Roma,12\n"
    slips = "receipt_id,date,payee,total\nR1,2026-01-10,Roma,12\nR2,2026-01-01,Roma,12\n"
    r = ask(tmp_path, transactions=paid, receipts=slips)
    assert r.status == "solved" and r.solution["missing"] == []
    # R1 is nearer to both, R2 reaches only A. First come, first served would leave B without one.
    r = ask(tmp_path, transactions=PAID + "A,2026-01-09,Cafe Roma,12\nB,2026-01-14,Cafe Roma,12\n", receipts=slips.replace("2026-01-01", "2026-01-03"))
    assert r.status == "solved" and r.metrics["missing"] == 0 and r.baseline["missing"] == 1
    # Another name, another amount and a far day do not fit.
    for slip in ("R1,2026-01-05,Luigi,12", "R1,2026-01-05,Cafe Roma,12.01", "R1,2026-02-05,Cafe Roma,12"):
        assert ask(tmp_path, transactions=PAID + "A,2026-01-05,Cafe Roma,12\n", receipts=f"receipt_id,date,payee,total\n{slip}\n").metrics["missing"] == 1
    # A receipt that names its payment belongs to it, whatever it says.
    assert ask(tmp_path, transactions=PAID + "A,2026-01-05,Cafe Roma,12\n", receipts="receipt_id,date,payee,total,transaction_id\nR1,2025-01-05,Luigi,9,A\n").metrics["missing"] == 0


def test_rules_that_disagree_and_what_it_refuses(tmp_path):
    r = ask(tmp_path, transactions=PAID + "A,2026-01-05,Rail Cafe,12\nB,2026-01-05,Zoo,-3\nC,2026-01-05,Railway,5\n", rules="words,category\nrail,travel\ncafe,meals\n")
    # Both words are four letters long, so neither rule says more.
    assert r.status == "solved" and {u["transaction"]: u["why"] for u in r.solution["uncategorized"]} == {"A": "the rules say meals and travel", "B": "no rule names it"}
    assert "twice" in ask(tmp_path, transactions=PAID + "A,2026-01-05,x,1\nA,2026-01-05,x,1\n").questions[0]
    assert "no payment" in ask(tmp_path, transactions=PAID + "A,2026-01-05,x,1\n", receipts="receipt_id,date,payee,total,transaction_id\nR,2026-01-05,x,1,Z\n").questions[0]
    assert "Add the sales" in ask(tmp_path, transactions=PAID + "A,2026-01-05,x,1\n", returns="from,to,tax_due\n2026-01-01,2026-03-31,5\n").questions[0]
