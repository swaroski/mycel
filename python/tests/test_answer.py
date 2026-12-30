"""Answers that came from elsewhere, checked against the same files."""

from __future__ import annotations

import json

import pytest

from mycel.answer import read
from mycel.core import NeedsInput, Problem, Solver, catalogue, reverify
from mycel.skills import tables

TABLES = {"workforce-scheduler": "assignments", "timetable-planner": "lessons", "vehicle-router": "visits", "site-planner": "open", "project-planner": "tasks", "document-audit": "findings"}


def reply(rows: list[dict], columns: list[str]) -> str:
    line = lambda cells: "| " + " | ".join("" if c is None else str(c) for c in cells) + " |"  # noqa: E731
    return "\n".join(["Here is the plan:", "", line(f"**{c}**" for c in columns), line("---" for _ in columns), *(line(r[c] for c in columns) for r in rows), "", "Hope this helps!"])


@pytest.mark.parametrize("name", TABLES)
def test_a_right_answer_passes_and_a_spoiled_one_does_not(name, tmp_path):
    solver = Solver.load(name)
    assert solver.manifest.answer and [solver.manifest.answer.columns, solver.manifest.answer.optional_columns] == [list(c) for c in solver.answer]
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    rows = solver.solve(problem, time_limit=20).solution[TABLES[name]]
    columns = [c for group in solver.answer for c in group if c in rows[0]]

    def judged(rows):
        return solver.solve(problem.model_copy(update={"answer": reply(rows, columns)}), time_limit=1)

    right = judged(rows)
    assert right.verified, right.verification
    assert all(c.passed for c in reverify(right.save(tmp_path / "run")) if c.required)
    if name != "site-planner":  # opening fewer sites is allowed
        assert judged(rows[1:]).status == "unverified"
    key = {"timetable-planner": "room", "project-planner": "task", "document-audit": "subject"}.get(name, columns[0])
    invented = judged([{**rows[0], key: "Nobody Atall"}, *rows[1:]])
    assert invented.status == "unverified" and "Nobody Atall" in next(c.detail for c in invented.verification if c.name == "names")


def test_a_second_shift_on_one_day_is_seen():
    solver = Solver.load("workforce-scheduler")
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    rows = solver.solve(problem, time_limit=20).solution["assignments"]
    result = solver.solve(problem.model_copy(update={"answer": reply([*rows, rows[-1]], list(rows[0]))}), time_limit=1)
    assert "one_shift_a_day" in [c.name for c in result.verification if not c.passed]


def test_a_time_that_cannot_be_kept_is_seen():
    solver = Solver.load("vehicle-router")
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    rows = solver.solve(problem, time_limit=10).solution["visits"]
    rows[1]["service_begins"] = rows[0]["service_begins"]
    result = solver.solve(problem.model_copy(update={"answer": reply(rows, ["vehicle", "order", "stop", "service_begins"])}), time_limit=1)
    assert [c.name for c in result.verification if not c.passed] == ["windows"]


def test_reading_an_answer():
    need, may = {"name": tables.text, "date": tables.date}, {"skill": tables.text}
    names = lambda text: [r["name"] for r in read(text, need, may)]  # noqa: E731
    assert names("Name,Date\nAda,2026-01-05\n") == names("name\tdate\nAda\t2026-01-05") == names("Sure!\n```csv\nname;date\nAda;2026-01-05\n```\nBye") == ["Ada"]
    # One table a week, and a summary that is something else.
    assert names("| Name | Date |\n|---|---|\n| Ada | 2026-01-05 |\n\nWeek 2\n| Date | Name |\n|:-:|--|\n| 2026-01-12 | `Bo` |\n\n| Total | 2 |\n|---|---|\n| a | b |") == ["Ada", "Bo"]
    for bad in ("I cannot make a roster.", "name,when\nAda,Monday", "name,date\nAda,Monday", "name,date\n", "\n", "|a|\n|b|"):
        with pytest.raises(NeedsInput):
            read(bad, need, may)


def test_a_solver_that_cannot_check_one_says_who_can():
    solver = Solver.load("inventory-optimizer")
    result = solver.solve(Problem.from_file(solver.folder / "example" / "problem.yaml").model_copy(update={"answer": "a,b\n1,2"}))
    assert result.status == "needs_input" and "workforce-scheduler" in result.questions[0]
    assert {m.name for m in catalogue() if m.answer} == set(TABLES)
    assert json.loads(result.model_dump_json())["record"]["problem"]["answer"] == "a,b\n1,2"
