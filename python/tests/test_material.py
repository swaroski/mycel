import copy
import random

import pytest

from mycel import Problem, Solver

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
solver = Solver.load("material-selector")
TABLE = "material,modulus,density,price\nsteel,210,7.8,1\nalloy,70,2.7,3\nwood,12,0.5,2\n"


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, materials, goals, limits=""):
    files = {}
    for name, text in (("materials", materials), ("goals", goals), ("limits", limits)):
        if text:
            (folder / f"{name}.csv").write_text(text)
            files[name] = str(folder / f"{name}.csv")
    return solver.solve(Problem(datasets=files))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["material"] != r.baseline["material"] and r.metrics["lead"] > 0
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_choice(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "scores" in failed(lambda s: s["ranked"].insert(0, s["ranked"].pop(1)))
    assert "front" in failed(lambda s: s["ranked"][-1].update(front=True))
    assert "room for weights" in failed(lambda s: s["weights"][0].update(to=0.9))
    assert "smallest change" in failed(lambda s: s["nearest"].update(change=0.02))
    assert "limits" in failed(lambda s: s["out"].pop())
    assert "other weights" in failed(lambda s: s["ranked"][0].update(wins=0.9))


def test_ashby_indices_by_hand(tmp_path):
    # A tie wants modulus / density, a beam its root, a panel its cube root. Steel wins the tie, wood the others.
    for text, best, value in (("modulus / density", "steel", 210 / 7.8), ("modulus^(1/2) / density", "wood", 12**0.5 / 0.5), ("modulus ** 0.3333333333 / density", "wood", 12 ** (1 / 3) / 0.5)):
        r = ask(tmp_path, TABLE, f"goal,index,weight\nlight,{text},1\n")
        assert r.status == "solved" and r.metrics["material"] == best and r.solution["ranked"][0]["light"] == pytest.approx(value)


def test_the_room_for_weights_is_where_the_choice_changes(tmp_path):
    luck = random.Random(3)
    for _ in range(5):
        x = [[round(luck.uniform(1, 9), 2) for _ in range(3)] for _ in range(8)]
        text = "material,a,b,c\n" + "".join(f"m{i},{','.join(map(str, v))}\n" for i, v in enumerate(x))
        r = ask(tmp_path, text, "goal,index,weight,aim\nA,a,2,high\nB,b,1,low\nC,c,1,high\n")
        assert r.status == "solved"
        x = np.array(x)
        share = np.column_stack([x[:, 0] / x[:, 0].max(), x[:, 1].min() / x[:, 1], x[:, 2] / x[:, 2].max()])
        first = lambda w: f"m{int((share @ w).argmax())}"  # noqa: E731
        assert r.metrics["material"] == first(np.array([0.5, 0.25, 0.25]))
        a = r.solution["weights"][0]
        steps = [t for t in np.linspace(0, 1, 2001) if first(np.array([t, (1 - t) / 2, (1 - t) / 2])) == r.metrics["material"]]
        assert (min(steps), max(steps)) == pytest.approx((a["from"], a["to"]), abs=6e-4)
        # No weighting on a fine grid changes the choice with less than the smallest change.
        grid = [np.array([i, j, 100 - i - j]) / 100 for i in range(101) for j in range(101 - i)]
        change = min((abs(w - [0.5, 0.25, 0.25]).sum() / 2 for w in grid if first(w) != r.metrics["material"]), default=None)
        assert change is None or r.metrics["smallest_change"] <= change + 1e-4 <= r.metrics["smallest_change"] + 0.03


def test_limits_that_nothing_keeps_are_explained(tmp_path):
    goal = "goal,index,weight\nlight,modulus/density,1\n"
    r = ask(tmp_path, TABLE, goal, "index,least,most\nmodulus,50,\ndensity,,2\n")
    assert r.status == "infeasible" and "wood breaks only modulus >= 50, with 12" in r.summary and "alloy breaks only density <= 2, with 2.7" in r.summary
    r = ask(tmp_path, TABLE.replace("alloy,70", "alloy,"), goal, "index,least,most\nprice,,2.5\n")
    assert r.status == "solved" and {o["material"] for o in r.solution["out"]} == {"alloy"}


@pytest.mark.parametrize("materials, goals, words", [
    (TABLE, "goal,index,weight\nlight,stiffness/density,1\n", "no column called stiffness"),
    (TABLE, "goal,index,weight\nlight,modulus + density,1\n", "not a product"),
    (TABLE, "goal,index,weight\nlight,modulus,0\n", "weight above 0"),
    (TABLE.replace("12,", "-12,"), "goal,index,weight\nlight,modulus,1\n", "above 0"),
    (TABLE + "wood,1,1,1\n", "goal,index,weight\nlight,modulus,1\n", "already"),
])
def test_it_asks_about_mistakes(tmp_path, materials, goals, words):
    r = ask(tmp_path, materials, goals)
    assert r.status == "needs_input" and words in " ".join(r.questions)
