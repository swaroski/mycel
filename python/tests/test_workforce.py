import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "workforce" / "example" / "problem.yaml"


def files(folder, staff, demand, requests=""):
    (folder / "staff.csv").write_text(staff)
    (folder / "shifts.csv").write_text("shift,start,end\nDay,08:00,16:00\nNight,22:00,06:00\n")
    (folder / "demand.csv").write_text("date,shift,needed\n" + demand)
    out = {r: str(folder / f"{r}.csv") for r in ("staff", "shifts", "demand")}
    if requests:
        (folder / "requests.csv").write_text("name,date,want,weight\n" + requests)
        out["requests"] = str(folder / "requests.csv")
    return out


@pytest.fixture(scope="module")
def solved():
    result = Solver.load("workforce-scheduler").solve(Problem.from_file(EXAMPLE), time_limit=45)
    assert result.status == "solved", result.summary
    return result


def test_example_is_filled_and_beats_the_greedy_roster(solved):
    assert solved.metrics["coverage"] == 1
    assert solved.metrics["request_penalty"] <= solved.baseline["request_penalty"]
    options = {c.name: c.metrics for c in solved.alternatives} | {solved.metrics["candidate"]: solved.metrics}
    assert options.keys() == {"balanced", "cheapest", "fairest"}
    if all(m["proven_optimal"] for m in options.values()):
        assert min(options, key=lambda n: options[n]["labor_cost"]) == "cheapest"
        assert min(options, key=lambda n: options[n]["unpopular_spread"]) == "fairest"


@pytest.mark.parametrize("break_it, noticed", [
    (lambda a: a.pop(), "coverage"),
    (lambda a: a.append({**a[0]}), "one_shift_a_day"),
    (lambda a: a[0].update(name="Nobody"), "people"),
    (lambda a: next(x for x in a if x["skill"] == "senior").update(name="Bilal Haddad"), "skills"),
    (lambda a: a.append({"name": "Dev Patel", "date": "2026-02-06", "shift": "Early", "skill": "nurse"}), "unavailable"),
])
def test_the_checker_catches_a_broken_roster(solved, break_it, noticed):
    solver, problem = Solver.load("workforce-scheduler"), Problem.from_file(EXAMPLE)
    solution = {**solved.solution, "assignments": [dict(a) for a in solved.solution["assignments"]]}
    break_it(solution["assignments"])
    failed = {c.name for c in solver.check(problem, solver.params(problem), solution) if not c.passed}
    assert noticed in failed and "totals" in failed or noticed in ("skills", "people") and noticed in failed


def test_an_impossible_roster_says_what_is_short_and_what_to_relax(tmp_path):
    # Two people cannot cover two nights and the days after them with 11 hours of rest.
    data = files(tmp_path, "name\nAnn\nBob\n", "2026-03-02,Night,2\n2026-03-03,Day,1\n")
    result = Solver.load("workforce-scheduler").solve(Problem(datasets=data), time_limit=10)
    assert result.status == "infeasible" and result.solution["short_by_at_least"] == 1
    assert "rest between shifts" in result.summary
    assert result.verification[0].passed is True
    rested = Solver.load("workforce-scheduler").solve(Problem(datasets=data, constraints=["min_rest_hours >= 2"]), time_limit=10)
    assert rested.status == "solved"
    partial = Solver.load("workforce-scheduler").solve(Problem(datasets=data, constraints=["coverage >= 60%"]), time_limit=10)
    assert partial.status == "solved" and partial.solution["totals"]["filled"] == 2


def test_minimum_runs_are_kept_inside_the_period(tmp_path):
    days = "".join(f"2026-03-{d:02d},Day,1\n" for d in range(2, 9))
    wishes = "Ann,2026-03-04,off,5\nBob,2026-03-05,off,5\nAnn,2026-03-06,off,5\n"

    def effort(rules):
        result = Solver.load("workforce-scheduler").solve(Problem(datasets=files(tmp_path, rules, days, wishes)), time_limit=10)
        assert result.status == "solved"
        return result.metrics["request_penalty"]

    # The three wishes leave Ann the 5th alone, between two days off. A run of
    # two there breaks one of them, whoever gives way.
    assert effort("name\nAnn\nBob\n") == 0
    assert effort("name,min_consecutive_days,min_days_off\nAnn,2,2\nBob,2,2\n") == 5


def test_bad_inputs_are_questions(tmp_path):
    data = files(tmp_path, "name\nAnn\nAnn\n", "2026-03-02,Evening,1\n")
    result = Solver.load("workforce-scheduler").solve(Problem(datasets=data))
    assert result.status == "needs_input" and len(result.questions) == 2


def test_the_benchmark_checker_scores_a_known_roster_by_hand(tmp_path):
    (tmp_path / "i.txt").write_text(
        "SECTION_HORIZON\n7\nSECTION_SHIFTS\nD,480,\nN,480,D\nSECTION_STAFF\nA,D=7|N=7,2400,480,5,1,1,1\nB,D=7|N=7,2400,480,5,1,1,1\nSECTION_DAYS_OFF\nA,0\nB,6\n"
        "SECTION_SHIFT_ON_REQUESTS\nA,1,D,3\nSECTION_SHIFT_OFF_REQUESTS\nB,0,D,2\nSECTION_COVER\n0,D,1,100,1\n1,D,1,100,1\n1,N,0,100,1\n"
    )
    solver, problem = Solver.load("workforce-scheduler"), Problem(datasets={"nrp": str(tmp_path / "i.txt")}, parameters={"cross_check_seconds": 5})
    result = solver.solve(problem, time_limit=10)
    # B must break one request on day 0 (2) to avoid an empty place (100); A gets day 1.
    assert result.status == "solved" and result.metrics["penalty"] == 2 and result.metrics["proven_optimal"]
    assert next(c for c in result.verification if c.name == "second_engine").passed is True
    worse = {"assignments": [{"name": "B", "day": 0, "shift": "N"}, {"name": "B", "day": 1, "shift": "D"}, {"name": "A", "day": 0, "shift": "D"}], "totals": {"penalty": 3}}
    failed = {c.name for c in solver.check(problem, solver.params(problem), worse) if c.passed is False}
    assert {"rotation", "days_off"} <= failed


def test_a_sick_person_is_replaced_with_few_changes(solved, tmp_path):
    # Hugo falls ill, so the roster in force has to change, and only as far as needed.
    example = Problem.from_file(EXAMPLE)
    rows = solved.solution["assignments"]
    current = tmp_path / "current.csv"
    current.write_text("name,date,shift,skill\n" + "".join(f"{r['name']},{r['date']},{r['shift']},{r['skill']}\n" for r in rows))
    wishes = tmp_path / "requests.csv"
    ill = sorted({r["date"] for r in rows if r["name"] == "Hugo Berg"})
    assert ill
    kept = [line for line in open(example.datasets["requests"]).read().splitlines() if not line.startswith("Hugo Berg")]
    head = kept[0].split(",")
    wishes.write_text("\n".join([*kept, *(",".join({"name": "Hugo Berg", "date": d, "want": "unavailable"}.get(h, "") for h in head) for d in ill)]) + "\n")
    problem = example.model_copy(update={"datasets": {**example.datasets, "current": str(current), "requests": str(wishes)}})
    result = Solver.load("workforce-scheduler").solve(problem, time_limit=30)
    assert result.status == "solved", result.summary
    assert not [r for r in result.solution["assignments"] if r["name"] == "Hugo Berg" and r["date"] in ill]
    # His days go, and each needs somebody else. A roster made by hand moves far more.
    assert 2 * len(ill) <= result.metrics["changes"] <= 6 * len(ill) < result.baseline["changes"], (len(ill), result.metrics, result.baseline)
    # A plan that says it changes less than it does is caught.
    result.solution["totals"]["changes"] -= 1
    solver = Solver.load("workforce-scheduler")
    assert "changes" in [c.name for c in solver.check(problem, solver.params(problem), result.solution) if not c.passed]
