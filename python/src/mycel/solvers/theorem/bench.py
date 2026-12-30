from __future__ import annotations

import random
import tempfile
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = (
    "Statements about whole numbers made from a seed, about half of them false, with Z3 as the judge of which are true, and facts "
    "from textbooks about lists and trees, written for this benchmark. Beside it: Lean's `simp`, the method most proofs start with."
)
AT_ONCE = 2
SEEDS, EACH = 6, 20

_TEXTBOOK = {
    "lists": """
inductive Items | nil | cons (x : Nat) (rest : Items)
def app : Items → Items → Items | .nil, b => b | .cons x a, b => .cons x (app a b)
def len : Items → Nat | .nil => 0 | .cons _ a => len a + 1
def rev : Items → Items | .nil => .nil | .cons x a => app (rev a) (.cons x .nil)
def sum : Items → Nat | .nil => 0 | .cons x a => x + sum a
def double : Items → Items | .nil => .nil | .cons x a => .cons (2 * x) (double a)
def times (n : Nat) : Items → Nat | .nil => 0 | .cons x a => (if x = n then 1 else 0) + times n a
theorem app_nil (a : Items) : app a .nil = a := sorry
theorem app_assoc (a b c : Items) : app (app a b) c = app a (app b c) := sorry
theorem len_app (a b : Items) : len (app a b) = len a + len b := sorry
theorem len_rev (a : Items) : len (rev a) = len a := sorry
theorem rev_app (a b : Items) : rev (app a b) = app (rev b) (rev a) := sorry
theorem rev_rev (a : Items) : rev (rev a) = a := sorry
theorem sum_app (a b : Items) : sum (app a b) = sum a + sum b := sorry
theorem sum_rev (a : Items) : sum (rev a) = sum a := sorry
theorem sum_double (a : Items) : sum (double a) = 2 * sum a := sorry
theorem double_app (a b : Items) : double (app a b) = app (double a) (double b) := sorry
theorem times_app (n : Nat) (a b : Items) : times n (app a b) = times n a + times n b := sorry
theorem times_len (n : Nat) (a : Items) : times n a ≤ len a := sorry
""",
    "trees": """
inductive Tree | leaf | node (l : Tree) (x : Nat) (r : Tree)
def size : Tree → Nat | .leaf => 0 | .node l _ r => size l + size r + 1
def height : Tree → Nat | .leaf => 0 | .node l _ r => max (height l) (height r) + 1
def leaves : Tree → Nat | .leaf => 1 | .node l _ r => leaves l + leaves r
def mirror : Tree → Tree | .leaf => .leaf | .node l x r => .node (mirror r) x (mirror l)
def flat : Tree → List Nat | .leaf => [] | .node l x r => flat l ++ x :: flat r
def total : Tree → Nat | .leaf => 0 | .node l x r => total l + x + total r
theorem mirror_mirror (t : Tree) : mirror (mirror t) = t := sorry
theorem size_mirror (t : Tree) : size (mirror t) = size t := sorry
theorem height_mirror (t : Tree) : height (mirror t) = height t := sorry
theorem leaves_size (t : Tree) : leaves t = size t + 1 := sorry
theorem height_size (t : Tree) : height t ≤ size t := sorry
theorem flat_length (t : Tree) : (flat t).length = size t := sorry
theorem flat_mirror (t : Tree) : flat (mirror t) = (flat t).reverse := sorry
theorem flat_sum (t : Tree) : (flat t).sum = total t := sorry
theorem total_mirror (t : Tree) : total (mirror t) = total t := sorry
theorem size_pow (t : Tree) : size t + 1 ≤ 2 ^ height t := sorry
""",
}


def cases(quick: bool) -> list[str]:
    return [*_TEXTBOOK, *(f"numbers, seed {s}" for s in range(1 if quick else SEEDS))]


def _numbers(seed: int) -> tuple[str, dict[str, bool]]:
    import z3

    rng, text, truth = random.Random(seed), "", {}
    for n in range(EACH * 20):
        kind, names = rng.choice([("Int", "x y"), ("Nat", "x y"), ("Int", "x y z")]), None
        kind, names = kind[0], kind[1].split()
        x = [z3.Int(v) for v in names]

        def relation() -> tuple[str, z3.BoolRef]:
            a, sign, c = [rng.randint(0, 4) for _ in names], rng.choice(["≤", "<", "="]), rng.randint(0, 9)
            b = [rng.randint(0, 4) for _ in names]
            left, right = (" + ".join(f"{k} * {v}" for k, v in zip(ks, names)) for ks in (a, b))
            p, q = sum(k * v for k, v in zip(a, x)), sum(k * v for k, v in zip(b, x)) + c
            return f"{left} {sign} {right} + {c}", {"≤": p <= q, "<": p < q, "=": p == q}[sign]

        given, goal = [relation() for _ in range(rng.randint(1, 3))], relation()
        judge = z3.Solver()
        judge.set(timeout=5000)
        judge.add(*(g[1] for g in given), *([v >= 0 for v in x] if kind == "Nat" else []))
        if judge.check() != z3.sat:
            continue  # nothing fits what is assumed, so everything would follow
        judge.add(z3.Not(goal[1]))
        said = judge.check()
        true = None if said == z3.unknown else said == z3.unsat
        # False ones are far more common, so only as many as there are true ones are kept.
        if true is None or sum(v == true for v in truth.values()) >= EACH // 2:
            continue
        truth[f"t{n}"] = true
        text += f"theorem t{n} ({' '.join(names)} : {kind}) {' '.join(f'(h{i} : {g[0]})' for i, g in enumerate(given))} : {goal[0]} := sorry\n"
        if len(truth) == EACH:
            break
    return text, truth


def run(case: str) -> dict:
    from . import solver as own

    text, truth = _numbers(int(case.rsplit(" ", 1)[1])) if case not in _TEXTBOOK else (_TEXTBOOK[case], {})
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "statements.lean")
        path.write_text(text, "utf-8")
        problem = Problem(datasets={"statements": str(path)})
        r = Solver.load("theorem-prover").solve(problem, time_limit=90)
        data = own.Data(problem, own.Params())
        simple = data.filled({i: (f"(induction {v[0]} <;> simp_all [{', '.join(n for _, n in data.definitions)}]; done)" if data.definitions and (v := data.variables(g)) else "simp_all") for i, g in enumerate(data.open)})
        with tempfile.TemporaryDirectory() as other:
            _, said = own.lean.compiled(simple, Path(other), 60)
        wrong = {line for line, _, how, _ in said if how == "error"}
        lines = {n: simple.count("\n", 0, at) + 1 for at, n in own.theorems(simple)}
    proved = {t["name"] for t in r.solution["theorems"] if t["proved"]}
    names = [t["name"] for t in r.solution["theorems"]]
    true = [n for n in names if truth.get(n, True)]
    return {
        "true": len(true), "proved": len(proved & set(true)), "simp_alone": sum(lines[n] not in wrong for n in true),
        "false": len(names) - len(true), "false_proved": len(proved - set(true)),
        "other_checks_passed": all(c.passed for c in r.verification if c.name != "complete"), "seconds": r.record["seconds"],
    }


def summary(rows: list[dict]) -> dict:
    out = {k: sum(r[k] for r in rows) for k in ("true", "proved", "simp_alone", "false", "false_proved")}
    return {**out, "other_checks_passed": all(r["other_checks_passed"] for r in rows)}
