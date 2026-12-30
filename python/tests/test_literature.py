import copy
import json

import pytest

from mycel import Problem, Solver, literature
from mycel.core import BUILTIN
from mycel.skills import literature as papers

EXAMPLE = BUILTIN / "literature" / "example" / "problem.yaml"
solver = Solver.load("literature-finder")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def test_example_lists_effects_and_leaves_checking_to_a_person(example):
    problem, r = example
    assert r.status == "solved" and [(e["study"], e["difference"], e["checked"]) for e in r.solution["earlier"]] == [("Berg 2019", 2.1, ""), ("Osei 2021", 1.4, ""), ("Ruiz 2022", -0.8, "")]
    assert r.solution["totals"] == {"papers": 5, "with_abstract": 5, "papers_with_an_effect": 3, "effects": 3, "unread": 1, "about_other_outcomes": 1}
    assert abs(r.solution["earlier"][0]["standard_error"] - 1.2 / 1.959964) < 1e-5


def test_the_checker_catches_what_no_abstract_says(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    first = lambda s: s["studies"][0]  # noqa: E731
    assert failed(lambda s: None) == set()
    assert "quotes" in failed(lambda s: first(s).update(sentence="Compost doubled the yield (mean difference 2.1, 95% CI 0.9 to 3.3)."))
    assert "quotes" in failed(lambda s: first(s).update(doi="invented-2"))
    assert "numbers" in failed(lambda s: first(s).update(value=2.2)) and "numbers" in failed(lambda s: first(s).update(standard_error=0.1)) and "numbers" in failed(lambda s: first(s).update(side=-1))
    assert "kinds" in failed(lambda s: first(s).update(kind="hazard ratio")) and "kinds" in failed(lambda s: s["earlier"][0].update(checked="me"))
    assert "complete" in failed(lambda s: (s["studies"].pop(), s["earlier"].pop(), s["totals"].update(effects=2, papers_with_an_effect=2)))


@pytest.mark.parametrize("text, wanted", [
    ("Mortality fell (HR, 0.79 [95 % CI: 0.72-0.87]; OR 1.2, 99% CI 1.0 to 1.44).", [("hazard ratio", 0.79, 0.72, 0.87), ("odds ratio", 1.2, 1.0, 1.44)]),
    ("The mean difference (MD) was \u22120.5 kg/m 2 , 95% confidence interval (CI) [\u22120.9, \u22120.1].", [("mean difference", -0.5, -0.9, -0.1)]),
    ("Strength rose (g = 0.67, 95% CI 0.13\u20131.21).", [("standardized mean difference", 0.67, 0.13, 1.21)]),
    ("SMD of -0.11 (95% CI, -0.41 to 0.18) vs. placebo.", [("standardized mean difference", -0.11, -0.41, 0.18)]),
    # Not named, outside of its interval, or uneven: listed, and not guessed.
    ("The rate was 14.9% (95% CI 13.7 to 16.5).", ["The rate was 14.9% (95% CI 13.7 to 16.5)."]),
    ("HR 2.5 (95% CI 0.7-0.9).", ["HR 2.5 (95% CI 0.7-0.9)."]),
    ("MD 1.1 (95% CI 1.0 to 9.0).", ["MD 1.1 (95% CI 1.0 to 9.0)."]),
    ("Nothing to report.", []),
])
def test_reading_effects(text, wanted):
    found = [e if isinstance(e, str) else (e.kind, e.value, e.low, e.high) for e in papers.effects(papers.Paper("a", "A 2020", "2020", "", text))]
    assert found == wanted


def test_a_search_is_saved_and_read(tmp_path):
    papers = [{"id": "1", "source": "MED", "doi": "10.1/a", "title": "One", "authorString": "Ek A, Bo C.", "pubYear": "2020", "abstractText": "<b>Results:</b> Risk ratio 0.5 (95% CI 0.25 to 1.0).", "fullText": "x"}, {"id": "2", "source": "MED", "title": "No abstract"}]
    asked = []
    found = literature.search("a b", 5, lambda url: asked.append(url) or json.dumps({"hitCount": 9, "resultList": {"result": papers}}).encode())
    assert "query=a+b" in asked[0] and "pageSize=5" in asked[0] and "fullText" not in str(found)
    (tmp_path / "p.json").write_text(json.dumps(found))
    r = solver.solve(Problem(datasets={"papers": str(tmp_path / "p.json")}))
    assert r.status == "solved" and [(s["study"], s["value"], s["on_log_scale"]) for s in r.solution["studies"]] == [("Ek 2020", 0.5, True)] and r.solution["earlier"] == []
    (tmp_path / "p.json").write_text("{}")
    assert "Europe PMC" in solver.solve(Problem(datasets={"papers": str(tmp_path / "p.json")})).questions[0]
    for words, limit in ((" ", 5), ("a", 0)):
        with pytest.raises(ValueError):
            literature.search(words, limit, None)
    with pytest.raises(ValueError, match="exists"):
        literature.save("a", 5, tmp_path / "p.json")


def test_unchecked_rows_are_not_pooled(example, tmp_path):
    rows = example[1].solution["earlier"]
    (tmp_path / "m.csv").write_text("group,kg\n" + "".join(f"{g},{v + 2 * (g == 'compost')}\n" for g in ("plain", "compost") for v in range(10)))

    def ask(who):
        (tmp_path / "e.csv").write_text("study,difference,standard_error,checked\n" + "".join(f"{r['study']},{r['difference']},{r['standard_error']},{who}\n" for r in rows))
        return Solver.load("experiment-analyst").solve(Problem(datasets={"measurements": str(tmp_path / "m.csv"), "earlier": str(tmp_path / "e.csv")}, parameters={"control": "plain"}))
    assert "Nobody has compared Berg 2019" in ask("").questions[0]
    assert ask("A. Reader").status == "solved"


def test_what_no_paper_mentions_is_a_gap(example):
    problem, r = example
    assert [(m["group"], m["papers"], m["with_an_effect"]) for m in r.solution["map"]] == [("greenhouse", 1, 0), ("open field", 0, 0), ("clay soil", 1, 1)]
    assert any("No paper here mentions open field and yield." in f.text for f in r.findings)
    for change in (lambda m: m[1].update(papers=1), lambda m: m.pop(), lambda m: m[0].update(dois=["invented-1"])):
        s = copy.deepcopy(r.solution)
        change(s["map"])
        assert [c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False] == ["map"]
    for text, term, there in (("older women", "men", False), ("Older  Adults", "older adult", True), ("in children", "child", False), ("in children", "child*", True), ("a C++ (beta) test", "beta", True)):
        assert papers.mentions(text, term) is there
