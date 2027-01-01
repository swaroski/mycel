import copy
import datetime as dt

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

EXAMPLE = BUILTIN / "campaigns" / "example" / "problem.yaml"
solver = Solver.load("campaign-budget")


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, campaigns, weeks=12, about="", constraints=(), **parameters):
    """`campaigns` maps a name to a and b of conversions = a x spend^b, and its usual spend."""
    rows = [f"{dt.date(2026, 1, 4) + dt.timedelta(7 * w)},{n},{u * (0.7 + 0.6 * ((w * 5) % 7) / 6):.2f},{a * (u * (0.7 + 0.6 * ((w * 5) % 7) / 6)) ** b:.3f}" for w in range(weeks) for n, (a, b, u) in campaigns.items()]
    (folder / "r.csv").write_text("date,campaign,spend,conversions\n" + "\n".join(rows))
    (folder / "c.csv").write_text(about or "campaign,value\n" + "".join(f"{n},10\n" for n in campaigns))
    return solver.solve(Problem(datasets={"results": str(folder / "r.csv"), "campaigns": str(folder / "c.csv")}, constraints=list(constraints), parameters=parameters))


def test_example_finds_what_was_planted(example):
    _, r = example
    s = r.solution
    assert r.status == "solved" and {x["campaign"] for x in s["losing"]} == {"social chair", "video desk"}
    assert [(x["campaign"], x["stock"]) for x in s["unsellable"]] == [("search lamp", 0)]
    plan = {p["campaign"]: p for p in s["plan"]}
    assert plan["search lamp"]["plan"] == 0 and plan["social chair"]["change"] < 0 < plan["search chair"]["change"] and plan["social brand"]["plan"] >= 300
    assert r.metrics["spend"] <= r.metrics["budget"] and 0 < r.metrics["gain_low"] < r.metrics["gain"] < r.metrics["gain_high"]
    assert {p.kind: p.certainty for p in r.problems} == {"campaign_loses_money": "confirmed", "ad_without_stock": "confirmed", "budget_shift": "opportunity"}


def test_the_checker_catches_a_changed_answer(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False}

    assert failed(lambda s: None) == set()
    assert "limits" in failed(lambda s: s["plan"][-1].update(plan=99999)) and "limits" in failed(lambda s: s["plan"].pop())
    assert "past" in failed(lambda s: s["losing"].pop()) and "past" in failed(lambda s: s.update(unsellable=[])) and "past" in failed(lambda s: s["plan"][0].update(now=1))
    assert "best" in failed(lambda s: [p.update(plan=p["now"]) for p in s["plan"]]) and "best" in failed(lambda s: s["plan"][1].update(curve=[9.0, 0.5]))
    assert "gain_range" in failed(lambda s: s.update(range=[-5, 9]))


def test_money_moves_until_the_last_unit_earns_the_same(tmp_path):
    r = ask(tmp_path, {"flat": (4, 0.5, 400), "steep": (1.2, 0.7, 400)}, change_percent=90)
    s = {p["campaign"]: p for p in r.solution["plan"]}
    last = [p["value"] * p["curve"][0] * p["curve"][1] * p["plan"] ** (p["curve"][1] - 1) for p in s.values() if p["least"] < p["plan"] < p["most"]]
    assert r.status == "solved" and len(last) == 2 and last[0] == pytest.approx(last[1], rel=0.01)
    less = ask(tmp_path, {"flat": (4, 0.5, 400), "steep": (1.2, 0.7, 400)}, constraints=["budget <= 500"], change_percent=90)
    assert less.status == "solved" and less.metrics["spend"] <= 500.01
    assert ask(tmp_path, {"flat": (4, 0.5, 400)}, constraints=["budget <= 100"]).status == "infeasible"


def test_what_it_refuses(tmp_path):
    one = {"a": (1, 0.5, 100)}
    assert "takes 8" in ask(tmp_path, one, weeks=5).questions[0]
    assert "one conversion earns" in ask(tmp_path, one, about="campaign,product\na,chair\n").questions[0]
    assert "does not have" in ask(tmp_path, one, about="campaign,value\nb,3\na,2\n").questions[0]
    assert "above its most" in ask(tmp_path, one, about="campaign,value,least,most\na,3,90,20\n").questions[0]
