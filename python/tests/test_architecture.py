import copy
import itertools
import random
import zipfile

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
solver = Solver.load("architecture-review")
EXAMPLE = BUILTIN / "architecture" / "example" / "problem.yaml"


def acyclic(nodes, edges):
    left = set(nodes)
    while ready := {n for n in left if not any(a == n and b in left for a, b in edges)}:
        left -= ready
    return not left


def test_no_smaller_set_of_cuts_exists(tmp_path):
    rng = random.Random(5)
    for _ in range(12):
        nodes = "abcde"
        edges = {e: rng.randint(1, 4) for e in rng.sample(list(itertools.permutations(nodes, 2)), 10)}
        (tmp_path / "d.csv").write_text("module,uses,count\n" + "".join(f"{a},{b},{w}\n" for (a, b), w in edges.items()))
        r = solver.solve(Problem(datasets={"dependencies": str(tmp_path / "d.csv")}), time_limit=10)
        best = min(sum(edges[e] for e in cut) for n in range(len(edges) + 1) for cut in itertools.combinations(edges, n) if acyclic(nodes, set(edges) - set(cut)))
        assert r.status == "solved" and r.metrics["places_to_change"] == best and r.metrics["at_least"] <= best


@pytest.mark.parametrize("change, noticed", [
    (lambda s: s["cuts"].pop(), "no_circle_left"), (lambda s: s["cuts"][0].update(count=99), "evidence"), (lambda s: s["modules"][3].update(affects=0), "affects"),
    (lambda s: s["violations"].pop(), "layers"), (lambda s: s["proof"][0].update(weight=50.0), "at_least"),
])
def test_the_checker_catches_a_changed_review(change, noticed):
    problem = Problem.from_file(EXAMPLE)
    s = copy.deepcopy(solver.solve(problem).solution)
    assert all(c.passed for c in solver.check(problem, solver.params(problem), s))
    change(s)
    assert noticed in {c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed}


def test_python_imports_are_read_and_nothing_runs(tmp_path):
    files = {
        "app/__init__.py": "", "app/a.py": "from . import b\nfrom .deep import (\n    c,  # a comment\n)\nimport os\n", "app/b.py": '"""\nimport app.a\n"""\ndef late():\n    from app.a import thing\n',
        "app/deep/c.py": "from ..b import x\nraise SystemExit\n", "app/tests/test_a.py": "import app.a\n", "run.py": "import app.a as a, app.b\n", "tools/run.py": "import app\n",
    }
    with zipfile.ZipFile(tmp_path / "code.zip", "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    r = solver.solve(Problem(datasets={"code": str(tmp_path / "code.zip")}))
    assert r.status == "solved", r.summary
    assert {m["module"] for m in r.solution["modules"]} == {"app", "app.a", "app.b", "app.deep.c", "run", "tools.run"}
    assert r.solution["circles"] == [{"circle": 1, "modules": ["app.a", "app.b", "app.deep.c"]}] and [(c["module"], c["uses"], c["where"]) for c in r.solution["cuts"]] == [("app.b", "app.a", "app/b.py:5")]
    (tmp_path / "bad.zip").write_text("no")
    assert solver.solve(Problem(datasets={"code": str(tmp_path / "bad.zip")})).status == "needs_input" and solver.solve(Problem()).status == "needs_input"
