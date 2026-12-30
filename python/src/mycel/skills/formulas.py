from __future__ import annotations

import ast
import operator
import re
from collections.abc import Callable
from typing import Any

import numpy as np

from . import skill

LONGEST, NODES, DEPTH, POWER = 2000, 600, 150, 100
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CONSTANTS = {"pi": np.float64(np.pi), "e": np.float64(np.e)}
FUNCTIONS: dict[str, tuple[Callable, int]] = {  # with how many values each takes, 0 for two or more
    **{n: (getattr(np, n), 1) for n in ("sqrt", "exp", "log", "log10", "sin", "cos", "tan", "sinh", "cosh", "tanh", "abs", "sign", "floor", "ceil")},
    "asin": (np.arcsin, 1), "acos": (np.arccos, 1), "atan": (np.arctan, 1), "atan2": (np.arctan2, 2), "min": (np.minimum, 0), "max": (np.maximum, 0),
    "when": (np.where, 3),
}
BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: np.true_divide, ast.Pow: np.power}
COMPARE = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}
Run = Callable[[dict[str, Any]], Any]


@skill("formulas.allowed", "1.0.0")
def allowed(name: str) -> bool:
    """Whether a name can stand for a value in a formula: letters, digits and _, and not the
    name of a function or of pi or e."""
    return bool(NAME.fullmatch(name)) and name not in FUNCTIONS and name not in CONSTANTS and name not in ("and", "or", "not", "if", "else", "in", "is", "lambda", "None", "True", "False")


@skill("formulas.read", "1.0.0")
def read(text: str, known: set[str]) -> tuple[Run, set[str]]:
    """Reads a formula that a person wrote, such as `2 * pi * r^2`, and gives a function that takes
    a table of values by name, and the names that it uses.

    The values can be numbers or numpy arrays. Python's parser reads the text, and only numbers,
    the `known` names, + - * / ^, < <= > >= and the functions above get through. Nothing is
    executed as code. A ValueError says what is wrong, to follow the words `the formula`.
    `when(condition, a, b)` is a where the condition holds and b elsewhere. Work it out inside
    `np.errstate(all="ignore")`: a division by 0 gives inf or nan, for the caller to look for."""
    if len(text) > LONGEST:
        raise ValueError(f"is longer than {LONGEST} characters. Split it into several rows")
    try:
        tree = ast.parse(text.strip().replace("^", "**"), mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise ValueError("cannot be read. Write it like 2 * pi * r * (r + h)") from None
    if sum(1 for _ in ast.walk(tree)) > NODES:
        raise ValueError("has too many parts. Split it into several rows")
    used: set[str] = set()

    def build(node: ast.AST, depth: int = 0) -> Run:
        if depth > DEPTH:
            raise ValueError("is nested too deeply. Split it into several rows")

        def inner(n: ast.AST) -> Run:
            return build(n, depth + 1)

        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            try:
                value = np.float64(node.value)
            except OverflowError:
                raise ValueError("has a number that is too large") from None
            return lambda at: value
        if isinstance(node, ast.Name):
            name = node.id
            if name in known:
                used.add(name)
                return lambda at: at[name]
            if name in CONSTANTS:
                return lambda at: CONSTANTS[name]
            raise ValueError(f"uses {name}, which is not known there. Known are {', '.join(sorted(known)[:20]) or 'no names'}")
        if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
            do, a, b = BINARY[type(node.op)], inner(node.left), inner(node.right)
            if isinstance(node.op, ast.Pow) and not any(isinstance(n, ast.Name) and n.id in known for n in ast.walk(node.right)):
                with np.errstate(all="ignore"):
                    if not abs(b({})) <= POWER:
                        raise ValueError(f"has a power above {POWER}")
            return lambda at: do(a(at), b(at))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            a = inner(node.operand)
            return (lambda at: -a(at)) if isinstance(node.op, ast.USub) else a
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in COMPARE:
            do, a, b = COMPARE[type(node.ops[0])], inner(node.left), inner(node.comparators[0])
            return lambda at: np.float64(1) * do(a(at), b(at))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and not node.keywords:
            do, count = FUNCTIONS[node.func.id]
            if len(node.args) != count if count else len(node.args) < 2:
                raise ValueError(f"gives {node.func.id} {len(node.args)} values, and it takes {count or 'two or more'}")
            parts = [inner(a) for a in node.args]
            if not count:
                return lambda at: do.reduce(np.broadcast_arrays(*(p(at) for p in parts)))
            if node.func.id == "when":
                return lambda at: do(parts[0](at) != 0, parts[1](at), parts[2](at))
            return lambda at: do(*(p(at) for p in parts))
        what = f"calls {node.func.id}, which it does not know" if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) else "has a part that is not allowed"
        raise ValueError(f"{what}. It takes numbers, names, + - * / ^, < <= > >= and {', '.join(FUNCTIONS)}")

    return build(tree), used
