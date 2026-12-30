"""Challenges: hidden problems, a judge, and entries that cannot pass by their own word."""

from __future__ import annotations

import json

import pytest

from mycel import challenge
from mycel.core import NeedsInput, Problem, Solver
from mycel.scenarios import anonymous, table

MANIFEST = """name: {name}
version: 0.1.0
mycel: ">=0.1.0"
summary: Opens sites.
entry: solver:Entry
problem_types: [toy]
objective: Open sites
datasets: {{places: {{description: Places., columns: [place]}}, sites: {{description: Sites., columns: [site]}}}}
constraints: {{budget: The most., sites: How many.}}
verification: [None]
metrics: [average_distance]
agent_brief: Only for tests.
limitations: [Nothing useful]
"""
CODE = """import csv
from mycel import Candidate, Check, Solver

class Entry(Solver):
    def prepare(self, problem, params):
        with open(problem.datasets["sites"]) as f:
            return sorted(csv.DictReader(f), key=lambda r: float(r["cost"])), problem.limit("budget").value
    def baseline(self, data):
        return Candidate(name="none", solution={}, metrics={"average_distance": 1e9})
    def propose(self, data, attempt, failed, seconds):
        rows, left, open_ = *data, []
        for r in rows:
            if PICK:
                open_.append({"site": r["site"]})
                left -= float(r["cost"])
        # It claims to be perfect, whatever it opened.
        return [Candidate(name="claim", solution={"open": open_}, metrics={"average_distance": 0.0})]
    def check(self, problem, params, solution):
        return [Check(name="trust_me", kind="constraint", passed=True, detail="fine")]
    def describe(self, data, best, baseline):
        return "Done.", []
"""


def entrant(folder, name: str, pick: str) -> Solver:
    (folder / name).mkdir()
    (folder / name / "solver.yaml").write_text(MANIFEST.format(name=name), "utf-8")
    (folder / name / "solver.py").write_text(CODE.replace("PICK", pick), "utf-8")
    return Solver.load(str(folder / name))


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    folder = tmp_path_factory.mktemp("challenge") / "clinics"
    judge = Solver.load("site-planner")
    problem = Problem.from_file(judge.folder / "example" / "problem.yaml")
    return folder, challenge.create(folder, "Clinics", judge, "average_distance", "lower", problem, [], secret=5, seconds=5, hide_names=True)


def test_only_the_judge_decides(made, tmp_path):
    folder, c = made
    assert c.names.startswith("Names are made up in places.group, places.place")
    assert len(c.reference) == len(set(c.reference)) == challenge.HIDDEN
    greedy, cheat = entrant(tmp_path, "cheapest-first", 'float(r["cost"]) <= left'), entrant(tmp_path, "opens-everything", "True")
    for solver in (cheat, greedy):
        challenge.keep(folder, challenge.enter(folder, solver))
    first, last = challenge.board(folder)
    assert (first["solver"], first["passed"], first["repeatable"]) == ("cheapest-first", 5, True)
    assert first["behind"] > 0.01, "a crude rule is behind the judge's own answer"
    assert (last["solver"], last["passed"], last["behind"]) == ("opens-everything", 0, None)
    assert "breaks limits" in last["failures"][0] and str(folder) not in json.dumps([first, last])
    # Entering again replaces the earlier entry.
    challenge.keep(folder, challenge.enter(folder, greedy))
    assert len(challenge.board(folder)) == 2


def test_what_cannot_be_a_challenge_is_refused(made, tmp_path):
    folder, _ = made
    judge = Solver.load("site-planner")
    problem = Problem.from_file(judge.folder / "example" / "problem.yaml")
    for solver, goal, into in ((Solver.load("effect-finder"), "effect", tmp_path / "a"), (judge, "beauty", tmp_path / "b"), (judge, "average_distance", folder)):
        with pytest.raises(NeedsInput):
            challenge.create(into, "x", solver, goal, "lower", problem, [], 1, 5)
    with pytest.raises(NeedsInput):
        challenge.load(tmp_path)


def test_names_are_made_up_only_where_they_mean_nothing(tmp_path):
    for name, plain, stays in (("site-planner", "places.place", "open"), ("workforce-scheduler", "staff.name", "unavailable"), ("vehicle-router", "stops.stop", "depot")):
        judge = Solver.load(name)
        problem = Problem.from_file(judge.folder / "example" / "problem.yaml")
        told, hidden, kept = anonymous(judge, problem, tmp_path / name, 6)
        assert plain in hidden and stays in " ".join(kept), (hidden, kept)
        role, head = plain.split(".")
        old, new = ({r[head] for r in table(p.datasets[role])[1]} for p in (problem, told))
        assert len(old) == len(new) and old & new <= {"depot"}
        everything = " ".join(open(p).read() for p in told.datasets.values()) + told.objective + json.dumps(told.parameters)
        assert not [n for n in old - {"depot"} if n in everything]
