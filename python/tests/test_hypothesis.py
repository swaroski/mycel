import copy
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
solver = Solver.load("hypothesis-finder")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(BUILTIN / "hypothesis" / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def solve(folder, header, rows, **parameters):
    (folder / "t.csv").write_text(header + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows))
    return solver.solve(Problem(datasets={"observations": str(folder / "t.csv")}, parameters=parameters))


def test_penguins(example):
    problem, r = example
    found = {h["hypothesis"]: h for h in r.solution["hypotheses"]}
    assert r.status == "solved" and found["Where flipper_length_mm is higher, body_mass_g is higher"]["answer"] == "confirmed"
    # Gentoo penguins live on Biscoe only, and are the heavy ones.
    assert "species" in {e["column"] for e in found["body_mass_g is higher where island is Biscoe"]["explained_by"]}
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_changed_answers(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    first = lambda s: s["hypotheses"][0]  # noqa: E731
    assert failed(lambda s: None) == set()
    assert "strengths" in failed(lambda s: first(s).update(strength_tested=0.5))
    assert "chance" in failed(lambda s: first(s).update(p=0.4))
    assert "correction" in failed(lambda s: first(s).update(answer="not confirmed"))
    assert "halves" in failed(lambda s: s["held_back"].append(s["searched"][0]))
    assert "strengths" in failed(lambda s: next(h for h in s["hypotheses"] if h["explained_by"])["explained_by"][0].update(left=0.9))


def test_what_is_planted_is_found_and_units_stay_together(tmp_path):
    r = random.Random(3)
    rows = []
    for person in range(60):
        level = r.gauss(0, 1)
        for _ in range(3):
            dose = r.gauss(level, 0.3)
            rows.append((f"p{person}", round(dose, 3), round(-dose + r.gauss(0, 0.5), 3), r.choice(["left", "right"]), round(r.gauss(0, 1), 3), f"note {len(rows)}"))
    found = solve(tmp_path, "unit,dose,pain,hand,noise,note", rows)
    assert found.status == "solved" and [h["hypothesis"] for h in found.solution["hypotheses"] if h["answer"] == "confirmed"] == ["Where dose is higher, pain is lower"]
    person = lambda line: rows[line - 2][0]  # noqa: E731
    assert not {person(n) for n in found.solution["held_back"]} & {person(n) for n in found.solution["searched"]}
    assert any("note" in f.text for f in found.findings)
    only = solve(tmp_path, "unit,dose,pain,hand,noise,note", rows, outcome="noise")
    assert only.status == "solved" and only.metrics["pairs_searched"] == 3 and not only.metrics["confirmed"]


def test_it_asks_when_there_is_too_little(tmp_path):
    assert solve(tmp_path, "a,b", [(i, i) for i in range(20)]).status == "needs_input"
    assert solve(tmp_path, "a,b", [(i, i) for i in range(50)], outcome="c").status == "needs_input"
    assert solve(tmp_path, "a,b", [(f"x{i}", i) for i in range(50)]).status == "needs_input"
