"""What-if runs, and the tests a solver can be put through."""

from __future__ import annotations

import json
import random
import shutil

import pytest

from mycel.core import BUILTIN, NeedsInput, Problem, Solver
from mycel.notebook import notebook
from mycel.prove import prove
from mycel.scenarios import Change, changed, table, what_if
from mycel.written import write


def example(name: str) -> tuple[Solver, Problem]:
    solver = Solver.load(name)
    return solver, Problem.from_file(solver.folder / "example" / "problem.yaml")


def test_changes_are_made_to_copies(tmp_path):
    (tmp_path / "t.csv").write_text('name,cost,kind\nAnn,10,a\nBo,20.50,b\n"C, D",30,a\n', "utf-8")
    before = (tmp_path / "t.csv").read_bytes()
    problem = Problem(datasets={"t": str(tmp_path / "t.csv")}, constraints=["budget <= 100", "share >= 95%"])

    def rows(*texts):
        p = changed(problem, [Change.parse(t) for t in texts], tmp_path / "new", random.Random(1))
        return [r["cost"] for r in table(p.datasets["t"])[1]], p.constraints

    assert rows("t.cost * 1.5")[0] == ["15", "30.75", "45"]
    assert rows("t.cost + 5 where kind = a")[0] == ["15", "20.50", "35"]
    assert rows("t.Cost = 7 where name = c, d", "t without name = Ann")[0] == ["20.50", "7"]
    assert rows("budget * 0.8", "share = 98%")[1] == ["budget <= 80", "share >= 0.98"]
    noisy = [float(v) for v in rows("t.cost ~ 20%")[0]]
    assert noisy != [10, 20.5, 30] and all(abs(n / o - 1) <= 0.25 for n, o in zip(noisy, (10, 20.5, 30)))
    assert (tmp_path / "t.csv").read_bytes() == before
    for bad in ("nonsense", "t.cost * lots", "t.cost ~ 5", "t.nope * 2", "x.cost * 2", "t.name * 2", "t.cost * 2 where kind = z", "other * 2"):
        with pytest.raises(NeedsInput):
            rows(bad)


def test_what_if_says_whether_the_plan_survives():
    found = what_if(*example("workforce-scheduler"), {"nothing": ["staff.hourly_cost * 1"], "Hugo is ill": ["staff without name = Hugo Berg", "requests without name = Hugo Berg"], "dearer": ["staff.hourly_cost * 1.1"]})
    same, ill, dear = found.scenarios
    assert found.status == "solved" and same.holds and (same.time_limited or not any(same.change.values())), same
    assert ill.holds is False and "Hugo Berg" in " ".join(ill.breaks)
    assert dear.holds and dear.kept["labor_cost"] > found.metrics["labor_cost"] and (dear.time_limited or dear.metrics["labor_cost"] > found.metrics["labor_cost"])


def test_a_solver_that_works_passes_and_a_broken_one_does_not(tmp_path):
    template = json.loads((BUILTIN.parent / "solver.template.json").read_text("utf-8"))

    def tested(name, old="", new="", file="solver.py"):
        made = json.loads(json.dumps(template))
        made["manifest"]["name"] = name
        assert old in made["files"][file]
        made["files"][file] = made["files"][file].replace(old, new)
        solver = Solver.load(str(write(made, tmp_path)))
        _, checks = prove(solver, Problem.from_file(solver.folder / "example" / "problem.yaml"), 20)
        return {c.name for c in checks if c.passed is False}

    assert tested("good-one") == set()
    # Greedy where it says every choice was tried: a tighter budget gives a better answer, or the simple way wins.
    assert tested("not-best", "max(choices, key=lambda c: sum(r[\"value\"] for r in c))", "next(iter(choices))") & {"better_than_simple", "limits_make_sense"}
    assert "checker_notices" in tested("blind-checker", "passed=abs(cost - solution[\"cost\"]) < 1e-6 and abs(value - solution[\"value\"]) < 1e-6", "passed=True", "check.py")
    assert "changed_files" in tested("fragile", "rows = tables.read(", "assert \"drill,60,100\" in open(problem.datasets[\"items\"]).read()\n        rows = tables.read(")
    assert "example" in tested("crashes", "picked = [r[\"name\"] for r in rows]", "picked = [r[\"nome\"] for r in rows]")
    with pytest.raises(ValueError, match="defines solve, which Mycel has already"):
        tested("in-the-way", "    def baseline(", "    def solve(self, data):\n        return []\n\n    def baseline(")
    shutil.rmtree(tmp_path)


def test_a_run_becomes_a_notebook_that_runs_elsewhere(tmp_path, capsys):
    solver, problem = example("effect-finder")
    result = solver.solve(problem)
    result.save(tmp_path / "run")
    book = json.loads(notebook(tmp_path / "run"))
    shutil.rmtree(tmp_path / "run")
    space: dict = {}
    for cell in book["cells"]:
        if cell["cell_type"] == "code":
            exec("".join(cell["source"]), space)  # noqa: S102  the notebook this test just made
    assert space["result"].solution == result.solution
    assert result.summary in capsys.readouterr().out
