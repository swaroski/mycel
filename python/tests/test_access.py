import copy

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

FOLDER = BUILTIN / "access"
solver = Solver.load(str(FOLDER))


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(FOLDER / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def audit(folder, body, css="", head='<title>T</title>', html='<html lang="en">', **parameters):
    (folder / "p.html").write_text(f"<!doctype html>\n{html}\n<head>{head}<style>{css}</style></head>\n<body>\n{body}\n</body></html>", "utf-8")
    r = solver.solve(Problem(datasets={"pages": str(folder)}, parameters=parameters))
    assert r.status == "solved", r.summary
    return [(f["line"], f["rule"]) for f in r.solution["findings"]], r


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["fails"] == 20 and r.metrics["look"] == 7
    assert ("join.html", 16) in {(f["file"], f["line"]) for f in r.solution["findings"] if f["rule"] == "label points to an id used twice"}
    assert not any(f["line"] == 20 and f["file"] == "hours.html" for f in r.solution["findings"])  # a picture that the style sheet hides
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_a_changed_report(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    rows = r.solution["findings"]
    picture = next(i for i, f in enumerate(rows) if f["rule"] == "image without alternative")
    assert failed(lambda s: None) == set()
    assert {"nothing left out", "numbers"} <= failed(lambda s: s["findings"].pop(picture))
    assert "findings" in failed(lambda s: s["findings"][picture].update(line=25))
    assert "findings" in failed(lambda s: s["findings"][picture].update(rule="button without name"))
    assert "contrast" in failed(lambda s: s["contrast"][0].update(ratio=4.6))
    assert "numbers" in failed(lambda s: s["criteria"].pop())


@pytest.mark.parametrize(("body", "wanted"), [
    ('<img src="a.png">\n<img src="b.png" alt="A cat"><img src="c.png" alt="">', [(5, "image without alternative")]),
    ('<label for="a">Name</label><input id="a">\n<input name="b">', [(6, "field without label")]),
    ('<label>Name <input></label><input type="submit"><input type="hidden">', []),
    ('<button><span hidden>Close</span></button><button aria-label="Close"></button>', [(5, "button without name")]),
    ('<a href="/"><img src="x" alt="Home"></a>\n<a href="/a"><i></i></a><a name="top"></a>', [(6, "link without name")]),
    ('<div aria-hidden="true"><img src="x"></div><div style="display:none"><a href="/"></a></div>', []),
    ('<script>document.write("<img src=1>")</script><!-- <img src=2> --><template><img src=3></template>', []),
    ("<ul><li>One<li>Two</ul><p>First<p>Second <b>word</b>", []),
    ('<table><tr><th id="h">A<td headers="h">1<tr><th>B<td headers="no">2</table>', [(5, "headers name no cell of the table")]),
])
def test_rules_on_small_pages(tmp_path, body, wanted):
    assert audit(tmp_path, body)[0] == wanted


def test_contrast_by_hand(tmp_path):
    # 4.48 and 4.54 to 1 are the well-known pair of grays on either side of the limit on white.
    found, r = audit(tmp_path, "<p class=a>Gray</p>\n<p class=b>Gray</p>\n<h1 class=a>Large</h1>", ".a { color: #777 } .b { color: #767676 }")
    assert found == [(5, "contrast too low")] and r.solution["contrast"][0]["ratio"] == pytest.approx(4.478, abs=1e-3)
    # The nearer rule, the more exact selector and !important win. A color shines through.
    css = "div p { color: #fff } p { color: #000 } #x { color: #000 !important } .dark { background: #000 }"
    assert audit(tmp_path, '<div class="dark"><p>White on black</p></div>\n<div><p id="x">Black on white</p></div>\n<div><p>White on white</p></div>', css)[0] == [(7, "text in the color of its background")]
    assert audit(tmp_path, '<p style="color: rgba(0, 0, 0, .3)">Faint text</p>')[0] == [(5, "contrast too low")]
    # Nobody can tell from the files what is behind this text.
    assert audit(tmp_path, '<p style="color: #aaa; background: url(x.png)">Text</p>')[0] == []
    assert audit(tmp_path, '<p style="color: #aaa">Text</p>', level="A")[0] == []
    found, r = audit(tmp_path, '<p style="color: #aaa">Text</p>', head='<title>T</title><link rel="stylesheet" href="away.css">')
    assert not found and any("away.css" in f.text for f in r.findings)


def test_bad_input_is_explained(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.html").write_text("<p>x")
    assert "not read" in solver.solve(Problem(datasets={"pages": str(tmp_path)})).questions[0]
    assert "folder" in solver.solve(Problem(datasets={"pages": str(tmp_path / "in" / "a.html")})).questions[0]


def test_strange_pages_do_not_hang(tmp_path):
    for text in ("<div " + "a=\"'" * 3000, "<div>" * 4000 + "x", "<a href='" + "x" * 50_000, "<p>" + "<b" * 9000, "<style>" + "a{" * 5000, "\x00<\xff>&#99999999;", "<table>" * 300 + "<td>" * 300):
        (tmp_path / "p.html").write_text(text, "utf-8")
        solver.solve(Problem(datasets={"pages": str(tmp_path)}))
