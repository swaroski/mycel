"""A model fitted to readings, and noticing when it no longer fits."""

from __future__ import annotations

import copy
import csv
import importlib
import math

import numpy as np
import pytest

from mycel.core import Problem, Solver
from mycel.skills import formulas

SOLVER = Solver.load("digital-twin")
EXAMPLE = SOLVER.folder / "example" / "problem.yaml"
CHECK = importlib.import_module(type(SOLVER).__module__.rsplit(".", 1)[0] + ".check")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, SOLVER.solve(problem)


def files(folder, rows, rate="-k * y", constants=(("k", "", 0.01, 2), ("y0", "", 1, 50))):
    def write(name, head, rows):
        with open(folder / f"{name}.csv", "w", newline="") as f:
            csv.writer(f).writerows([head, *rows])
        return str(folder / f"{name}.csv")

    return {"equations": write("equations", ["quantity", "start", "rate"], [("y", "y0", rate)]), "constants": write("constants", ["constant", "value", "low", "high"], constants), "readings": write("readings", ["time", "y"], rows)}


def test_the_example_finds_the_constants_it_was_drawn_with(example):
    _, r = example
    assert r.status == "solved", r.summary
    found = {c["constant"]: c for c in r.solution["constants"]}
    for name, true in {"leak": 22, "store": 6, "slow": 30, "cooling": 2.6, "goods_at_start": 11}.items():
        assert found[name]["low"] < true < found[name]["high"], name
    assert r.metrics["drift"] == 0 and [a["quantity"] for a in r.solution["alarms"]] == ["goods"]


def test_a_change_in_the_real_thing_is_noticed_and_a_plain_one_is_not(tmp_path):
    noise = np.random.default_rng(1).normal(0, 0.05, 40)
    course = [(t, 20 * math.exp(-0.05 * t) + noise[t]) for t in range(40)]
    r = SOLVER.solve(Problem(datasets=files(tmp_path, course)))
    assert r.status == "solved" and r.metrics["drift"] == 0 and r.solution["constants"][0]["value"] == pytest.approx(0.05, abs=0.001)
    warm = [(t, y + max(0, t - 30) * 0.5) for t, y in course]
    r = SOLVER.solve(Problem(datasets=files(tmp_path, warm)))
    assert r.metrics["drift"] == 1 and "no longer behaves" in r.summary


def test_what_the_readings_cannot_tell_is_said(tmp_path):
    course = [(t, 20 * math.exp(-0.05 * t) + 0.01 * (-1) ** t) for t in range(40)]
    # Only the product of a and b shows in the readings.
    r = SOLVER.solve(Problem(datasets=files(tmp_path, course, "-a * b * y", [("a", "", 0.1, 1), ("b", "", 0.05, 0.5), ("y0", 20, "", "")])))
    assert r.status == "solved", r.verification
    assert [c["settled"] for c in r.solution["constants"]] == [False, False, True]
    assert "do not settle a" in " ".join(f.text for f in r.findings)


@pytest.mark.parametrize("rate, said", [("-k * z", "uses z"), ("k.__class__", "not allowed"), ("open(k)", "open")])
def test_a_formula_that_is_not_one_is_refused(tmp_path, rate, said):
    r = SOLVER.solve(Problem(datasets=files(tmp_path, [(t, 20 - t / 2) for t in range(20)], rate)))
    assert r.status == "needs_input" and said in r.questions[0]


def test_two_readers_agree_on_formulas():
    known = {"a": 2.0, "b": 3.0, "c": -1.5}
    for text in ("-a^2", "a^b^2", "2^-a", "a - b - c", "a / b / 2", "-a * -b", "a + b < 6", "when(a > b, 1, c)", "min(a, b, c) * max(a, 5)", "1.5e2 * sin(pi * a) + e", "(a + b) * (c - 1)", "atan2(a, b) ** 2", "abs(c) + sqrt(a)"):
        assert CHECK.Formula(text)(known) == pytest.approx(float(formulas.read(text, set(known))[0](known)), rel=1e-12), text


def spoil_forecast(s):
    s["forecast"][-1]["value"] += 0.05


def spoil_constant(s):
    c = next(c for c in s["constants"] if c["constant"] == "slow")
    c.update(value=c["value"] * 1.02, low=c["low"] * 1.02, high=c["high"] * 1.02)


def spoil_range(s):
    for r in s["forecast"]:
        r["low"], r["high"] = (r["value"] + r["low"]) / 2, (r["value"] + r["high"]) / 2


@pytest.mark.parametrize("spoil, noticed", [
    (spoil_forecast, "follows_the_equations"), (spoil_constant, "ranges"), (spoil_range, "ranges"),
    (lambda s: s["test"].update(error=0.1), "test_on_the_last_quarter"), (lambda s: s["alarms"].clear(), "alarms"),
])
def test_a_spoiled_answer_is_caught(example, spoil, noticed):
    problem, r = example
    solution = copy.deepcopy(r.solution)
    spoil(solution)
    failed = [c.name for c in SOLVER.check(problem, SOLVER.Params(), solution) if not c.passed]
    assert noticed in failed
