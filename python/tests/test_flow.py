import copy
import json

import pytest

from mycel import Problem, Solver
from mycel.cli import main
from mycel.core import BUILTIN, listing, replay, reverify
from mycel.flow import define, joined, manifest, save

INVOICES = "invoice_id,vendor,total,date\nA-1,Acme Ltd,100.00,2025-03-01\nA-2,Acme Ltd,250.00,2025-03-02\n"
PAYMENTS = "payment_id,payee,amount,date,reference\nP-1,Acme  Ltd ,100.00,2025-03-05,A-1\nP-2,Acme Ltd,250.00,2025-03-06,A-2\nP-3,Acme Ltd,250.00,2025-03-07,A-2\n"
FLOW = {
    "name": "tidy-audit", "summary": "Cleans the payments, then audits them.",
    "steps": [
        {"name": "tidy", "solver": "data-quality", "datasets": {"table": "bank"}},
        {"name": "audit", "solver": "document-audit", "datasets": {"invoices": "invoices", "payments": "tidy.cleaned"}},
    ],
}


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCEL_SOLVERS", str(tmp_path / "flows"))
    save(FLOW, tmp_path / "flows")
    (tmp_path / "i.csv").write_text(INVOICES)
    (tmp_path / "p.csv").write_text(PAYMENTS)
    return Problem(datasets={"invoices": str(tmp_path / "i.csv"), "bank": str(tmp_path / "p.csv")})


def test_a_flow_is_a_solver_that_runs_checks_and_repeats(saved, tmp_path):
    assert next(s for s in listing() if s["name"] == "tidy-audit")["datasets"].keys() == {"bank", "invoices"}
    flow = Solver.load("tidy-audit")
    r = flow.solve(saved)
    assert r.status == "solved", r.summary
    r.save(tmp_path / "run")
    assert [s["name"] for s in r.solution["steps"]] == ["tidy", "audit"]
    assert any(f["type"] == "possible_duplicate_payment" for f in r.solution["steps"][1]["solution"]["findings"])
    assert {c.name.split(":")[0] for c in r.verification} == {"steps", "tidy", "audit"}
    assert all(c.passed is not False for c in reverify(tmp_path / "run")) and all(c.passed for c in replay(tmp_path / "run"))

    # A changed first step is caught by its own check, and by the second, which is checked on what the first one says.
    changed = copy.deepcopy(r.solution)
    changed["steps"][0]["solution"]["cleaned"][0]["amount"] = "999.00"
    failed = {c.name.split(":")[0] for c in flow.check(saved, flow.params(saved), changed) if c.passed is False}
    assert "audit" in failed
    assert [c.name for c in flow.check(saved, flow.params(saved), {"steps": r.solution["steps"][:1]}) if c.passed is False] == ["steps"]


def test_a_question_from_a_step_names_the_step(saved, tmp_path):
    (tmp_path / "p.csv").write_text(PAYMENTS.replace("payee", "to_whom"))
    r = Solver.load("tidy-audit").solve(saved)
    assert r.status == "needs_input" and r.questions[0].startswith("audit: ")


def test_columns_can_be_matched_and_limits_changed(tmp_path, monkeypatch):
    pytest.importorskip("scipy")
    raw = {"name": "tidy-place", "summary": "x", "steps": [
        {"name": "tidy", "solver": "data-quality", "datasets": {"table": "towns"}},
        {"name": "place", "solver": "site-planner", "datasets": {"places": "tidy.cleaned", "sites": "sites"}, "columns": {"places": {"place": "town", "people": "heads"}}, "constraints": ["sites <= 1"]},
    ]}
    monkeypatch.setenv("MYCEL_SOLVERS", str(tmp_path / "flows"))
    save(raw, tmp_path / "flows")
    (tmp_path / "t.csv").write_text("town,heads,x,y\n" + "".join(f"t{i},{i + 1},{i},0\n" for i in range(8)))
    (tmp_path / "s.csv").write_text("site,x,y\nleft,0,0\nright,7,0\n")
    files = {"towns": str(tmp_path / "t.csv"), "sites": str(tmp_path / "s.csv")}
    flow = Solver.load("tidy-place")
    opened = lambda *limits: [s["site"] for s in flow.solve(Problem(datasets=files, constraints=list(limits))).solution["steps"][1]["solution"]["open"]]  # noqa: E731
    assert opened() == ["right"] and sorted(opened("place_sites <= 2")) == ["left", "right"]


def with_step(**change):
    raw = copy.deepcopy(FLOW)
    raw["steps"][1].update(change)
    return raw


@pytest.mark.parametrize("raw, words", [
    ({**FLOW, "name": "../up"}, "name"),
    ({**FLOW, "name": "document-audit"}, "another solver"),
    ({**FLOW, "steps": []}, "at least 1"),
    ({**FLOW, "entry": "solver:X"}, "entry"),
    (with_step(name="tidy"), "same name"),
    (with_step(solver="nothing"), "no solver called"),
    (with_step(datasets={"invoices": "invoices"}), "payments comes from"),
    (with_step(datasets={"invoices": "invoices", "payments": "later.cleaned"}), "no step before it"),
    (with_step(datasets={"invoices": "../x", "payments": "bank"}), "no step before it"),
    (with_step(datasets={"invoices": "a/b", "payments": "bank"}), "small letters"),
    (with_step(datasets={"invoices": "invoices", "payments": "bank", "maps": "x"}), "no use for"),
    (with_step(constraints=["speed <= 3"]), "no constraint called"),
    (with_step(parameters={"speed": 3}), "speed"),
    (with_step(columns={"documents": {"a": "b"}}), "does not take"),
])
def test_a_flow_that_could_not_run_is_refused(raw, words, tmp_path):
    with pytest.raises(ValueError, match=words):
        save(raw, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_flow_cannot_contain_a_flow(saved):
    with pytest.raises(ValueError, match="cannot be a step"):
        manifest(define({"name": "again", "summary": "x", "steps": [{"name": "a", "solver": "tidy-audit", "datasets": {}}]}))


def test_the_command_saves_one_and_explains_a_bad_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MYCEL_SOLVERS", str(tmp_path / "flows"))
    (tmp_path / "f.json").write_text(json.dumps(FLOW))
    assert main(["flow", str(tmp_path / "f.json"), "--to", str(tmp_path / "flows")]) == 0 and main(["inspect", "tidy-audit"]) == 0
    (tmp_path / "f.json").write_text("[1]")
    assert main(["flow", str(tmp_path / "f.json")]) == 1 and "does not describe a flow" in capsys.readouterr().err


def test_a_flow_that_lost_a_solver_does_not_hide_the_others(saved, tmp_path):
    path = tmp_path / "flows" / "tidy-audit" / "solver.yaml"
    path.write_text(path.read_text().replace("document-audit", "gone-solver"))
    row = next(s for s in listing() if s["name"] == "tidy-audit")
    assert "gone-solver" in row["missing"] and Solver.load("site-planner") and main(["list"]) == 0
    with pytest.raises((LookupError, ValueError)):
        Solver.load("tidy-audit")


def test_a_missing_file_is_made_by_another_solver(tmp_path, monkeypatch, capsys):
    """`solve auto` with papers for a solver that pools studies: only literature-finder can make those."""
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "added" / "pooler"
    folder.mkdir(parents=True)
    (folder / "solver.yaml").write_text(json.dumps({
        "name": "pooler", "version": "1.0.0", "mycel": ">=0.1.0", "summary": "Averages studies.", "entry": "solver:Pooler", "problem_types": ["pooling"], "keywords": ["pool", "average", "studies"],
        "objective": "Average", "datasets": {"studies": {"description": "Studies", "columns": ["study", "difference", "standard_error"]}}, "constraints": {"studies": "How many at least, `>=`."},
        "verification": ["the mean again"], "metrics": ["mean"], "agent_brief": "-", "limitations": [],
    }))
    (folder / "solver.py").write_text("""import csv
from mycel import Candidate, Check, Solver
class Pooler(Solver):
    def prepare(self, problem, params):
        with open(problem.datasets["studies"]) as f:
            return [float(r["difference"]) for r in csv.DictReader(f)]
    def baseline(self, data):
        return Candidate(name="the first", solution={"mean": data[0]})
    def propose(self, data, attempt, failed, seconds):
        return [] if attempt else [Candidate(name="mean", solution={"mean": sum(data) / len(data), "n": len(data)})]
    def check(self, problem, params, solution):
        data = self.prepare(problem, params)
        return [Check(name="mean", kind="independent", passed=abs(sum(data) / len(data) - solution["mean"]) < 1e-9, detail="added again")]
    def describe(self, data, best, baseline):
        return f"{best.solution['n']} studies", []
""")
    monkeypatch.setenv("MYCEL_SOLVERS", str(tmp_path / "added"))
    papers = next((BUILTIN / "literature" / "example").glob("papers.*"))
    ask = ["solve", "auto", "--objective", "pool the average of studies", "--dataset", f"papers={papers}", "--constraint", "studies >= 2", "--out", "none"]
    assert main(ask) == 0
    said = capsys.readouterr()
    assert "Joined literature-finder and pooler" in said.err and "3 studies" in said.out
    # A limit neither of them knows is never dropped to make the join work.
    assert joined(Problem(datasets={"papers": str(papers)}, constraints=["colour >= 1"], objective="average studies")) is None
    # Nor is anything joined for a solver that has its files.
    assert joined(Problem(datasets={"studies": "x.csv", "papers": str(papers)}, objective="average studies")) is None
