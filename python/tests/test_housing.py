import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

FOLDER = BUILTIN / "housing"
solver = Solver.load(str(FOLDER))


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(FOLDER / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def town(folder, households, homes, *limits):
    (folder / "p.csv").write_text("household,bedrooms,income,points,needs,areas,since\n" + "\n".join(households), "utf-8")
    (folder / "h.csv").write_text("home,bedrooms,rent,features,area\n" + "\n".join(homes), "utf-8")
    return Problem(datasets={"households": str(folder / "p.csv"), "homes": str(folder / "h.csv")}, constraints=list(limits))


def test_example_houses_more_than_going_down_the_list(example):
    _, r = example
    assert r.status == "solved" and r.metrics["housed"] == 16 and r.baseline["housed"] == 14
    assert {x["reason"] for x in r.solution["left_out"]} == {"others need them more", "rent too high", "no home has it all"}


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    def swap(s):
        a, b = s["housed"][0], s["housed"][-1]
        a["home"], b["home"] = b["home"], a["home"]

    def evict(s):
        gone = s["housed"].pop(0)
        s["empty_homes"].append(gone["home"])
        s["left_out"].append({"household": gone["household"], "points": gone["points"], "homes_that_fit": 1, "reason": "others need them more", "least_rent_share": gone["rent_share"], "points_to_beat": 99.0})

    assert failed(lambda s: None) == set()
    assert "figures" in failed(swap)
    assert {"most need met", "reasons"} <= failed(evict)
    assert failed(lambda s: s["housed"][1].update(home=s["housed"][0]["home"])) == {"one home each"}
    assert "reasons" in failed(lambda s: s["left_out"][0].update(reason="no home of that size"))
    assert "reasons" in failed(lambda s: s["left_out"][0].update(least_rent_share=0.2))


def test_somebody_moves_so_that_both_are_housed(tmp_path):
    # A has more points and would take the cheap home, which is the only one that B can pay for.
    r = solver.solve(town(tmp_path, ["A,1,3000,50,,,", "B,1,1000,40,,,", "C,1,800,30,,,", "D,3,9000,10,,,"], ["cheap,1,300,,", "dear,1,800,,"], "rent_share <= 30%"))
    assert {x["household"]: x["home"] for x in r.solution["housed"]} == {"A": "dear", "B": "cheap"}
    left = {x["household"]: x for x in r.solution["left_out"]}
    assert left["C"]["reason"] == "rent too high" and left["C"]["least_rent_share"] == 0.375
    assert left["D"]["reason"] == "no home of that size"


def test_ties_go_to_the_longer_wait_and_are_told(tmp_path):
    rows = ["A,1,3000,50,,,2024-05-01", "B,1,3000,50,,,2023-05-01", "C,1,3000,50,,,2023-05-01"]
    r = solver.solve(town(tmp_path, rows, ["h,1,300,,"]))
    assert r.solution["housed"][0]["household"] == "B"
    assert any("C had the same points and date" in f.text for f in r.findings)


def test_small_lists_against_every_plan(tmp_path):
    rng = random.Random(5)
    for _ in range(40):
        people = [(f"P{i}", rng.randint(1, 3), rng.randint(8, 30) * 100, rng.randint(1, 20), rng.choice(["", "", "lift"]), rng.choice(["", "", "north"])) for i in range(6)]
        homes = [(f"H{i}", rng.randint(1, 3), rng.randint(3, 8) * 100, rng.choice(["", "lift"]), rng.choice(["north", "south"]) if i else "north") for i in range(4)]
        fits = lambda p, h: 0 <= h[1] - p[1] <= 1 and h[2] <= 0.35 * p[2] and (not p[4] or h[3]) and p[5] in ("", h[4])  # noqa: E731
        best = max(sum(p[3] for p, h in zip(who, homes) if p) for who in itertools.permutations([*people, None, None, None, None], 4) if all(p is None or fits(p, h) for p, h in zip(who, homes)))
        r = solver.solve(town(tmp_path, [",".join(map(str, p)) + "," for p in people], [",".join(map(str, h)) for h in homes], "rent_share <= 35%"))
        assert r.status == ("solved" if best else "infeasible")
        assert not best or r.metrics["points_met"] == best


def test_bad_input_is_explained(tmp_path):
    r = solver.solve(town(tmp_path, ["A,1,1000,5,,,"], ["h,1,400,,"], "rent_share <= 30%"))
    assert r.status == "infeasible" and "rent_share <= 40%" in r.summary
    r = solver.solve(town(tmp_path, ["A,1,1000,5,,west,", "A,1.5,1000,5,,,"], ["h,1,400,,north"]))
    assert r.status == "needs_input" and "west" in " ".join(r.questions) and "twice" in " ".join(r.questions)
    assert "line 2" in solver.solve(town(tmp_path, ["A,1,1000,5,,,soon"], ["h,1,400,,"])).questions[0]
