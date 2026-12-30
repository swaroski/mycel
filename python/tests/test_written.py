import itertools
import json
from pathlib import Path

import pytest

import mycel
from mycel import Problem, Solver
from mycel.cli import main
from mycel.core import catalogue, listing
from mycel.written import write

# The solver that the editor in the web app starts with.
TEMPLATE = Path(__file__).parents[2] / "web/src/app/solver.template.json"


@pytest.fixture
def template():
    return json.loads(TEMPLATE.read_text())


def test_the_template_solves_its_example_and_its_checks_catch_a_wrong_answer(tmp_path, template):
    folder = write(template, tmp_path)
    solver, problem = Solver.load(str(folder)), Problem.from_file(folder / "example/problem.yaml")
    r = solver.solve(problem)
    assert r.status == "solved" and r.solution == {"picked": ["saw", "ladder"], "cost": 100, "value": 155} and r.baseline["value"] == 120
    wrong = {"items": {"picked": ["saw", "saw"]}, "budget": {"picked": ["drill", "saw"]}, "totals": {"value": 999}}
    for name, change in wrong.items():
        assert name in {c.name for c in solver.check(problem, solver.params(problem), {**r.solution, **change}) if not c.passed}


def test_what_cannot_be_a_solver_is_refused_with_a_reason(tmp_path, template, monkeypatch):
    turn = itertools.count()

    def attempt(files={}, **manifest):
        # Each in a place of its own: Python loads a module once per path.
        write({"manifest": {**template["manifest"], **manifest}, "files": {**template["files"], **files}}, tmp_path / str(next(turn)))

    attempt()
    wrong = [
        ("solver.py, line 2", {"solver.py": "x = 1\ndef ("}, {}), ("no class called Picker", {"solver.py": "x = 1"}, {}), ("abstract", {"solver.py": "from mycel import Solver\nclass Picker(Solver): pass"}, {}),
        ("does not load: broken on purpose", {"model.py": "raise RuntimeError('broken on purpose')", "solver.py": "from . import model\nclass Picker: pass"}, {}),
        ("not a file", {"../x.py": ""}, {}), ("not a file", {"example/../../x.csv": ""}, {}), ("another solver", {}, {"name": "site-planner"}), ("name", {}, {"name": "../x"}), ("entry", {}, {"entry": "os:system"}),
        ("larger than 1 MB", {"example/big.csv": "x" * (1 << 20)}, {}), ("does not load", {"example/problem.yaml": "datasets: [1"}, {}),
    ]
    for why, files, manifest in wrong:
        with pytest.raises(ValueError, match=why):
            attempt(files, **manifest)
    assert not (tmp_path / "x.py").exists()
    # One that breaks later is listed with the reason, and hides no other.
    folder = write(template, tmp_path / "first").rename(tmp_path / "my-solver")
    (folder / "solver.py").write_text("raise SystemExit")
    monkeypatch.setenv("MYCEL_SOLVERS", str(tmp_path))
    rows = {s["name"]: s["missing"] for s in listing()}
    assert len(rows) == len(catalogue()) and rows["my-solver"] == "SystemExit" and rows["document-audit"] is None


def test_a_new_solver_starts_from_one_that_works(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert (Path(__file__).parents[2] / "crates/mycel-server/solver.example.json").read_bytes() == TEMPLATE.read_bytes()
    assert (Path(mycel.__file__).parent / "solver.template.json").read_bytes() == TEMPLATE.read_bytes()  # the web app starts from the same one
    assert main(["new", "my-picker"]) == 0
    assert main(["solve", "./my-picker", "--config", "my-picker/example/problem.yaml", "--out", "none"]) == 0
    assert "my-picker: solved" in capsys.readouterr().out
    assert main(["new", "my-picker"]) != 0  # and never writes over one
