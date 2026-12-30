import json
import shutil
import subprocess
import sys

import pytest

from mycel import NeedsInput, Problem, Solver, classify
from mycel.cli import main
from mycel.compute import LinearModel
from mycel.core import BUILTIN, Constraint, catalogue, listing, read_manifest, replay, reverify
from mycel.skills import skills, tables

AUDIT = BUILTIN / "audit" / "example" / "problem.yaml"

# A complete solver, also the template in docs/writing-a-solver.md.
TINY_YAML = """
name: tiny
version: 0.1.0
mycel: ">=0.1.0"
summary: Picks a number.
entry: solver:Tiny
problem_types: [toy]
objective: The smallest number at or above the limit
datasets: {}
constraints: { at_least: The limit. }
verification: [The number is at or above the limit]
metrics: [number]
agent_brief: Only for tests.
limitations: [Nothing useful]
"""
TINY = """
from mycel import Candidate, Check, Solver

class Tiny(Solver):
    def prepare(self, problem, params):
        return problem.limit("at_least").value
    def baseline(self, data):
        return Candidate(name="hundred", solution={"number": 100}, metrics={"number": 100})
    def propose(self, data, attempt, failed, seconds):
        # Starts too low and corrects itself from the check that failed.
        number = failed[0].solution["number"] + 1 if failed else data - 2
        return [Candidate(name=f"try {attempt}", solution={"number": number}, metrics={"number": number}, score=number)]
    def check(self, problem, params, solution):
        ok = solution["number"] >= problem.limit("at_least").value
        return [Check(name="limit", kind="constraint", passed=ok, detail=str(solution["number"]))]
    def describe(self, data, best, baseline):
        return f"{best.solution['number']}", []
"""


@pytest.fixture
def tiny(tmp_path):
    (tmp_path / "tiny").mkdir()
    (tmp_path / "tiny" / "solver.yaml").write_text(TINY_YAML)
    (tmp_path / "tiny" / "solver.py").write_text(TINY)
    return Solver.load(str(tmp_path / "tiny"))


def test_failed_checks_drive_the_next_round_and_verdicts_are_earned(tiny):
    problem = Problem(constraints=["at_least >= 7"])
    done = tiny.solve(problem)
    assert (done.status, done.solution["number"], len(done.alternatives)) == ("solved", 7, 2)
    # Out of rounds, or unchecked: never called solved.
    assert tiny.solve(problem, max_iterations=2).status == "unverified"
    assert tiny.solve(problem, verify=False).status == "unverified"


def test_a_constraint_the_solver_does_not_know_is_asked_about_not_ignored(tiny):
    result = tiny.solve(Problem(constraints=["at_least >= 7", "colour >= 3"]))
    assert result.status == "needs_input" and "colour" in result.questions[0]
    assert Constraint.parse("service_level >= 98%").value == pytest.approx(0.98)
    with pytest.raises(NeedsInput):
        Constraint.parse("service_level > 98")


def test_a_saved_run_can_be_replayed_and_an_edit_is_noticed(tmp_path):
    result = Solver.load("document-audit").solve(Problem.from_file(AUDIT))
    run = result.save(tmp_path / "run")
    assert all(c.passed for c in replay(run)) and all(c.passed for c in reverify(run))
    saved = json.loads((run / "result.json").read_text())
    saved["solution"]["findings"][0]["amount"] = "1.00"
    (run / "result.json").write_text(json.dumps(saved))
    failed = {c.name for c in reverify(run) if not c.passed}
    assert {"solution", "arithmetic"} <= failed
    (run / "inputs" / "payments" / "payments.csv").write_text((run / "inputs" / "payments" / "payments.csv").read_text().replace("922.50", "922.51"))
    assert "inputs" in {c.name for c in reverify(run) if not c.passed}


def test_every_builtin_solver_is_described_and_found_by_its_problem():
    assert {m.name for m in catalogue()} == {"theorem-prover", "hypothesis-finder", "agent-review", "architecture-review", "distribution-planner", "cloud-costs", "code-repair", "data-quality", "document-audit", "energy-saver", "experiment-analyst", "incident-finder", "inventory-optimizer", "literature-finder", "project-planner", "site-planner", "spending-review", "timetable-planner", "traffic-planner", "vehicle-router", "workforce-scheduler"}
    for folder in ("audit", "billing", "energy", "experiment", "incident", "inventory", "literature", "project", "quality", "repair", "routing", "siting", "spending", "timetable", "workforce", "agents", "architecture", "distribution", "traffic", "theorem", "hypothesis"):
        problem = Problem.from_file(BUILTIN / folder / "example" / "problem.yaml")
        name = next(m.name for m in catalogue() if Solver.load(m.name).folder.name == folder)
        assert classify(problem)[0][0] == name
    assert classify(Problem(objective="write a poem")) == []
    assert classify(Problem(objective="Which clinics should we open so that people travel least?"))[0][0] == "site-planner"
    assert {s for m in catalogue() for s in m.skills} <= skills().keys()


def test_tables_report_bad_cells_with_their_line(tmp_path):
    file = tmp_path / "t.csv"
    file.write_text("Date,Amount\n2025-01-02,\"1,200.50\"\n03/04/2025,x\n")
    with pytest.raises(NeedsInput) as e:
        tables.read(file, {"date": tables.date, "amount": tables.decimal})
    assert "line 3" in e.value.questions[0] and len(e.value.questions) == 2
    with pytest.raises(NeedsInput, match="needs the columns price"):
        tables.read(file, {"price": tables.decimal})
    assert str(tables.decimal("(1,200.50)")) == "-1200.50"


@pytest.mark.parametrize("engine", ["highs", "cpsat"])
def test_engines_agree_on_a_small_model(engine):
    m = LinearModel()
    x, y = m.var(high=10, cost=-3), m.var(high=10, cost=-2)
    m.add({x: 2, y: 1}, high=11)
    m.add({x: 1, y: 3}, high=18)
    found = m.solve(engine)
    # Checked by hand: x=3, y=5 is the best whole corner.
    assert (found.status, found.objective, found.values) == ("optimal", -19, [3, 5])
    m.add({x: 1}, low=11)
    assert m.solve(engine).status == "infeasible"


def test_a_program_can_list_solvers_and_follow_a_run(tiny, capfd):
    listed = {s["name"]: s for s in listing()}
    audit = listed["document-audit"]
    assert audit["missing"] is None and audit["parameters"]["payment_terms_days"]["default"] == 30
    assert audit["example"]["problem"]["datasets"]["documents"] == "documents"
    steps = []
    done = tiny.solve(Problem(constraints=["at_least >= 7"]), on_step=steps.append)
    assert steps == done.record["trace"] and steps[-1]["step"] == "select"
    assert main(["solve", "document-audit", "--config", str(AUDIT), "--json", "--progress", "--out", "none"]) == 0
    out, err = capfd.readouterr()
    assert json.loads(out)["status"] == "solved" and [json.loads(line)["step"] for line in err.splitlines()][0] == "understand"


def test_command_line(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["search", "roster"]) == 0 and "workforce-scheduler" in capsys.readouterr().out
    assert main(["inspect", "inventory-optimizer"]) == 0 and "service_level" in capsys.readouterr().out
    shutil.copytree(AUDIT.parent, tmp_path / "x")
    assert main(["solve", "auto", "--config", "x/problem.yaml", "--out", "run"]) == 0
    assert main(["verify", "run"]) == 0 and main(["replay", "run"]) == 0
    capsys.readouterr()
    assert main(["solve", "document-audit"]) == 2 and "Add a invoices" not in capsys.readouterr().out.replace("Add a invoices dataset", "")
    assert main(["solve", "nothing"]) == 1


def test_every_solver_says_which_ways_it_tries():
    for folder in BUILTIN.glob("*/solver.yaml"):
        m, code = read_manifest(folder.parent), (folder.parent / "solver.py").read_text("utf-8")
        assert len(m.strategies) >= 2, m.name
        # Under the names that an answer uses, or they would lead nowhere.
        assert not [s for s in m.strategies if s not in code and s.replace(" ", "_") not in code], m.name


def test_what_an_engine_prints_stays_out_of_the_answer(tiny, tmp_path):
    noisy = TINY.replace("    def prepare(self, problem, params):\n", "    def prepare(self, problem, params):\n        import ctypes; ctypes.CDLL(None).puts(b'noise from C')\n")
    assert noisy != TINY
    (tmp_path / "tiny" / "solver.py").write_text(noisy)
    done = subprocess.run([sys.executable, "-m", "mycel", "solve", str(tmp_path / "tiny"), "--constraint", "at_least >= 7", "--json", "--out", "none"], capture_output=True, text=True)
    assert json.loads(done.stdout)["solution"]["number"] == 7 and "noise" not in done.stderr


def test_a_solver_can_be_tried_on_its_own_example(capsys):
    assert main(["solve", "document-audit", "--example", "--out", "none"]) == 0 and "document-audit: solved" in capsys.readouterr().out
    assert main(["solve", "auto", "--example"]) != 0


def test_every_question_in_the_readme_finds_its_solver():
    readme = (BUILTIN.parents[3] / "README.md").read_text("utf-8")
    asked = [line.split("|")[2:4] for line in readme.split("## Problems it solves")[1].split("## Install")[0].splitlines() if "?" in line and line.startswith("|")]
    assert {name.strip(" `") for _, name in asked} == {m.name for m in catalogue()}
    assert not [(q, classify(Problem(objective=q))[:2]) for q, name in asked if classify(Problem(objective=q))[:1][0][0] != name.strip(" `")]
