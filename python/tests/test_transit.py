import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

FOLDER = BUILTIN / "transit"
solver = Solver.load(str(FOLDER))


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(FOLDER / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def town(folder, lines, demand, buses, load=None, **parameters):
    (folder / "lines.csv").write_text("line,stop,minutes\n" + "".join(f"{a},{s},{m}\n" for a, stops in lines.items() for s, m in stops), "utf-8")
    (folder / "demand.csv").write_text("from,to,passengers\n" + "".join(f"{a},{b},{n}\n" for a, b, n in demand), "utf-8")
    limits = [f"buses <= {buses}"] + ([f"load <= {load}%"] if load else [])
    return Problem(datasets={"lines": str(folder / "lines.csv"), "demand": str(folder / "demand.csv")}, constraints=limits, parameters=parameters)


def test_example_is_solved_and_beats_adding_buses_by_load(example):
    _, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"]
    assert r.solution["totals"]["buses"] <= 26 and r.metrics["highest_load"] <= 0.9
    assert r.metrics["minutes_per_passenger"] < r.baseline["minutes_per_passenger"]


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert failed(lambda s: s["lines"][0].update(per_hour=15)) >= {"trips", "buses and room"}
    assert "buses and room" in failed(lambda s: s["lines"][1].update(per_hour=4))
    assert "figures" in failed(lambda s: s["lines"][2].update(riders=1))
    assert "trips" in failed(lambda s: s["trips"][0].update(minutes=1))
    assert "trips" in failed(lambda s: s["trips"].pop())
    assert "figures" in failed(lambda s: s["totals"].update(not_carried=0))


def test_two_lines_by_hand(tmp_path):
    # Each line takes 10 minutes and turns at once, so a bus makes 3 round trips an hour. With 2 buses, both run 3 an hour.
    lines = {"X": [("A", ""), ("B", 10)], "Y": [("B", ""), ("C", 10)]}
    r = solver.solve(town(tmp_path, lines, [("A", "B", 10), ("A", "C", 20)], 2, layover=0, change=5, frequencies=[1, 2, 3, 6]))
    assert r.status == "solved" and [x["per_hour"] for x in r.solution["lines"]] == [3, 3]
    # A to B: 10 waiting and 10 riding. A to C: twice that, and 5 for the change.
    assert [t["minutes"] for t in r.solution["trips"]] == [20, 45]
    assert r.solution["totals"]["passenger_minutes"] == 10 * 20 + 20 * 45 and r.solution["totals"]["changing"] == 20


def test_small_towns_against_every_plan(tmp_path):
    rng, rates, compared = random.Random(3), [1, 2, 4, 6], 0
    for _ in range(12):
        stops = "ABCDEFG"
        lines = {n: [(s, "" if i == 0 else rng.randint(3, 12)) for i, s in enumerate(rng.sample(stops, 4))] for n in "XYZ"}
        served = sorted({s for line in lines.values() for s, _ in line})
        demand = [(a, b, rng.randint(5, 60)) for a in served for b in served if a != b and rng.random() < 0.5]
        problem = town(tmp_path, lines, demand, buses := rng.randint(5, 11), 100, frequencies=rates, capacity=60)
        r = solver.solve(problem)
        best = None
        for plan in itertools.product(rates, repeat=3):
            total, load, need = 0.0, {}, 0
            for f, line in zip(plan, lines.values()):
                need += -(-(f * (2 * sum(m or 0 for _, m in line) + 10)) // 60)
            for a, b, n in demand:
                ways = []
                for (x, u), f in zip(lines.items(), plan):
                    at = {s: sum(m or 0 for _, m in u[: i + 1]) for i, (s, _) in enumerate(u)}
                    if a not in at:
                        continue
                    if b in at:
                        ways.append((30 / f + abs(at[a] - at[b]), [(x, at[a], at[b])]))
                        continue
                    for (y, v), g in zip(lines.items(), plan):
                        on = {s: sum(m or 0 for _, m in v[: i + 1]) for i, (s, _) in enumerate(v)}
                        if y != x and b in on:
                            ways += [(30 / f + 30 / g + 5 + abs(at[a] - at[s]) + abs(on[s] - on[b]), [(x, at[a], at[s]), (y, on[s], on[b])]) for s in at if s in on]
                spent, legs = min(ways, default=(99, []), key=lambda w: w[0])
                total += n * min(spent, 60)
                for x, p, q in legs if spent <= 60 else []:
                    for m in range(min(p, q), max(p, q)):
                        load[x, q > p, m] = load.get((x, q > p, m), 0) + n
            fits = need <= buses and all(n <= 60 * plan["XYZ".index(x)] for (x, _, _), n in load.items())
            if fits and (best is None or total < best):
                best = total
        if r.status == "solved":
            compared += 1
            # Ways that take equally long may load the lines differently, so the plan may only be missed upward by a tie.
            assert best is not None and r.solution["totals"]["passenger_minutes"] == pytest.approx(best, abs=0.01)
        else:
            assert r.status == "infeasible" and best is None
    assert compared >= 5


def test_a_fleet_that_is_too_small_and_bad_rows(tmp_path):
    lines = {"X": [("A", ""), ("B", 25)], "Y": [("B", ""), ("C", 25)]}
    r = solver.solve(town(tmp_path, lines, [("A", "B", 10)], 1))
    assert r.status == "infeasible" and "Allow 2" in r.summary
    r = solver.solve(town(tmp_path, lines, [("A", "B", 400)], 2, capacity=50))
    assert r.status == "infeasible" and "buses it can be done" in r.summary
    r = solver.solve(town(tmp_path, lines, [("A", "Q", 10)], 5))
    assert r.status == "needs_input" and "demand line 2" in r.questions[0]
    r = solver.solve(town(tmp_path, {"X": [("A", ""), ("B", "")]}, [("A", "B", 10)], 5))
    assert "lines line 3" in r.questions[0]
    r = solver.solve(town(tmp_path, {"X": [("A", ""), ("B", 5)]}, [("A", "B", 10)], 5).model_copy(update={"constraints": []}))
    assert "buses" in r.questions[0]
