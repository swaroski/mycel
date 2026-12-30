import math

import pytest

np = pytest.importorskip("numpy")
from mycel.skills import formulas, load  # noqa: E402


def work(text, **at):
    run, used = formulas.read(text, set(at))
    assert used <= set(at)
    with np.errstate(all="ignore"):
        return run(at)


def test_formulas_are_worked_out():
    assert load("formulas.read") is formulas.read
    assert work("2 * pi * r * (r + h)", r=2.0, h=3.0) == pytest.approx(20 * math.pi)
    assert work("-x^2", x=3.0) == -9 and work("2^3^2") == 512 and work("x ** 0.5", x=9.0) == 3
    assert work("max(a, b, 5) - min(a, b)", a=1.0, b=2.0) == 4 and work("atan2(1, 1) * 4 - pi") == 0
    assert work("when(x > 2, x, 0)", x=np.array([1.0, 3.0])).tolist() == [0, 3]
    assert (work("(x >= 1) * 10", x=1.0), work("log(e)")) == (10, 1)
    assert math.isinf(work("1 / x", x=np.float64(0))) and math.isnan(work("sqrt(x)", x=-1.0))
    assert work("x + " * 130 + "x", x=1.0) == 131
    assert formulas.read("a + b", {"a", "b", "c"})[1] == {"a", "b"}


@pytest.mark.parametrize("text, words", [
    ("x.real", "not allowed"), ("().__class__.__bases__", "not allowed"), ("x.__class__()", "not allowed"),
    ("__import__('os')", "calls __import__"), ("open(x)", "calls open"), ("eval(x)", "calls eval"), ("(lambda: 1)()", "not allowed"),
    ("'text'", "not allowed"), ("x[0]", "not allowed"), ("[x for x in x]", "not allowed"), ("x if x else 1", "not allowed"), ("True", "not allowed"), ("1j", "not allowed"),
    ("sin", "uses sin"), ("y + 1", "uses y"), ("sqrt(1, 2)", "takes 1"), ("sqrt(x=1)", "calls sqrt"), ("sqrt(*x)", "not allowed"), ("1 < x < 2", "not allowed"),
    ("9^9^9", "power above"), ("x^101", "power above"), ("x^(-1000)", "power above"), ("x^(10*20)", "power above"), ("9" * 400, "too large"),
    ("x+" * 1100 + "x", "longer than"), ("x+" * 300 + "x", "too many parts"), ("(" * 900 + "x" + ")" * 900, "cannot be read"), ("-" * 1500 + "x", "too many parts|cannot be read"), ("-" * 160 + "x", "nested too deeply"),
    ("x +", "cannot be read"), ("", "cannot be read"), ("x = 1", "cannot be read"), ("x; x", "cannot be read"), ("x\0", "cannot be read"),
])
def test_everything_else_is_refused(text, words):
    with pytest.raises(ValueError, match=words):
        formulas.read(text, {"x"})


def test_names():
    assert formulas.allowed("load_2") and not any(map(formulas.allowed, ("2x", "sin", "pi", "a b", "x.y", "lambda", "", "é")))
