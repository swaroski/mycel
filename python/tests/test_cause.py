"""The effect of a treatment without a drawn lot."""

from __future__ import annotations

import copy
import csv

import numpy as np
import pytest

from mycel.core import Problem, Solver

SOLVER = Solver.load("effect-finder")
EXAMPLE = SOLVER.folder / "example" / "problem.yaml"


def write(path, head, rows):
    with open(path, "w", newline="") as f:
        csv.writer(f).writerows([head, *rows])
    return str(path)


def test_the_example_turns_the_plain_comparison_round():
    r = SOLVER.solve(Problem.from_file(EXAMPLE))
    # The data were drawn with an effect of -430.
    assert r.status == "solved" and r.metrics["low"] < -430 < r.metrics["high"] < 0 < r.metrics["plain_difference"]


def test_one_yes_or_no_column_is_the_share_of_each_kind(tmp_path):
    # With one column of two kinds, balancing is comparing within each kind and weighing by the treated.
    rows = [(1, 1, 10 + i % 2) for i in range(12)] + [(1, 0, 4 + i % 2) for i in range(4)] + [(0, 1, 7 + i % 3) for i in range(6)] + [(0, 0, 1 + i % 3) for i in range(30)]
    r = SOLVER.solve(Problem(datasets={"records": write(tmp_path / "r.csv", ["treated", "young", "outcome"], rows)}))
    assert r.status == "solved", r.summary
    assert r.metrics["effect"] == pytest.approx((12 * (10.5 - 8) + 4 * (4.5 - 2)) / 16, abs=1e-8)


def test_a_change_is_measured_against_the_change_elsewhere(tmp_path):
    level, noise = {"A": 5, "B": 9, "C": 7, "D": 1, "E": 3, "F": 2}, [0.1, -0.1, 0.05, -0.05, 0.1, -0.1]
    rows = [(u, f"2027-0{q}-01", int(u in "ABC" and q > 3), base + q * 2 + (4 if u in "ABC" and q > 3 else 0) + noise[(i + q) % 6]) for i, (u, base) in enumerate(level.items()) for q in range(1, 6)]
    path = tmp_path / "p.csv"
    r = SOLVER.solve(Problem(datasets={"panel": write(path, ["unit", "period", "treated", "outcome"], rows)}))
    assert r.status == "solved" and r.metrics["effect"] == pytest.approx(4, abs=0.2), r.summary
    late = [(u, q, 1 if u == "B" and q == "2027-03-01" else t, y) for u, q, t, y in rows]
    assert SOLVER.solve(Problem(datasets={"panel": write(path, ["unit", "period", "treated", "outcome"], late)})).status == "needs_input"


def test_groups_that_do_not_overlap_are_refused(tmp_path):
    rows = [(1, 60 + i, 5) for i in range(20)] + [(0, 20 + i, 3) for i in range(20)]
    r = SOLVER.solve(Problem(datasets={"records": write(tmp_path / "r.csv", ["treated", "age", "outcome"], rows)}))
    assert r.status == "needs_input" and "hardly overlap" in r.questions[0] and "age" in r.questions[0]


@pytest.mark.parametrize("spoil, noticed", [
    (lambda s: s["effects"][0].update(effect=s["effects"][0]["effect"] * 1.01), "effect"),
    (lambda s: s.update(weights=np.roll(s["weights"], 1).tolist()), "balance"),
    (lambda s: s["effects"].pop(), "leaning"),
    (lambda s: s.update(hidden_cause_needed=0.9), "numbers_beside"),
])
def test_a_spoiled_answer_is_caught(spoil, noticed):
    problem = Problem.from_file(EXAMPLE)
    solution = copy.deepcopy(SOLVER.solve(problem).solution)
    spoil(solution)
    assert noticed in [c.name for c in SOLVER.check(problem, SOLVER.params(problem), solution) if not c.passed]
