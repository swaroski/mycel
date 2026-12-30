import copy
import itertools
import json
import random

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("pyvrp")
EXAMPLE = BUILTIN / "routing" / "example" / "problem.yaml"
solver = Solver.load("vehicle-router")


def write(folder, stops, vehicles="vehicle,capacity\nvan,100\n", **more):
    (folder / "stops.csv").write_text(stops)
    (folder / "vehicles.csv").write_text(vehicles)
    files = {"stops": str(folder / "stops.csv"), "vehicles": str(folder / "vehicles.csv")}
    if "distances" in more:
        (folder / "distances.csv").write_text(more.pop("distances"))
        files["distances"] = str(folder / "distances.csv")
    return Problem(datasets=files, **more)


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["stops_served"] == 1 and not r.metrics["time_limited"]
    assert solver.solve(problem).solution == r.solution
    fewest = next(a for a in r.alternatives if a.name == "fewest vehicles")
    assert fewest.verified and fewest.metrics["vehicles_used"] <= r.metrics["vehicles_used"]
    assert r.metrics["cost"] <= min(fewest.metrics["cost"], r.baseline["cost"])


def test_the_checker_catches_a_changed_plan(example):
    problem, r = example
    params = solver.params(problem)

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, params, s) if not c.passed}

    visits = lambda s: s["visits"]  # noqa: E731
    assert failed(lambda s: None) == set()
    assert "every_stop" in failed(lambda s: visits(s).pop())
    assert "every_stop" in failed(lambda s: visits(s).append(dict(visits(s)[0], order=99)))
    assert "windows" in failed(lambda s: visits(s)[3].update(service_begins="06:00:00"))
    assert "shifts" in failed(lambda s: s["routes"][0].update(leaves="05:00:00"))
    assert "route_length" in failed(lambda s: s["routes"][0].update(leaves="08:00:00", back="16:00:00"))
    assert "totals" in failed(lambda s: s["totals"].update(cost=1.0))
    assert "totals" in failed(lambda s: s["routes"][0].update(distance_km=1.0))
    one = r.solution["routes"][0]["vehicle"]
    assert "capacity" in failed(lambda s: [v.update(vehicle=one) for v in visits(s)])


@pytest.mark.parametrize("seed", range(4))
def test_matches_every_order_tried_by_hand(tmp_path, seed):
    """Six stops, one vehicle, one-way roads and windows: all 720 orders are tried."""
    r = random.Random(seed)
    names = ["depot", *"abcdef"]
    road = {(a, b): (r.randint(2, 30), r.randint(5, 40)) for a in names for b in names if a != b}
    window = {n: (lo := r.randint(0, 120), lo + r.randint(90, 240)) for n in names[1:]}
    clock = lambda m: f"{8 + m // 60:02}:{m % 60:02}"  # noqa: E731
    best = None
    for order in itertools.permutations(names[1:]):
        now, km, at = 0, 0, "depot"
        for n in order:
            now = max(now + road[at, n][1] + (5 if at != "depot" else 0), window[n][0])
            km, at = km + road[at, n][0], n
            if now > window[n][1]:
                break
        else:
            km += road[at, "depot"][0]
            best = km if best is None else min(best, km)
    problem = write(
        tmp_path, "stop,earliest,latest,service_minutes\ndepot,,,\n" + "".join(f"{n},{clock(a)},{clock(b)},5\n" for n, (a, b) in window.items()),
        "vehicle,capacity,start\nvan,1,08:00\n", distances="from,to,km,minutes\n" + "".join(f"{a},{b},{k},{m}\n" for (a, b), (k, m) in road.items()),
    )
    found = solver.solve(problem, time_limit=4)
    if best is None:
        assert found.status != "solved"
    else:
        assert (found.status, found.metrics["distance_km"]) == ("solved", best)


AROUND = "stop,lat,lon,demand,earliest,latest\ndepot,52.0,5.0,,,\na,52.01,5.0,60,,\nb,52.02,5.0,60,,\n"


def test_what_arithmetic_rules_out_is_infeasible(tmp_path):
    r = solver.solve(write(tmp_path, AROUND))
    assert r.status == "infeasible" and "120" in r.summary
    r = solver.solve(write(tmp_path, AROUND + "far,55.0,5.0,1,,00:30\n", "vehicle,capacity,count\nvan,100,3\n"))
    assert r.status == "infeasible" and r.solution["cannot_be_served"] == ["far"]


def test_a_stop_left_out_is_named_and_never_called_solved(tmp_path):
    # Each fits alone, and one van cannot be at both within the same minute.
    stops = "stop,lat,lon,earliest,latest\ndepot,52.0,5.0,,\na,52.2,5.0,10:00,10:01\nb,51.8,5.0,10:00,10:01\n"
    r = solver.solve(write(tmp_path, stops), time_limit=2)
    assert r.status == "unverified" and len(r.solution["left_out"]) == 1
    assert any("does not prove there is none" in f.text for f in r.findings)


def test_fleet_costs_decide_the_plan(tmp_path):
    fleet = "vehicle,capacity,cost_per_km,fixed_cost\nbig,200,1,{}\nsmall 1,60,1,0\nsmall 2,60,1,0\n"
    assert solver.solve(write(tmp_path, AROUND, fleet.format(0)), time_limit=4).metrics["vehicles_used"] == 1
    dear = write(tmp_path, AROUND, fleet.format(500), parameters={"priority": "cheapest"})
    assert solver.solve(dear, time_limit=4).metrics["vehicles_used"] == 2
    few = dear.model_copy(update={"parameters": {"priority": "fewest_vehicles"}})
    assert solver.solve(few, time_limit=4).metrics["vehicles_used"] == 1


def test_bad_input_is_asked_about(tmp_path):
    def asked(*a, **k):
        r = solver.solve(write(tmp_path, *a, **k))
        assert r.status == "needs_input"
        return " ".join(r.questions)

    assert "name depot" in asked("stop,lat,lon\na,1,1\nb,2,2\n")
    assert "there twice" in asked("stop,lat,lon\ndepot,1,1\na,1,1\na,2,2\n")
    assert "needs lat and lon" in asked("stop,lat,lon\ndepot,1,1\na,,\n")
    assert "between -90 and 90" in asked("stop,lat,lon\ndepot,1,1\na,520,5\n")
    assert "past midnight" in asked(AROUND, "vehicle,capacity,start,end\nvan,9,22:00,06:00\n")
    assert "from depot to b" in asked(AROUND, distances="from,to,km,minutes\ndepot,a,1,1\na,depot,1,1\n")


def test_instance_file(tmp_path):
    file = tmp_path / "tiny.vrp"
    file.write_text("NAME : tiny\nTYPE : CVRP\nDIMENSION : 4\nEDGE_WEIGHT_TYPE : EUC_2D\nCAPACITY : 2\nNODE_COORD_SECTION\n1 0 0\n2 0 3\n3 4 3\n4 0 -5\nDEMAND_SECTION\n1 0\n2 1\n3 1\n4 2\nDEPOT_SECTION\n1\n-1\nEOF\n")
    r = solver.solve(Problem(datasets={"vrplib": str(file)}), time_limit=4)
    # By hand: 3 + 4 + 5 for the first two stops together, 5 + 5 for the last.
    assert r.status == "solved" and r.metrics["cost"] == 22
    bad = json.loads(json.dumps(r.solution))
    bad["visits"][0]["stop"] = "9"
    assert not all(c.passed for c in solver.check(Problem(datasets={"vrplib": str(file)}), None, bad))
