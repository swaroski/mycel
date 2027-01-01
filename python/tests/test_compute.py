import random
import time
from pathlib import Path

import pytest

from mycel import compute
from mycel.compute import LinearModel

ENGINES = [e for e in ("highs", "cpsat", "scip", "z3") if compute.available(e)]


def knapsack(seed):
    r, m = random.Random(seed), LinearModel()
    for _ in range(12):
        m.var(cost=-r.randint(5, 40))
    for _ in range(3):
        m.add({i: r.randint(1, 20) for i in range(12)}, high=60)
    m.add({0: 1, 1: 1, 2: 1}, low=1, high=1)
    return m


@pytest.mark.parametrize("seed", range(5))
def test_every_engine_finds_the_same_best_value(seed):
    found = {e: knapsack(seed).solve(e, 30) for e in ENGINES}
    assert {f.status for f in found.values()} == {"optimal"}
    assert len({round(f.objective, 6) for f in found.values()}) == 1, found
    assert all(abs(f.bound - f.objective) < 1e-6 for f in found.values())


@pytest.mark.parametrize("engine", ENGINES)
def test_impossible_and_empty_rows(engine):
    m = LinearModel()
    x = m.var(high=5, cost=1)
    m.add({x: 1}, low=6)
    assert m.solve(engine, 10).status == "infeasible"
    m = LinearModel()
    m.var(high=5, cost=1)
    m.add({}, low=1)
    assert m.solve(engine, 10).status == "infeasible"


@pytest.mark.parametrize("engine", [e for e in ENGINES if e != "cpsat"])
def test_fractions(engine):
    m = LinearModel()
    x, y = m.var(high=compute.INF, cost=-1, integer=False), m.var(high=3, cost=-2)
    m.add({x: 0.5, y: 1.5}, high=4)
    found = m.solve(engine, 10)
    # y = 0 leaves x = 8; each y costs three x and gives two.
    assert found.status == "optimal" and abs(found.objective + 8) < 1e-6 and found.values == pytest.approx([8, 0])


def test_a_second_engine_is_another_one():
    assert compute.second("highs") != "highs" and compute.second("highs", ("highs",)) is None


def test_every_engine_has_an_extra_that_installs_it():
    text = (Path(__file__).parents[1] / "pyproject.toml").read_text("utf-8")
    assert all(f"\n{extra} = [" in text for _, extra in compute.ENGINES.values())
    assert not compute.available("no-such-engine")


def test_programs_run_apart_from_their_caller(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET", "x")
    assert compute.execute(["sh", "-c", "read a; echo $a $SECRET; exit 3"], tmp_path, 5, "hello\n") == (3, "hello\n")
    began = time.monotonic()
    assert compute.execute(["sh", "-c", "sleep 30 & sleep 30"], tmp_path, 0.3) == (None, "") and time.monotonic() - began < 5


@pytest.mark.skipif(not compute.available("rust"), reason="Rust is not installed")
def test_a_rust_program_is_built_and_run(tmp_path):
    program = compute.build("use std::io::*; fn main() { let mut s = String::new(); stdin().read_to_string(&mut s).unwrap(); println!(\"{}\", s.split_whitespace().map(|n| n.parse::<u64>().unwrap()).sum::<u64>()); }", tmp_path)
    assert compute.execute([program], tmp_path, 5, "1 2 39") == (0, "42\n")
    with pytest.raises(ValueError, match="does not compile"):
        compute.build("fn main() { x }", tmp_path)


def test_small_costs_are_not_rounded_away():
    # HiGHS stops within 1e-6 of the best, which is most of what is at stake here.
    m = compute.LinearModel()
    x = [m.var(cost=-c * 1e-8) for c in (60, 50, 40, 31)]
    m.add(dict(zip(x, (5, 4, 3, 2.4))), high=7)
    for found in (m.solve("highs"), m.solve_in_turn(10)):
        assert found.status == "optimal" and found.values == [0, 1, 1, 0]
        assert found.objective == pytest.approx(-90e-8) and found.bound == pytest.approx(-90e-8)
