import copy

import pytest

from mycel import Problem, Solver

pytest.importorskip("scipy")
solver = Solver.load("flood-simulator")
RAIN = "hour,mm\n0,10\n1,30\n2,20\n3,0\n"
AREA = "catchment,area_km2,curve_number,lag_hours,to\nfield,2,100,1,brook\n"
BROOK = "channel,travel_hours,capacity,to\nbrook,1,100,\n"


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(solver.folder / "example" / "problem.yaml")
    return problem, solver.solve(problem)


def ask(folder, constraints=(), **tables):
    for name, text in tables.items():
        (folder / f"{name}.csv").write_text(text)
    return solver.solve(Problem(datasets={n: str(folder / f"{n}.csv") for n in tables}, constraints=list(constraints)))


def test_the_example_leaves_less_water_than_the_largest_effect_first(example):
    _, r = example
    assert r.status == "solved" and r.metrics["overflow"] < 0.8 * r.baseline["overflow"] and r.metrics["cost"] <= 3_000_000
    assert r.solution["enough"]["cost"] > 3_000_000


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "limits" in failed(lambda s: s["measures"][0].update(cost=1.0))
    assert "places" in failed(lambda s: s["measures"].pop())
    assert "places" in failed(lambda s: s["places"][-1].update(peak=1.0))
    assert "balance" in failed(lambda s: s["totals"].update(runoff=1.0))
    assert "totals" in failed(lambda s: s["outflow"][12].update(after=0.0))
    assert "other plans" in failed(lambda s: s["heavier"][0].update(overflow=0.0))
    assert "time steps" in failed(lambda s: s["settings"].update(step_hours=0.5))


def test_all_water_is_found_again(tmp_path):
    # Every drop runs off at curve number 100: 60 mm on 2 km2 are 120,000 m3.
    r = ask(tmp_path, rain=RAIN, catchments=AREA, channels=BROOK)
    t = r.solution["totals"]
    assert r.status == "solved" and t["runoff"] == pytest.approx(120_000) and t["left_the_map"] + t["still_inside"] == pytest.approx(120_000)
    assert t["still_inside"] < 100 and t["overflow"] == 0 and r.summary == "Nothing overflows in this storm."


def test_a_basin_spills_what_does_not_fit(tmp_path):
    # Nothing leaves through the outlet, so of 120,000 m3 a basin for 50,000 spills the rest.
    r = ask(tmp_path, rain=RAIN, catchments=AREA.replace("brook", "pond"), channels=BROOK, basins="basin,volume,release,to\npond,50000,0,brook\n")
    pond = next(p for p in r.solution["places"] if p["place"] == "pond")
    assert pond["overflow"] == pytest.approx(70_000, abs=5) and r.solution["totals"]["still_inside"] == pytest.approx(50_000, abs=100)


def test_it_takes_the_cheapest_measures_that_hold(tmp_path):
    # The brook peaks between 11 and 14 m3/s, so 10 more are enough, and 1 + 1 more are not.
    peak = ask(tmp_path, rain=RAIN, catchments=AREA, channels=BROOK).solution["places"][0]["peak"]
    assert 8 < peak < 20
    small, tables = peak / 2, {"rain": RAIN, "catchments": AREA, "channels": BROOK.replace("100", f"{peak / 2:.3f}")}
    measures = f"measure,cost,element,column,change\na,50,brook,capacity,{small * 0.6:.3f}\nb,45,brook,capacity,{small * 0.6:.3f}\nc,100,brook,capacity,{small * 1.1:.3f}\nd,10,brook,capacity,{small * 0.1:.3f}\n"
    r = ask(tmp_path, measures=measures, **tables)
    assert r.status == "solved" and [m["measure"] for m in r.solution["measures"]] == ["a", "b"] and r.metrics["overflow"] == 0
    assert r.baseline["cost"] == 100
    tight = ask(tmp_path, ["budget <= 60", "overflow <= 10"], measures=measures, **tables)
    assert tight.status == "infeasible" and "It would take 95" in tight.summary
    assert ask(tmp_path, ["budget <= 60"], measures=measures, **tables).metrics["overflow"] > 10


def test_files_with_mistakes_are_asked_about(tmp_path):
    tables = {"rain": RAIN, "catchments": AREA, "channels": BROOK}
    assert "equally long" in ask(tmp_path, **{**tables, "rain": RAIN + "9,1\n"}).questions[0]
    assert "circle" in ask(tmp_path, **{**tables, "channels": BROOK.replace("100,", "100,ditch") + "ditch,1,5,brook\n"}).questions[0]
    assert "no channel or basin" in ask(tmp_path, **{**tables, "catchments": AREA.replace("brook", "lake")}).questions[0]
    assert "curve_number" in ask(tmp_path, **{**tables, "catchments": AREA.replace("100", "120")}).questions[0]
    assert "no volume" in ask(tmp_path, measures="measure,element,column,change\na,brook,volume,3\n", **tables).questions[0]
