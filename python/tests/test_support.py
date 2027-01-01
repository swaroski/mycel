import copy
import itertools
import random
from statistics import NormalDist

import pytest
from scipy.optimize import linprog

from mycel import Problem, Solver
from mycel.core import BUILTIN

FOLDER = BUILTIN / "support"
solver = Solver.load(str(FOLDER))


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(FOLDER / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def fund(folder, programmes, places, *limits, **parameters):
    (folder / "w.csv").write_text("programme,effect,low,high,cost,setup,eligible\n" + "\n".join(programmes), "utf-8")
    (folder / "p.csv").write_text("place,people,income,without\n" + "\n".join(places), "utf-8")
    return Problem(datasets={"programmes": str(folder / "w.csv"), "places": str(folder / "p.csv")}, constraints=list(limits), parameters=parameters)


def test_example_gives_more_than_going_down_the_list(example):
    _, r = example
    assert r.status == "solved" and r.metrics["gap"] < 0.002
    assert r.metrics["benefit"] > 1.2 * r.baseline["benefit"]
    assert {x["place"] for x in r.solution["choices"]} == {"Arrow Hills", "East Fen"}  # the two poorest


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "limits" in failed(lambda s: s["choices"][0].update(people=1500))
    assert "figures" in failed(lambda s: s["choices"][0].update(people=500))
    assert "other plans" in failed(lambda s: s["alternatives"][0]["people"][0].update(people=100_000))
    assert {"figures", "chances"} <= failed(lambda s: s["totals"].update(chance_nearly_best=0.95))
    assert "figures" in failed(lambda s: s["programmes"][3].update(chance_in_best_plan=0.9))
    assert "near the most possible" in failed(lambda s: s["choices"].pop(1))


def test_weight_and_chance_by_hand(tmp_path):
    # The poor place has half the mean income, so a gain counts twice there. Either programme serves its 100 people.
    # B is within 10% of the best unless A is ahead, and A is ahead with the chance of a normal difference.
    work = ["A,100,60.8,139.2,10,,", "B,120,80.8,159.2,10,,"]
    r = solver.solve(fund(tmp_path, work, ["poor,100,100,", "rich,100,300,"], "budget <= 1000", poverty_weight=1, place_variation=0))
    row = r.solution["choices"][0]
    assert (row["programme"], row["place"], row["people"], row["weight"], row["benefit"]) == ("B", "poor", 100, 2, 24000)
    # B falls short by more than 10% when 0.9 A - B > 0, which has mean -30 and variance (0.81 + 1) * 20 * 20.
    assert r.metrics["chance_nearly_best"] == pytest.approx(NormalDist().cdf(30 / (1.81 * 400) ** 0.5), abs=0.03)
    ahead = next(w for w in r.solution["programmes"] if w["programme"] == "A")["chance_in_best_plan"]
    assert ahead == pytest.approx(NormalDist().cdf(-20 / 800**0.5), abs=0.03)


def test_small_funds_against_every_set_of_programmes(tmp_path):
    rng = random.Random(4)
    for _ in range(12):
        work = [(rng.randint(20, 90), rng.randint(5, 40), rng.randint(0, 6) * 200, rng.choice([0.5, 1])) for _ in range(3)]
        places = [(rng.randint(50, 200), rng.randint(200, 900)) for _ in range(2)]
        budget = rng.randint(2000, 6000)
        mean = sum(n * i for n, i in places) / sum(n for n, _ in places)
        best, cells = 0.0, list(itertools.product(range(3), range(2)))
        for size in range(1, 7):
            for on in itertools.combinations(cells, size):
                left = budget - sum(work[w][2] for w, _ in on)
                if left < 0:
                    continue
                lp = linprog(
                    [-work[w][0] * (mean / places[p][1]) ** 1.5 for w, p in on],
                    A_ub=[[work[w][1] for w, _ in on], *([float(p == q) for _, p in on] for q in range(2))],
                    b_ub=[left, places[0][0], places[1][0]],
                    bounds=[(0, int(places[p][0] * work[w][3])) for w, p in on],
                )
                best = max(best, -lp.fun)
        rows = [f"W{i},{e},{e - 5},{e + 5},{c},{s},{share}" for i, (e, c, s, share) in enumerate(work)]
        r = solver.solve(fund(tmp_path, rows, [f"P{i},{n},{m}," for i, (n, m) in enumerate(places)], f"budget <= {budget}"))
        worth = max(e * (mean / m) ** 1.5 for e, *_ in work for _, m in places)
        assert r.status == "solved" and best - 4 * worth <= r.metrics["benefit"] <= best + 0.01  # parts of people are rounded down


def test_limits_that_cannot_hold_and_bad_input(tmp_path):
    work, places = ["A,100,60,140,10,500,", "B,50,40,60,4,,"], ["here,100,300,", "there,100,400,B"]
    r = solver.solve(fund(tmp_path, work, places, "budget <= 1000", "people_reached >= 150"))
    assert r.status == "infeasible" and "at least 1,400" in r.summary  # 100 by B for 400, and 50 by A for 1,000
    assert solver.solve(fund(tmp_path, work, places, "budget <= 1400", "people_reached >= 150")).status == "solved"
    assert "not that many" in solver.solve(fund(tmp_path, work, places, "budget <= 1000", "people_reached >= 900")).summary
    assert "first person" in solver.solve(fund(tmp_path, work, places, "budget <= 3")).summary
    assert "budget" in solver.solve(fund(tmp_path, work, places)).questions[0]
    assert "programmes line 2" in solver.solve(fund(tmp_path, ["A,100,120,140,10,,"], places, "budget <= 9")).questions[0]
    assert "places line 2" in solver.solve(fund(tmp_path, ["A,100,60,140,10,,"], ["here,100,0,"], "budget <= 99")).questions[0]


def test_a_grid_that_would_fill_the_memory_is_refused(tmp_path):
    names = [f"p{i}" for i in range(50)]
    (tmp_path / "programmes.csv").write_text("programme,effect,low,high,cost\n" + "".join(f"{n},5,4,6,1\n" for n in names))
    (tmp_path / "places.csv").write_text("place,people,income,without\n" + "".join(f"in {n},10,100,{';'.join(m for m in names if m != n)}\n" for n in names))
    r = Solver.load("poverty-intervention").solve(Problem(datasets={k: str(tmp_path / f"{k}.csv") for k in ("programmes", "places")}, constraints=["budget <= 100"]))
    assert r.status != "solved" and "too many for one plan" in r.model_dump_json()
