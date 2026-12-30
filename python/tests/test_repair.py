import copy
import json
import zipfile

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "repair" / "example" / "problem.yaml"
solver = Solver.load("code-repair")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, files, change=None, **parameters):
    with zipfile.ZipFile(folder / "code.zip", "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    sent = {"code": str(folder / "code.zip")}
    if change is not None:
        (folder / "change.json").write_text(change if isinstance(change, str) else json.dumps(change))
        sent["change"] = str(folder / "change.json")
    return solver.solve(Problem(datasets=sent, parameters={"test_seconds": 1, **parameters}), time_limit=30)


def test_example_is_fixed_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.solution["edits"][0]["new"].strip() == "return amount * (0.1 if amount >= 100 else 0.05)"
    assert "-    return amount * (0.1 if amount > 100 else 0.05)\n+" in r.solution["diff"]
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_change_that_does_not_do_what_it_says(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert failed(lambda s: s.update(diff="")) == {"change"} and failed(lambda s: s.update(edits=[], diff="")) == {"change"}
    assert failed(lambda s: s["edits"][0].update(file="tests/test_basket.py")) == {"change"}
    assert failed(lambda s: s["edits"][0].update(file="../../old/project/shop/basket.py")) == {"change"}
    assert "tests" in failed(lambda s: s.update(tests=9))
    assert "fault" in failed(lambda s: s["failing"].append({"test": "tests/test_basket.py::test_subtotal", "why": ""}))

    def useless(s):
        old = s["edits"][0]
        new = old["old"].replace("0.05", "0.050")
        s.update(edits=[{**old, "new": new}], diff=s["diff"].replace(old["new"], new))
    assert failed(useless) == {"tests"}


TWO = {"calc.py": "def area(w, h):\n    return w + h\n\n\ndef volume(w, h, d):\n    return area(w, h) + d\n", "test_calc.py": "from calc import area, volume\n\n\ndef test_volume():\n    assert volume(2, 3, 4) == 24\n    assert area(5, 6) == 30\n"}


def test_a_change_of_ones_own_is_tested(tmp_path):
    right = [{"file": "calc.py", "old": "w + h", "new": "w * h"}, {"file": "calc.py", "old": ") + d", "new": ") * d"}]
    r = ask(tmp_path, TWO, right)
    assert r.status == "solved" and len(r.solution["edits"]) == 2 and r.metrics["candidate"] == "the change that was sent"
    # Half of it is not enough, and no single edit is either.
    r = ask(tmp_path, TWO, right[:1])
    assert r.status == "unverified" and r.solution["edits"] == [] and "calc.py" == r.solution["suspects"][0]["file"]
    for change, words in (([{"file": "test_calc.py", "old": "24", "new": "9"}], "leave the tests alone"), ([{"file": "calc.py", "old": "w", "new": "x"}], "once"), ([{"file": "/etc/passwd", "old": "a", "new": "b"}], "no Python file"), ("[", "JSON"), ([], "list")):
        assert words in ask(tmp_path, TWO, change).questions[0]


def test_endless_loops_and_crashes_do_not_stop_the_search(tmp_path):
    loop = {"src/count.py": "def count(n):\n    out = []\n    while n > 0:\n        out.append(n)\n        n += 1\n    return out[:9]\n", "test_count.py": "import os\nfrom count import count\n\n\ndef test_count():\n    assert count(3) == [3, 2, 1]\n\n\ndef test_none():\n    assert count(0) == []\n    assert 'OPENROUTER_API_KEY' not in os.environ\n"}
    r = ask(tmp_path, loop)
    assert r.status == "solved" and r.solution["edits"][0]["new"].strip() == "n -= 1"


def test_what_cannot_be_repaired_is_asked_about(tmp_path):
    code = {"a.py": "def f():\n    return 1\n"}
    assert "no tests" in ask(tmp_path, code).questions[0]
    assert "tests pass" in ask(tmp_path, {**code, "test_a.py": "def test_a():\n    pass\n"}).questions[0]
    assert "cannot be loaded" in ask(tmp_path, {**code, "test_a.py": "import nowhere_at_all\n"}).questions[0]
    assert "outside" in ask(tmp_path, {**code, "../b.py": ""}).questions[0]
    (tmp_path / "x.zip").write_text("no zip")
    assert "zip" in solver.solve(Problem(datasets={"code": str(tmp_path / "x.zip")})).questions[0]
