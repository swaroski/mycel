import copy
import itertools
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
FOLDER = str(BUILTIN / "rescue")
EXAMPLE = f"{FOLDER}/example/problem.yaml"
solver = Solver.load(FOLDER)


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem, time_limit=120)


def ask(folder, donations, charities, vans, constraints=(), **parameters):
    (folder / "d.csv").write_text("donation,kg,ready,spoils,x,y\n" + "".join(",".join(map(str, r)) + "\n" for r in donations))
    (folder / "c.csv").write_text("charity,people,opens,closes,room,x,y\n" + "".join(",".join(map(str, r)) + "\n" for r in charities))
    (folder / "v.csv").write_text("van,room,starts,ends,x,y\n" + "".join(",".join(map(str, r)) + "\n" for r in vans))
    files = {"donations": str(folder / "d.csv"), "charities": str(folder / "c.csv"), "vans": str(folder / "v.csv")}
    return solver.solve(Problem(datasets=files, constraints=list(constraints), parameters=parameters), time_limit=120)


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and all(c.passed for c in r.verification)
    assert r.metrics["wasted_kg"] < r.baseline["wasted_kg"] and r.metrics["lowest_share"] >= 0.5
    assert solver.solve(problem, time_limit=120).solution == r.solution


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "stops" in failed(lambda s: s["stops"][1].update(arrive="09:01"))
    assert "rounds" in failed(lambda s: s["stops"].pop())
    assert "rounds" in failed(lambda s: s["stops"].reverse())
    assert "totals" in failed(lambda s: s["charities"][0].update(kg=1.0))
    assert "totals" in failed(lambda s: s["wasted"].pop())


def test_it_finds_the_best_of_every_choice(tmp_path):
    clock = lambda m: f"{m // 60:02d}:{m % 60:02d}"  # noqa: E731
    luck, stop, wasted = random.Random(5), 5, 0
    for _ in range(8):
        food = []
        for i in range(4):
            ready = luck.randrange(540, 600)
            food.append((f"d{i}", luck.randint(10, 40), ready, ready + luck.randrange(40, 100), luck.randint(0, 9), luck.randint(0, 9)))
        homes = [("a", 30, 540, 660, 70, 2, 2), ("b", 50, 570, 690, "", 7, 6)]
        van, spots = (60, 540, 660, 5, 5), {**{f[0]: f[4:] for f in food}, "a": (2, 2), "b": (7, 6), "v": (5, 5)}
        way = {(p, q): -int(-(((spots[p][0] - spots[q][0]) ** 2 + (spots[p][1] - spots[q][1]) ** 2) ** 0.5) * 2 // 1) for p in spots for q in spots}
        best = sum(f[1] for f in food)
        for n in range(1, 5):
            for picked in itertools.combinations(food, n):
                for order in set(itertools.permutations([f[0] for f in picked] * 2)):
                    for where in itertools.product("ab", repeat=n):
                        goes, row = dict(zip([f[0] for f in picked], where)), {f[0]: f for f in picked}
                        at, free, come, load, seen, minutes, got = "v", 540, 540, 0, set(), 0, {"a": 0, "b": 0}
                        for d in order:
                            to = goes[d] if d in seen else d
                            if to != at:
                                come = max(free + way[at, to], 540 if to == "a" else 570 if to == "b" else row[d][2])
                                minutes, free, at = minutes + way[at, to], come + stop, to
                            load += -row[d][1] if d in seen else row[d][1]
                            if come > min(row[d][3], {"a": 660, "b": 690}.get(to, 9999)) or load > 60:
                                break
                            if d in seen:
                                got[to] += row[d][1]
                            seen.add(d)
                        else:
                            if free + way[at, "v"] <= 660 and got["a"] <= 70:
                                saved = sum(got.values())
                                apart = max(0, saved * 3 / 8 - got["a"]) + max(0, saved * 5 / 8 - got["b"])
                                best = min(best, sum(f[1] for f in food) - saved + 0.5 * apart + 0.01 * (minutes + way[at, "v"]))
        r = ask(tmp_path, [(d, kg, clock(a), clock(b), x, y) for d, kg, a, b, x, y in food], [(c, p, clock(a), clock(b), m, x, y) for c, p, a, b, m, x, y in homes], [("v", van[0], clock(van[1]), clock(van[2]), 5, 5)], speed=30, stop=stop)
        assert r.status == "solved" and r.metrics["proven_optimal"] and r.record["score"] == pytest.approx(best, abs=1e-5)
        wasted += r.metrics["wasted_kg"] > 0
    assert wasted


def test_limits_that_cannot_hold_are_explained(tmp_path):
    food = [("near", 20, "09:00", "10:00", 1, 0), ("far", 30, "09:00", "09:30", 90, 0)]
    homes, vans = [("home", 10, "09:00", "18:00", "", 2, 0)], [("van", 100, "09:00", "18:00", 0, 0)]
    r = ask(tmp_path, food, homes, vans)
    assert r.status == "solved" and r.solution["wasted"] == [{"donation": "far", "kg": 30.0, "in_reach": False}]
    never = ask(tmp_path, food, homes, vans, ["wasted <= 10"])
    assert never.status == "infeasible" and "at least 30 kg" in never.summary
    assert "already" in ask(tmp_path, food + food[:1], homes, vans).questions[0]
    assert "before it is ready" in ask(tmp_path, [("a", 5, "10:00", "09:00", 1, 1)], homes, vans).questions[0]
    assert "lowest_share >=" in ask(tmp_path, food, homes, vans, ["lowest_share <= 10%"]).questions[0]
    assert ask(tmp_path, [(f"d{i}", 5, "10:00", "11:00", 1, 1) for i in range(41)], homes, vans).status == "too_large"


def test_degrees_and_a_travel_file(tmp_path):
    (tmp_path / "d.csv").write_text("donation,kg,ready,spoils,lat,lon\nbread,20,09:00,12:00,52.51,13.40\nsoup,25,09:30,12:00,52.53,13.36\n")
    (tmp_path / "c.csv").write_text("charity,people,opens,closes,lat,lon\nhome,10,09:00,18:00,52.50,13.45\n")
    (tmp_path / "v.csv").write_text("van,room,starts,ends,lat,lon\nvan,100,09:00,18:00,52.52,13.41\n")
    (tmp_path / "t.csv").write_text("from,to,minutes\nvan,bread,7\nbread,soup,12.2\nsoup,home,20\nhome,van,9\nbread,home,300\nvan,soup,300\n")
    files = {"donations": str(tmp_path / "d.csv"), "charities": str(tmp_path / "c.csv"), "vans": str(tmp_path / "v.csv")}
    r = solver.solve(Problem(datasets=files))
    assert r.status == "solved" and r.metrics["saved_kg"] == 45 and r.metrics["proven_optimal"]
    r = solver.solve(Problem(datasets={**files, "travel": str(tmp_path / "t.csv")}))
    assert r.status == "solved" and r.metrics["driving_minutes"] == 7 + 13 + 20 + 9
