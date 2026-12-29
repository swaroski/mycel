import csv
import shutil
from pathlib import Path

import pytest

from mycel import Problem, Solver
from mycel.bench import _module
from mycel.core import BUILTIN, NeedsInput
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
    found, _ = audit(tmp_path, "A-1001,Acme Ltd,2025-01-01,500.00\n", "P1,2025-01-20,Acme Ltd,123.00,\n", as_of="2025-06-01")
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
    with pytest.raises(Exception, match="no text and no images"):
        documents.text(tmp_path / "scan.pdf")


def test_benchmark_ledger_is_scored_against_what_was_planted(tmp_path):
    bench = _module("document-audit")
    truth = bench.ledger(tmp_path, 3, size=80)
    assert truth and all((tmp_path / f"{n}.csv").exists() for n in ("invoices", "payments"))
    paid = {r["payment_id"] for r in csv.DictReader((tmp_path / "payments.csv").open())}
    assert {s for k, s in truth if k == "duplicate_payment"} <= paid
    row = bench.run("ledger-3")
    assert row["status"] == "solved" and row["recall"] > 0.9 and row["precision"] > row["lookup_precision"] and row["reproduced"]


def test_a_joint_payment_followed_by_a_second_one_is_questioned(tmp_path):
    found, _ = audit(tmp_path, "A-1001,Acme Ltd,2025-01-01,100.10\nA-1002,Acme Ltd,2025-01-02,200.20\n",
                     "P1,2025-01-20,Acme Ltd,300.30,\nP2,2025-03-20,Acme Ltd,200.20,A-1002\n", as_of="2025-03-25")
    assert found == {("possible_duplicate_payment", "P2", "200.20", "uncertain")}


def test_the_later_of_two_payments_is_the_one_questioned(tmp_path):
    bills = "A-1001,Acme Ltd,2025-01-01,100.10\n"
    found, _ = audit(tmp_path, bills, "P1,2025-01-20,Acme Ltd,100.10,\nP2,2025-02-01,Acme Ltd,100.10,A-1001\n")
    assert found == {("possible_duplicate_payment", "P2", "100.10", "uncertain")}


def test_a_hidden_payee_is_one_question_and_never_certain(tmp_path):
    bills = "A-1001,Acme Ltd,2025-01-01,100.10\nB-7,Birch Co,2025-01-01,55.00\n"
    found, _ = audit(tmp_path, bills, "P1,2025-01-20,PAYFLOW 77,100.10,\nP2,2025-01-20,Birch Co,55.00,B-7\n", as_of="2025-04-01")
    assert found == {("payee_mismatch", "P1", "100.10", "uncertain")}
    # Two invoices for that sum: nothing says which, so neither is settled.
    found, _ = audit(tmp_path, bills + "C-3,Cedar Inc,2025-01-01,100.10\n", "P1,2025-01-20,PAYFLOW 77,100.10,\nP2,2025-01-20,Birch Co,55.00,B-7\n", as_of="2025-04-01")
    assert ("payment_without_invoice", "P1", "100.10", "certain") in found


def test_one_mistyped_number_of_two_is_completed_by_the_sum(tmp_path):
    bills = "A-1001,Acme Ltd,2025-01-01,100.10\nA-1002,Acme Ltd,2025-01-02,200.25\n"
    found, splits = audit(tmp_path, bills, "P1,2025-01-20,Acme Ltd,300.35,A-1001 A-1009\n", as_of="2025-04-01")
    assert found == {("reference_mismatch", "P1", "300.35", "uncertain")}
    assert {(s["invoice_id"], s["amount"]) for s in splits} == {("A-1001", "100.10"), ("A-1002", "200.25")}


def test_a_part_payment_without_a_reference_is_one_question(tmp_path):
    bill, paid = "A-1001,Acme Ltd,2025-01-01,100.00\n", "P1,2025-01-20,Acme Ltd,90.00,thank you\n"
    assert audit(tmp_path, bill, paid, as_of="2025-04-01")[0] == {("partly_paid_invoice", "A-1001", "10.00", "uncertain")}
    # Before the due date nothing is late, and the payment still needs its question.
    assert audit(tmp_path, bill, paid, as_of="2025-01-25")[0] == {("possible_short_payment", "P1", "90.00", "uncertain")}


def scan(path, lines):
    from PIL import Image, ImageDraw, ImageFont

    page = Image.new("L", (1240, 900), 255)
    ink = ImageDraw.Draw(page)
    for n, line in enumerate(lines):
        for column, words in zip((80, 640, 820, 1020), line.split("  ")):
            ink.text((column, 80 + n * 60), words.strip(), fill=0, font=ImageFont.load_default(size=30))
    page.save(path, **({"resolution": 150} if path.suffix == ".pdf" else {}))


@pytest.mark.skipif(not shutil.which("tesseract"), reason="needs the tesseract program")
def test_a_scan_is_read_and_its_findings_are_left_for_a_person(tmp_path):
    papers = tmp_path / "documents"
    papers.mkdir()
    page = ["Acme Ltd", "Invoice Number: A-1001", "Date: 2025-01-01", "pallet move  15  48.00  720.00", "Total due: 720.00"]
    scan(papers / "one.png", page)
    scan(papers / "two.pdf", [*page[:1], "Invoice Number: A-1002", *page[2:]])
    (papers / "notes.docx").write_bytes(b"x")
    doc = documents.invoice(papers / "one.png")
    assert doc.scanned and [str(v) for v in doc.lines[0][:4]] == ["pallet move", "15", "48.00", "720.00"]
    (tmp_path / "invoices.csv").write_text("invoice_id,vendor,date,total\nA-1001,Acme Ltd,2025-01-01,725.00\n")
    (tmp_path / "payments.csv").write_text("payment_id,date,payee,amount,reference\nP1,2025-01-20,Acme Ltd,725.00,A-1001\n")
    files = {"invoices": "invoices.csv", "payments": "payments.csv", "documents": "documents"}
    r = Solver.load("document-audit").solve(Problem(datasets={k: str(tmp_path / v) for k, v in files.items()}))
    assert r.status == "solved" and {(f["type"], f["subject"], f["confidence"]) for f in r.solution["findings"]} == {
        ("entered_wrong", "A-1001", "uncertain"), ("document_not_entered", "two.pdf", "uncertain"), ("unreadable_document", "notes.docx", "uncertain")}
    (papers / "broken.png").write_bytes(b"not an image")
    with pytest.raises(NeedsInput, match="not an image"):
        documents.text(papers / "broken.png")
