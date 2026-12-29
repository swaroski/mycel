import copy
import csv
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "quality" / "example" / "problem.yaml"
solver = Solver.load("data-quality")


def solve(folder, rows, earlier=None, **parameters):
    files = {}
    for role, table in (("table", rows), ("earlier", earlier)):
        if table:
            with (folder / f"{role}.csv").open("w", newline="") as f:
                csv.writer(f).writerows(table)
            files[role] = str(folder / f"{role}.csv")
    return solver.solve(Problem(datasets=files, parameters=parameters))


def fixes(result):
    return {(r["row"], r["column"]): r["after"] for r in result.solution["repairs"]}


def shops(n=120):
    """Rows where the shop decides the city, and nothing decides the count."""
    r = random.Random(4)
    city = {"A": "Leeds", "B": "York", "C": "Bristol"}
    return [["id", "shop", "city", "count"]] + [[str(i), s, city[s], str(r.randint(10, 60))] for i in range(n) for s in [r.choice("ABC")]]


def test_example_and_every_repair_can_be_undone():
    problem = Problem.from_file(EXAMPLE)
    r = solver.solve(problem)
    assert r.status == "solved" and solver.solve(problem).solution == r.solution
    done = fixes(r)
    assert done[7, "city"] == "Leeds" and done[28, "product"] == "Kettle" and done[126, "store"] == "S04" and done[165, "price"] == "34.50"
    assert [(f["row"], f["value"]) for f in r.solution["flags"]] == [(106, "600")]
    assert {(d["row"], d["kind"]) for d in r.solution["duplicates"]} == {(202, "same row"), (213, "same key, different row")}
    rows = copy.deepcopy(r.solution["cleaned"])
    for x in r.solution["repairs"]:
        rows[x["row"] - 2][x["column"]] = x["before"]
    with open(problem.datasets["table"]) as f:
        assert rows == list(csv.DictReader(f))


def test_a_clean_table_is_left_alone(tmp_path):
    r = solve(tmp_path, shops())
    assert r.status == "solved" and not r.solution["repairs"] and not r.solution["flags"] and not r.solution["duplicates"]


def test_only_a_running_number_may_differ_between_copies(tmp_path):
    town = lambda i: [f"n{i}", 100 + i, "C" if i % 2 else "V"]  # noqa: E731
    copied = [["no", "people", "part"], *([i + 1, *town(min(i, 38))[1:]] for i in range(40))]
    assert [d["row"] for d in solve(tmp_path, copied).solution["duplicates"]] == [41]
    # Two villages with as many people are two villages.
    named = [["place", "people", "part"], *(["town " + chr(65 + i // 26) + chr(65 + i % 26), *town(min(i, 38))[1:]] for i in range(40))]
    placed = [["no", "lat", "people", "part"], *([i + 1, 50 + i / 100, *town(min(i, 38))[1:]] for i in range(40))]
    assert not solve(tmp_path, named).solution["duplicates"] and not solve(tmp_path, placed).solution["duplicates"]


def test_planted_mistakes_are_found_and_others_left(tmp_path):
    rows = shops()
    truth = copy.deepcopy(rows)
    rows[5][2], rows[9][2], rows[14][2], rows[20][3] = "Lxeds" if truth[5][2] == "Leeds" else truth[5][2] + "x", "", "N/A", "9000"
    r = solve(tmp_path, rows)
    assert fixes(r) == {(6, "city"): truth[5][2], (10, "city"): truth[9][2], (15, "city"): truth[14][2]}
    assert [(f["row"], f["column"]) for f in r.solution["flags"]] == [(21, "count")]
    # Columns that nobody may touch are flagged instead.
    r = solve(tmp_path, rows, keep=["city"])
    assert not r.solution["repairs"] and {f["row"] for f in r.solution["flags"]} == {6, 10, 15, 21}
    r = solve(tmp_path, rows, only_certain=True)
    assert all(x["confidence"] == "certain" for x in r.solution["repairs"]) and r.status == "solved"


def test_names_and_free_text_are_not_corrected(tmp_path):
    """Romero is not a misspelt Robert, and one film really is called Unknown."""
    people = ["George Robert"] * 30 + ["George Romero", "Jeremy Mark", "Jeremy Mack", "Unknown"] + [f"Person {chr(65 + i)}{chr(75 + i % 7)}" for i in range(20)]
    r = solve(tmp_path, [["n", "director"]] + [[str(i), p] for i, p in enumerate(people)])
    assert not r.solution["repairs"]


@pytest.mark.parametrize(
    ("values", "after"),
    [
        (["12 oz", "12.0 oz.", "16 ounce", "1,200 oz", "8"], ["12", "12", "16", "1200", None]),
        (["0.05", "0.061", "0.052000000000000005%"], [None, None, "0.052"]),
        (["O''Brien", "Smith", "Jones"], ["O'Brien", None, None]),
        (["6:55 a.m.", "7:10 p.m.", "1:05 a.m.", "12/02/2011 6:55 a.m."], [None, None, None, "6:55 a.m."]),
        # 9% may be 9 or 0.09 here, and only a person can tell.
        (["0.05", "0.061", "0.07", "9%"], [None, None, None, None]),
    ],
)
def test_ways_of_writing(tmp_path, values, after):
    r = solve(tmp_path, [["n", "v"]] + [[str(i), v] for i, v in enumerate(values)])
    done = fixes(r)
    assert [done.get((i + 2, "v")) for i in range(len(values))] == after and r.status == "solved"


def test_values_written_into_the_wrong_column(tmp_path):
    rows = [["n", "city", "state"]] + [[str(i), c, s] for i, (c, s) in enumerate([("Austin", "TX"), ("Boston", "MA"), ("Salem", "OR")] * 8)]
    for i in (3, 7, 11):
        rows[i] = [rows[i][0], f"{rows[i][1]} {rows[i][2]}", ""]
    r = solve(tmp_path, rows)
    assert r.status == "solved" and [(x["city"], x["state"]) for x in r.solution["cleaned"]] == [("Austin", "TX"), ("Boston", "MA"), ("Salem", "OR")] * 8


def test_changes_since_an_earlier_table(tmp_path):
    old, new = shops(), shops()
    for r in new[1:]:
        r[3] = str(int(r[3]) * 100)
    for r in new[1:40]:
        r[1] = ""
    for r in new:
        r.append("extra" if r is new[0] else "1")
    r = solve(tmp_path, new, old)
    assert {(d["column"], d["change"]) for d in r.solution["changes_since_earlier"]} == {("extra", "new"), ("shop", "empty cells"), ("count", "middle value")}
    assert not solve(tmp_path, old, old).solution["changes_since_earlier"]


def test_the_checker_catches_a_changed_plan():
    problem = Problem.from_file(EXAMPLE)
    r = solver.solve(problem)

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if not c.passed}

    assert failed(lambda s: None) == set()
    assert "before" in failed(lambda s: s["repairs"][0].update(before="x"))
    assert "before" in failed(lambda s: s["repairs"].append(s["repairs"][0]))
    assert {"reversible", "reasons"} <= failed(lambda s: s["repairs"][0].update(after="Paris"))
    assert "reversible" in failed(lambda s: s["cleaned"][3].update(city="Paris"))
    assert "flags" in failed(lambda s: s["flags"][0].update(value="1"))
    assert "duplicates" in failed(lambda s: s["duplicates"].pop())
    assert "changes" in failed(lambda s: s["changes_since_earlier"].clear())


def test_unreadable_tables_are_asked_about(tmp_path):
    assert "3 cells" in solve(tmp_path, [["a", "b"], ["1", "2", "3"]]).questions[0]
    assert "different name" in solve(tmp_path, [["a", "a"], ["1", "2"]]).questions[0]
    assert "no column called z" in solve(tmp_path, [["a", "b"], ["1", "2"]], key=["z"]).questions[0]
    (tmp_path / "x.csv").write_bytes("a,b\ncaf\xe9,1\n".encode("latin-1"))
    assert "UTF-8" in solver.solve(Problem(datasets={"table": str(tmp_path / "x.csv")})).questions[0]
