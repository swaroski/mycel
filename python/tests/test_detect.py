"""What a solver says somebody has to deal with, from its own checked example."""
import pytest

from mycel.core import Detects, Manifest, Problem, Solver, catalogue, detect

LOOKING = [m.name for m in catalogue() if m.detects]


def manifest(**rest):
    solver = catalogue()[0].model_dump()
    table = {"department": "Finance", "kind": "{type}", "subject": "{id}", "text": "{id} costs {amount}", **rest}
    return Manifest(**{**solver, "detects": {"rows": table}})


def test_rows_become_problems_as_the_manifest_says():
    m = manifest(only=["amount > 0", "day <= today"], certain=["type in late, twice"], severity={"high": ["amount >= 100"], "critical": ["amount >= limit"]}, amount="amount", due="day", entities={"invoice": "id", "supplier": "who"}, fix={"late": "Pay {id}.", "any": "Look at {id}."})
    row = {"id": "A1", "type": "late", "amount": 120.5, "day": "2026-12-01", "who": None}
    rows = [row, {**row, "amount": 30}, {**row, "id": "A2", "type": "odd"}, {**row, "id": "A3", "amount": 0}, {**row, "id": "A4", "day": "2027-02-01"}, {**row, "id": "A5", "amount": 900}, {"id": "A6"}]
    first, second, third = detect(m, {"rows": rows, "today": "2027-01-01", "limit": 500})
    assert (first.subject, first.severity) == ("A5", "critical")
    # Two rows of one kind about one invoice are one problem, with the money of both.
    assert (second.subject, second.rows, second.amount, second.certainty, second.fix, second.due, second.severity) == ("A1", 2, 150.5, "confirmed", "Pay A1.", "2026-12-01", "high")
    assert second.text == "A1 costs 120.50" and second.entities == [{"type": "invoice", "name": "A1"}] and len(second.evidence) == 2
    assert (third.subject, third.certainty, third.fix) == ("A2", "suspected", "Look at A2.")


@pytest.mark.parametrize("bad", ["amount", "amount ~ 3", "Amount > 3", "> 3"])
def test_a_condition_nobody_can_read_is_refused(bad):
    with pytest.raises(ValueError, match="is not a condition"):
        Detects(department="Finance", kind="x", subject="x", text="x", only=[bad])


@pytest.mark.parametrize("name", LOOKING)
def test_every_solver_that_looks_for_problems_finds_some_in_its_example(name):
    solver = Solver.load(name)
    result = solver.solve(Problem.from_file(solver.folder / "example" / "problem.yaml"))
    assert result.status == "solved" and result.problems, result.summary
    assert len({(p.kind, p.subject) for p in result.problems}) == len(result.problems)
    for p in result.problems:
        # An empty column would leave a gap in the text or an unnamed thing.
        assert p.kind and p.subject and p.evidence and "  " not in p.text and not p.text.startswith((":", ",")), p


def test_an_answer_that_was_not_checked_reports_no_problems():
    solver = Solver.load("document-audit")
    assert solver.solve(Problem.from_file(solver.folder / "example" / "problem.yaml"), verify=False).problems == []
