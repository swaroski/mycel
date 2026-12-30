import copy
from itertools import combinations

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("process-miner")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, paths, rules="", limits=(), **parameters):
    """Each path is a case with a step an hour, or with the hours given as `step@hours`."""
    lines = []
    for n, path in enumerate(paths):
        for i, step in enumerate(path.split()):
            step, _, at = step.partition("@")
            step, _, who = step.partition("/")
            lines.append(f"c{n},{step},2026-03-{1 + int(at or i) // 24:02d} {int(at or i) % 24:02d}:30,{who}")
    (folder / "e.csv").write_text("case,activity,time,resource\n" + "\n".join(lines) + "\n")
    (folder / "r.csv").write_text("rule,activity,other,hours\n" + rules)
    return solver.solve(Problem(datasets={"events": str(folder / "e.csv")} | ({"rules": str(folder / "r.csv")} if rules else {}), constraints=list(limits), parameters=parameters))


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["followed"] > r.baseline["followed"] and r.metrics["proven_optimal"]
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "times" in failed(lambda s: s["connections"][0].update(hours=1.0))
    assert "times" in failed(lambda s: s["people"].pop())
    assert "paths and repeats" in failed(lambda s: s["steps"][0].update(repeated_in=1))
    assert "rules" in failed(lambda s: s["breaches"].pop())
    assert "totals" in failed(lambda s: next(c for c in s["connections"] if c["on_map"]).update(on_map=False))
    assert "size of the map" in failed(lambda s: [c.update(on_map=True) for c in s["connections"]])


def test_the_map_is_the_best_of_all(tmp_path):
    paths = ["a b c d"] * 3 + ["a c b d"] * 4 + ["a c d"] * 3 + ["a b d"] * 2 + ["a d"] * 2 + ["a b b d"]
    pairs = lambda p: set(zip(p.split(), p.split()[1:]))  # noqa: E731
    every = sorted(set().union(*map(pairs, paths)))
    for most in (1, 3, 4, 5):
        r = ask(tmp_path, paths, limits=[f"connections <= {most}"])
        best = max(sum(pairs(p) <= set(chosen) for p in paths) for chosen in combinations(every, most))
        assert r.status == "solved" and r.metrics["followed"] == pytest.approx(best / len(paths), abs=1e-4)


def test_times_repeats_and_open_cases(tmp_path):
    r = ask(tmp_path, ["a@0 b@2 a@5 b@9 end@10", "a@0 b@4 end@24", "a@0 b@1"], ends=["end"])
    row = next(c for c in r.solution["connections"] if (c["from"], c["to"]) == ("a", "b"))
    # The open case is left out: 2, 4 and 4 hours.
    assert (row["times"], row["cases"], row["median_hours"], row["hours"], row["above_usual_hours"]) == (3, 2, 4, 10, 0)
    a = next(s for s in r.solution["steps"] if s["activity"] == "a")
    assert (a["repeated_in"], a["loop_hours"], a["case_hours_repeated"], a["case_hours_once"]) == (1, 5, 10, 24)
    assert r.metrics["open_cases"] == 1 and r.metrics["median_hours"] == 17


def test_rules(tmp_path):
    paths = ["order/x pay/y ship", "order/x ship pay/x", "order ship@30 pay@40", "order pay pay ship", "order/x"]
    rules = "before,pay,ship,\nfollowed_by,order,ship,24\nother_person,order,pay,\nonce,pay,,\nrequired,ship,,\nnever,order,,\n"
    r = ask(tmp_path, paths, rules, ends=["ship"])
    assert r.status == "solved"
    broken = {row["rule"]: {b["case"] for b in r.solution["breaches"] if b["rule"] == row["rule"]} for row in r.solution["rules"]}
    # The last case is open: it can still be shipped, but its deadline has passed.
    assert list(broken.values()) == [{"c1", "c2"}, {"c2", "c4"}, {"c1"}, {"c3"}, set(), {"c0", "c1", "c2", "c3", "c4"}]


def test_a_step_with_only_a_date_gets_the_benefit_of_the_day(tmp_path):
    (tmp_path / "e.csv").write_text("case,activity,time\n1,packed,2026-03-02 15:00\n1,sent,2026-03-02\n2,packed,2026-03-03 15:00\n2,sent,2026-03-02\n")
    (tmp_path / "r.csv").write_text("rule,activity,other\nbefore,packed,sent\n")
    r = solver.solve(Problem(datasets={"events": str(tmp_path / "e.csv"), "rules": str(tmp_path / "r.csv")}))
    assert r.status == "solved" and [b["case"] for b in r.solution["breaches"]] == ["2"]
    assert any("only the date is known" in f.text for f in r.findings)


def test_it_asks_or_says_why_not(tmp_path):
    assert "does not occur" in ask(tmp_path, ["a b"], ends=["z"]).questions[0]
    assert "not one of required" in ask(tmp_path, ["a b"], "often,a,,\n").questions[0]
    assert "Check the spelling" in ask(tmp_path, ["a b"], "before,a,z,\n").questions[0]
    assert "who did each step" in ask(tmp_path, ["a b"], "other_person,a,b,\n").questions[0]
    none = ask(tmp_path, ["a b c d"], limits=["connections <= 2"])
    assert none.status == "infeasible" and "needs 3" in str(none.model_dump())
    (tmp_path / "e.csv").write_text("case,activity,time\n1,a,03/04/2026\n")
    assert "not a time like" in solver.solve(Problem(datasets={"events": str(tmp_path / "e.csv")})).questions[0]
