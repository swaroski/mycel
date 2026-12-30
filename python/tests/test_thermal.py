import copy
import itertools
import math
import random

import pytest

from mycel import Problem, Solver

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
solver = Solver.load("thermal-optimizer")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, parts, links, changes="", load="", constraints=(), **parameters):
    files = {}
    heads = {"parts": "part,heat,most,fixed,capacity,start", "links": "from,to,resistance", "changes": "change,from,to,resistance,cost", "load": "part,minute,heat"}
    for name, text in (("parts", parts), ("links", links), ("changes", changes), ("load", load)):
        if text:
            (folder / f"{name}.csv").write_text(heads[name] + "\n" + text)
            files[name] = str(folder / f"{name}.csv")
    return solver.solve(Problem(datasets=files, constraints=list(constraints), parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["proven_cheapest"] and r.metrics["cost"] < r.baseline["cost"] and r.metrics["hottest_margin"] >= 0
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "limits" in failed(lambda s: s["changes"].pop())
    assert "temperatures" in failed(lambda s: s["parts"][1].update(after=60.0))
    assert "balance of heat" in failed(lambda s: s["flows"][0].update(heat=9.0))
    assert "changes" in failed(lambda s: s["changes"].append({"change": "a new fan", "cost": 1}))
    # Every change that fits together keeps the limits too, but a cheaper set does.
    dear = solver.baseline(solver.prepare(problem, solver.params(problem))).solution
    assert {c.name for c in solver.check(problem, solver.params(problem), dear) if not c.passed} == {"cheaper ones"}


def test_two_parts_by_hand(tmp_path):
    # 10 W through 2 K/W, then 15 W through 3 K/W into 20 degrees.
    r = ask(tmp_path, "chip,10,90,,,\nbox,5,70,,,\nair,,,20,,\n", "chip,box,2\nbox,air,3\n")
    assert r.status == "solved" and [p["after"] for p in r.solution["parts"]] == pytest.approx([85, 65, 20]) and r.solution["totals"]["heat_out"] == pytest.approx(15)
    assert r.solution["changes"] == [] and "Nothing has to change" in r.summary
    r = ask(tmp_path, "chip,10,80,,,\nbox,5,70,,,\nair,,,20,,\n", "chip,box,2\nbox,air,3\n")
    assert r.status == "infeasible" and "chip at 85" in r.summary and "allow 85" in r.summary


def test_heating_and_cooling_follow_the_formula(tmp_path):
    # 40 W into 300 J/K through 1.5 K/W to 25 degrees, switched off after 10 minutes. A shell without capacity sits between.
    r = ask(tmp_path, "body,40,90,,300,25\nshell,,,,,\nair,,,25,,\n", "body,shell,0.5\nshell,air,1\n", load="body,10,0\n", minutes=30)
    tau = 450
    top = 25 + 60 * (1 - math.exp(-600 / tau))
    assert r.status == "solved" and r.solution["parts"][0]["after"] == pytest.approx(top, abs=1e-6)
    last = r.solution["curve"][-1]["temperatures"]
    assert last["body"] == pytest.approx(25 + (top - 25) * math.exp(-1200 / tau), abs=1e-6) and last["shell"] == pytest.approx(25 + (last["body"] - 25) / 1.5, abs=1e-6)
    t = r.solution["totals"]
    assert t["heat_in"] == pytest.approx(40 / 3) and t["heat_stored"] == pytest.approx(300 * (last["body"] - 25) / 1800) and t["heat_in"] == pytest.approx(t["heat_out"] + t["heat_stored"])


def test_the_cheapest_combination_is_found(tmp_path):
    luck = random.Random(5)
    for _ in range(4):
        links = {("a", "b"): 3.0, ("b", "c"): 2.0, ("a", "air"): 8.0, ("c", "air"): 1.5}
        changes = [(f"c{i}", *luck.choice(list(links)), round(luck.uniform(0.3, 2), 2), luck.randint(1, 9)) for i in range(7)]
        best = math.inf
        for n in range(8):
            for pick in itertools.combinations(changes, n):
                if len({c[1:3] for c in pick}) == n:
                    g = np.zeros((4, 4))
                    for (p, q), ohm in (links | {c[1:3]: c[3] for c in pick}).items():
                        i, j = (["a", "b", "c", "air"].index(x) for x in (p, q))
                        g[[i, j], [j, i]] -= 1 / ohm
                        g[[i, j], [i, j]] += 1 / ohm
                    if (30 + np.linalg.solve(g[:3, :3], [12, 6, 3]) <= [68, 65, 58]).all():
                        best = min(best, sum(c[4] for c in pick))
        r = ask(tmp_path, "a,12,68,,,\nb,6,65,,,\nc,3,58,,,\nair,,,30,,\n", "".join(f"{p},{q},{v}\n" for (p, q), v in links.items()), "".join(",".join(map(str, c)) + "\n" for c in changes))
        assert (r.metrics["cost"] if r.status == "solved" else math.inf) == best
        if r.status == "solved" and best > 1:
            r = ask(tmp_path, "a,12,68,,,\nb,6,65,,,\nc,3,58,,,\nair,,,30,,\n", "".join(f"{p},{q},{v}\n" for (p, q), v in links.items()), "".join(",".join(map(str, c)) + "\n" for c in changes), constraints=[f"budget <= {best - 1}"])
            assert r.status == "infeasible" and f"cost {best:,.2f}" in r.summary


@pytest.mark.parametrize("parts, links, words, parameters", [
    ("a,1,50,,,\nb,1,,,,\nair,,,20,,\n", "a,air,1\n", "No link leads from b", {}),
    ("a,1,50,,,\nair,,,20,,\n", "a,air,0\n", "not above 0", {}),
    ("a,1,50,,,\nair,,,20,,\n", "a,sky,1\n", "sky, which is not in parts", {}),
    ("a,1,,,,\nair,,,20,,\n", "a,air,1\n", "No part has a limit", {}),
    ("a,1,50,,,\nair,,,20,,\n", "a,air,1\nair,a,2\n", "linked already", {}),
    ("a,1,50,,,\nair,,,20,,\n", "a,air,1\n", "needs the capacity", {"minutes": 5}),
    ("a,1,50,,9,\nair,,,20,,\n", "a,air,1\n", "temperature at the start", {"minutes": 5}),
])
def test_it_asks_about_mistakes(tmp_path, parts, links, words, parameters):
    r = ask(tmp_path, parts, links, **parameters)
    assert r.status == "needs_input" and words in " ".join(r.questions)
