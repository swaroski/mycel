import csv
from pathlib import Path

import pytest

from mycel import Problem, Solver
from mycel.bench import _module
from mycel.core import BUILTIN
from mycel.skills import documents


def audit(folder: Path, invoices: str, payments: str, **parameters):
    (folder / "invoices.csv").write_text("invoice_id,vendor,date,total\n" + invoices)
    (folder / "payments.csv").write_text("payment_id,date,payee,amount,reference\n" + payments)
    problem = Problem(datasets={r: str(folder / f"{r}.csv") for r in ("invoices", "payments")}, parameters=parameters)
    result = Solver.load("document-audit").solve(problem)
    assert result.status == "solved", result.summary
    return {(f["type"], f["subject"], f["amount"], f["confidence"]) for f in result.solution["findings"]}, result.solution["allocations"]


def test_example_finds_exactly_what_was_planted():
    result = Solver.load("document-audit").solve(Problem.from_file(BUILTIN / "audit" / "example" / "problem.yaml"))
    assert result.status == "solved"
    assert {(f["type"], f["subject"]) for f in result.solution["findings"]} == {
        ("unpaid_invoice", "INV-0109"), ("duplicate_payment", "P005"), ("duplicate_invoice", "INV 101"), ("payment_without_invoice", "P008"),
        ("document_not_entered", "redfern-0110.txt"), ("price_above_contract", "INV-0106"), ("partly_paid_invoice", "INV-0106"),
        ("billed_not_received", "INV-0103"), ("entered_wrong", "INV-0106"), ("total_error", "INV-0106"),
    }


def test_one_payment_for_several_invoices_and_equal_sums(tmp_path):
    found, splits = audit(tmp_path, "A-1001,Acme Ltd,2025-01-01,100.10\nA-1002,Acme Ltd,2025-01-02,200.20\nA-1003,Acme Ltd,2025-02-01,75.00\nA-1004,Acme Ltd,2025-03-01,75.00\n",
                          "P1,2025-01-20,ACME LTD,300.30,\nP2,2025-02-20,Acme,75.00,\nP3,2025-03-20,Acme,75.00,\n")
    # A monthly bill for the same sum is not a duplicate.
    assert found == set()
    assert [(s["payment_id"], s["invoice_id"]) for s in splits] == [("P1", "A-1001"), ("P1", "A-1002"), ("P2", "A-1003"), ("P3", "A-1004")]


def test_a_payment_that_fits_two_ways_is_left_for_a_person(tmp_path):
    found, splits = audit(tmp_path, "A-1001,Acme Ltd,2025-01-01,10.00\nA-1002,Acme Ltd,2025-01-02,20.00\nA-1003,Acme Ltd,2025-01-03,30.00\nA-1004,Acme Ltd,2025-01-04,40.00\n",
                          "P1,2025-01-20,Acme,50.00,\n", as_of="2025-01-25")
    assert found == {("ambiguous_payment", "P1", "50.00", "uncertain")} and splits == []


def test_a_mistyped_reference_loses_to_the_exact_sum_and_is_questioned(tmp_path):
    found, splits = audit(tmp_path, "A-1001,Acme Ltd,2025-01-01,10.00\nA-1002,Acme Ltd,2025-01-02,20.00\n", "P1,2025-01-20,Acme,20.00,A-1001\n", as_of="2025-01-25")
    assert found == {("reference_mismatch", "P1", "20.00", "uncertain")}
    assert splits[0]["invoice_id"] == "A-1002"


def test_unpaid_is_only_a_question_while_a_payment_is_unexplained(tmp_path):
    found, _ = audit(tmp_path, "A-1001,Acme Ltd,2025-01-01,500.00\n", "P1,2025-01-20,Payflow 7,500.00,\n", as_of="2025-06-01")
    assert ("unpaid_invoice", "A-1001", "500.00", "uncertain") in found


@pytest.mark.parametrize("tamper", ["evidence", "balances", "arithmetic", "payments_conserved", "nothing_left_out"])
def test_the_checker_catches_each_kind_of_wrong_answer(tamper):
    solver = Solver.load("document-audit")
    problem = Problem.from_file(BUILTIN / "audit" / "example" / "problem.yaml")
    solution = solver.solve(problem).solution
    if tamper == "evidence":
        solution["findings"][0]["evidence"][0]["value"] = "12345.67"
    elif tamper == "balances":
        solution["invoices"][1]["open"] = "5.00"
    elif tamper == "arithmetic":
        next(f for f in solution["findings"] if f["type"] == "price_above_contract")["amount"] = "31.00"
    elif tamper == "payments_conserved":
        solution["allocations"][0]["amount"] = "1.00"
    else:
        solution["findings"] = [f for f in solution["findings"] if f["type"] != "unpaid_invoice"]
    assert tamper in {c.name for c in solver.check(problem, solver.params(problem), solution) if not c.passed}


def test_reads_text_and_pdf_invoices(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    doc = documents.invoice(BUILTIN / "audit" / "example" / "documents" / "halden-0106.txt")
    assert (doc.fields["invoice_id"].value, doc.fields["total"].value, doc.fields["total"].line) == ("INV-0106", "720.00", 9)
    assert [str(v) for v in doc.lines[0][:4]] == ["pallet move", "15", "48.00", "720.00"]
    blank = pypdf.PdfWriter()
    blank.add_blank_page(200, 200)
    blank.write(tmp_path / "scan.pdf")
    with pytest.raises(Exception, match="only images"):
        documents.text(tmp_path / "scan.pdf")


def test_benchmark_ledger_is_scored_against_what_was_planted(tmp_path):
    bench = _module("document-audit")
    truth = bench.ledger(tmp_path, 3, size=80)
    assert truth and all((tmp_path / f"{n}.csv").exists() for n in ("invoices", "payments"))
    paid = {r["payment_id"] for r in csv.DictReader((tmp_path / "payments.csv").open())}
    assert {s for k, s in truth if k == "duplicate_payment"} <= paid
    row = bench.run("ledger-3")
    assert row["status"] == "solved" and row["recall"] > 0.9 and row["precision"] > row["lookup_precision"] and row["reproduced"]
