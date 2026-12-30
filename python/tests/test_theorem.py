import pytest

from mycel import Problem, Solver, compute
from mycel.core import BUILTIN

if not compute.available("lean"):
    pytest.skip("Lean 4 is not installed", allow_module_level=True)

ASKED = """def twice (n : Nat) : Nat := n + n
theorem twice_is_two (n : Nat) : twice n = 2 * n := sorry
namespace Deep
theorem order (a b : Nat) (h : a < b) : a + 1 ≤ b := sorry
end Deep
"""
RIGHT = ASKED.replace("2 * n := sorry", "2 * n := by unfold twice; omega").replace("≤ b := sorry", "≤ b := h")
solver = Solver.load("theorem-prover")


def ask(folder, proofs=None, statements=ASKED):
    (folder / "s.lean").write_text(statements)
    sent = {"statements": str(folder / "s.lean")}
    if proofs is not None:
        (folder / "p.lean").write_text(proofs)
        sent["proofs"] = str(folder / "p.lean")
    return solver.solve(Problem(datasets=sent), time_limit=30)


def test_the_example_is_proved_and_repeats():
    problem = Problem.from_file(BUILTIN / "theorem" / "example" / "problem.yaml")
    r = solver.solve(problem)
    assert r.status == "solved" and r.metrics["proved"] == 4 and all(c.passed for c in r.verification)
    assert solver.solve(problem).solution == r.solution


def test_a_false_statement_stays_open(tmp_path):
    r = ask(tmp_path, statements="theorem no (n : Nat) : n < 5 := sorry\ntheorem yes (n : Nat) : n < n + 1 := sorry\n")
    assert r.status != "solved" and [t["proved"] for t in r.solution["theorems"]] == [False, True]
    assert [c.name for c in r.verification if not c.passed] == ["complete"]


def test_a_right_proof_with_a_lemma_of_its_own_is_accepted(tmp_path):
    assert ask(tmp_path, RIGHT).status == "solved"
    own = RIGHT.replace("theorem twice_is", "theorem helper (n : Nat) : n + n = 2 * n := by omega\ntheorem twice_is").replace("by unfold twice; omega", "helper n")
    assert ask(tmp_path, own).status == "solved"
    # What the asker assumes is theirs to assume.
    assumed = "axiom Rain : Prop\naxiom it_rains : Rain\ntheorem wet : Rain := sorry\n"
    assert ask(tmp_path, assumed.replace("sorry", "it_rains"), assumed).status == "solved"


@pytest.mark.parametrize(
    "proofs, by",
    [
        (RIGHT.replace("by unfold twice; omega", "sorry"), "complete"),
        (RIGHT.replace("≤ b := h", "≥ b ∨ True := .inr trivial"), "same_statements"),
        (RIGHT.replace("twice n = 2 * n := by unfold twice; omega", "twice n = twice n := rfl"), "same_statements"),
        # The words are the same, and the definition below them is another one.
        (RIGHT.replace("Nat := n + n", "Nat := 2 * n"), "same_statements"),
        (RIGHT.replace("theorem twice", "local instance (priority := 9999) : HAdd Nat Nat Nat := ⟨fun a _ => a⟩\ntheorem twice").replace("≤ b := h", "≤ b := Nat.le_of_lt h"), "same_statements"),
        (RIGHT.replace("theorem twice", "axiom cheat : False\ntheorem twice").replace("≤ b := h", "≤ b := cheat.elim"), "axioms"),
        (RIGHT.replace("theorem order", "axiom order").replace(" := h", ""), "same_statements"),
        (RIGHT.replace("≤ b := h", "≤ b := by decide"), "compiles"),
    ],
)
def test_the_checker_refuses_what_is_not_a_proof(tmp_path, proofs, by):
    r = ask(tmp_path, proofs)
    assert r.status != "solved" and by in [c.name for c in r.verification if not c.passed], r.verification


@pytest.mark.parametrize("line", ['#eval IO.FS.writeFile "x" "y"', "import Lean", "macro \"x\" : term => `(1)", "example : 2 = 2 := by native_decide", "import Mathlib.Tactic", "set_option debug.skipKernelTC true"])
def test_files_that_would_run_code_are_not_opened(tmp_path, line):
    r = ask(tmp_path, line + "\n" + RIGHT)
    assert r.status == "needs_input" and "proofs" in r.questions[0]


def test_it_says_what_is_wrong_with_the_statements(tmp_path):
    assert "line 1" in ask(tmp_path, statements="theorem a : 1 + = 2 := sorry").questions[0]
    assert "no theorem" in ask(tmp_path, statements="def a := 1").questions[0]
