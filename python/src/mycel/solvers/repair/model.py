"""Finds a small change to a Python project that makes its failing tests pass.
Lines that failing tests use and passing tests do not come first. On those it
tries one small edit after another and runs the tests on each."""

from __future__ import annotations

import ast
import math
import shutil
import stat
import time
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from mycel.core import NeedsInput, TooLarge
from mycel.skills.execution import Runner

MAX_FILES, MAX_BYTES = 5000, 100 << 20
AT_ONCE, FURTHER = 8, 60  # further edits to try once one has passed


@dataclass(frozen=True)
class Edit:
    file: str
    line: int
    old: str  # whole lines
    new: str
    what: str


def unpack(archive: str, into: Path) -> None:
    """Takes plain files only, and only below `into`."""
    try:
        with zipfile.ZipFile(archive) as z:
            its = [i for i in z.infolist() if not i.is_dir()]
            if len(its) > MAX_FILES or sum(i.file_size for i in its) > MAX_BYTES:
                raise TooLarge(f"The project has more than {MAX_FILES:,} files or {MAX_BYTES >> 20} MB. Send the part with the fault and its tests.")
            for i in its:
                path = PurePosixPath(i.filename)
                if path.is_absolute() or ".." in path.parts or "\\" in i.filename or stat.S_ISLNK(i.external_attr >> 16):
                    raise NeedsInput(f"{i.filename!r} in the zip file points outside of it.")
                if "__pycache__" in path.parts or ".git" in path.parts:
                    continue
                target = into.joinpath(*path.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as source, target.open("wb") as out:
                    shutil.copyfileobj(source, out)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
        raise NeedsInput(f"code: this is not a zip file that can be read ({e}).") from None


def is_test(name: str) -> bool:
    path = PurePosixPath(name)
    return path.name.startswith("test_") or path.name.endswith("_test.py") or path.name == "conftest.py" or any(p in ("test", "tests", "testing") for p in path.parts[:-1])


def suspicion(run: dict) -> dict[tuple[str, int], float]:
    """Ochiai's measure for every line: 1 where all failing tests pass by and no other."""
    bad, good = defaultdict(int), defaultdict(int)
    failing = sum(o == "failed" for t, o in run["outcome"].items() if t in run["lines"])
    for test, files in run["lines"].items():
        count = bad if run["outcome"].get(test) == "failed" else good
        for name, lines in files:
            for line in lines:
                count[name, line] += 1
    return {at: n / math.sqrt(failing * (n + good[at])) for at, n in bad.items() if not is_test(at[0])}


SWAPS: dict[type, tuple[type, ...]] = {
    ast.Lt: (ast.LtE, ast.Gt, ast.GtE), ast.LtE: (ast.Lt, ast.GtE, ast.Gt), ast.Gt: (ast.GtE, ast.Lt, ast.LtE), ast.GtE: (ast.Gt, ast.LtE, ast.Lt),
    ast.Eq: (ast.NotEq,), ast.NotEq: (ast.Eq,), ast.Is: (ast.IsNot,), ast.IsNot: (ast.Is,), ast.In: (ast.NotIn,), ast.NotIn: (ast.In,),
    ast.Add: (ast.Sub, ast.Mult), ast.Sub: (ast.Add,), ast.Mult: (ast.Add, ast.Div, ast.Pow), ast.Div: (ast.FloorDiv, ast.Mult), ast.FloorDiv: (ast.Div, ast.Mod), ast.Mod: (ast.FloorDiv,),
    ast.BitAnd: (ast.BitOr, ast.BitXor), ast.BitOr: (ast.BitAnd, ast.BitXor), ast.BitXor: (ast.BitAnd, ast.BitOr), ast.LShift: (ast.RShift,), ast.RShift: (ast.LShift,),
    ast.And: (ast.Or,), ast.Or: (ast.And,),
}


def _variants(node: ast.AST, names: list[str], functions: list[str]) -> Iterator[tuple[int, str, str]]:
    """How far from usual an edit is, the new text of the node, and words for it."""
    text = ast.unparse
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        a, b = node.left, node.comparators[0]
        for op in SWAPS.get(type(node.ops[0]), ()):
            yield 0, text(ast.Compare(a, [op()], [b])), "another comparison"
        for by in (ast.Add(), ast.Sub()):
            yield 2, text(ast.Compare(a, node.ops, [ast.BinOp(b, by, ast.Constant(1))])), "a limit moved by one"
    if isinstance(node, ast.BinOp):
        for op in SWAPS.get(type(node.op), ()):
            yield 0, f"({text(ast.BinOp(node.left, op(), node.right))})", "another operator"
        yield 1, f"({text(ast.BinOp(node.right, node.op, node.left))})", "its two sides swapped"
        yield 2, text(node.left), "the right side dropped"
        yield 2, text(node.right), "the left side dropped"
    if isinstance(node, ast.BoolOp):
        yield 0, f"({text(ast.BoolOp(SWAPS[type(node.op)][0](), node.values))})", "and for or"
        for v in node.values:
            yield 1, text(ast.BoolOp(node.op, rest) if len(rest := [x for x in node.values if x is not v]) > 1 else rest[0]), "a condition dropped"
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
        yield 0, text(node.operand), "a sign or a not dropped"
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            yield 0, str(not node.value), "the other truth value"
        elif isinstance(node.value, (int, float)):
            for v in dict.fromkeys((node.value + 1, node.value - 1, 0, 1)):
                if v != node.value:
                    yield 1, text(ast.Constant(v)) if v >= 0 else f"({v})", "another number"
        elif node.value is None or node.value == "":
            return
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        for other in functions if node.id in functions else names:
            if other != node.id:
                yield 2, other, "another name"
    if isinstance(node, ast.Call):
        f, args = node.func, node.args
        if isinstance(f, ast.Attribute) and not args and not node.keywords:
            yield 3, text(f.value), "a call dropped"
        for i in range(len(args) - 1):
            swapped = [*args[:i], args[i + 1], args[i], *args[i + 2:]]
            yield 1, text(ast.Call(f, swapped, node.keywords)), "two arguments swapped"
        if len(args) == 1 and not node.keywords and not isinstance(args[0], ast.Starred):
            yield 2, text(args[0]), "a call dropped"
    if isinstance(node, (ast.Name, ast.Subscript, ast.Call, ast.Attribute)) and isinstance(getattr(node, "ctx", ast.Load()), ast.Load):
        for by in ("+", "-"):
            yield 3, f"({text(node)} {by} 1)", "one more or one less"
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
        if isinstance(node.slice, ast.Slice):
            s = node.slice
            for low in ([None] if s.lower else [ast.Constant(1)]):
                yield 2, text(ast.Subscript(node.value, ast.Slice(low, s.upper, s.step), node.ctx)), "another start of a slice"
            if s.upper:
                yield 2, text(ast.Subscript(node.value, ast.Slice(s.lower, None, s.step), node.ctx)), "a slice to the end"
                for by in (ast.Add(), ast.Sub()):
                    yield 2, text(ast.Subscript(node.value, ast.Slice(s.lower, ast.BinOp(s.upper, by, ast.Constant(1)), s.step), node.ctx)), "another end of a slice"


def _statements(node: ast.stmt, names: list[str], functions: list[str]) -> Iterator[tuple[int, ast.stmt | None, str]]:
    if isinstance(node, (ast.If, ast.While)):
        changed = lambda test: type(node)(test, node.body, node.orelse)  # noqa: E731
        yield 1, changed(ast.UnaryOp(ast.Not(), node.test)), "a condition turned round"
        for n in names:
            yield 3, changed(ast.BoolOp(ast.And(), [node.test, ast.Name(n)])), "one more condition"
            yield 3, changed(ast.BoolOp(ast.Or(), [ast.UnaryOp(ast.Not(), ast.Name(n)), node.test])), "one more condition"
    if isinstance(node, ast.AugAssign):
        for op in SWAPS.get(type(node.op), ()):
            yield 0, ast.AugAssign(node.target, op(), node.value), "another operator"
        yield 1, ast.Assign([node.target], node.value, lineno=0), "= for a running total"
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], (ast.Name, ast.Subscript, ast.Attribute)):
        t = node.targets[0]
        yield 1, ast.AugAssign(t, ast.Add(), node.value), "a running total for ="
        for f in ("max", "min"):
            yield 3, ast.Assign([t], ast.Call(ast.Name(f), [ast.parse(ast.unparse(t), mode="eval").body, node.value], []), lineno=0), f"the {f} of old and new"
    if isinstance(node, ast.Return) and node.value is not None:
        for n in names:
            yield 3, ast.Return(ast.Name(n)), "another result"
    if isinstance(node, (ast.Expr, ast.Assign, ast.AugAssign, ast.Continue, ast.Break)):
        yield 3, None, "a statement dropped"


def _whole_lines(source: list[bytes], node: ast.AST, new: str) -> tuple[int, str, str]:
    """The lines a node stands on, before and after its text is replaced."""
    first, last = node.lineno - 1, node.end_lineno - 1
    old = b"".join(source[first : last + 1])
    end = len(old) - len(source[last]) + node.end_col_offset
    return first + 1, old.decode(), (old[: node.col_offset] + new.encode() + old[end:]).decode()


def edits(file: str, text: str, score: dict[tuple[str, int], float]) -> Iterator[tuple[tuple, Edit]]:
    """Every small edit to a line that a failing test uses, with its place in the queue."""
    tree, source = ast.parse(text), text.encode().splitlines(keepends=True)
    functions = [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] or [tree]
    seen: set[tuple[int, str]] = set()
    number = 0
    # Inner functions come last, and each node belongs to its innermost one.
    inner = {node: scope for scope in scopes for node in ast.walk(scope)}
    for node, scope in inner.items():
        line = getattr(node, "lineno", None)
        if line is None:
            continue
        # A condition over several lines is as suspect as its first line.
        worst = score.get((file, line), 0.0)
        if not worst:
            continue
        names = list(dict.fromkeys([a.arg for a in ast.walk(scope) if isinstance(a, ast.arg)] + [n.id for n in ast.walk(scope) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]))
        found = []
        if isinstance(node, ast.expr) and not isinstance(node, ast.JoinedStr):
            found = [(rank, _whole_lines(source, node, new), what) for rank, new, what in _variants(node, names, functions)]
        elif isinstance(node, ast.stmt):
            pad = " " * node.col_offset
            for rank, new, what in _statements(node, names, functions):
                if new is not None and isinstance(node, (ast.If, ast.While)):
                    # Only the condition is written anew. The body stays as it is.
                    found.append((rank, _whole_lines(source, node.test, ast.unparse(new.test)), what))
                else:
                    found.append((rank, _whole_lines(source, node, "pass" if new is None else ast.unparse(ast.fix_missing_locations(new)).replace("\n", "\n" + pad)), what))
        for rank, (at, old, new), what in found:
            if old == new or (at, new) in seen:
                continue
            seen.add((at, new))
            try:
                ast.parse("".join([*(s.decode() for s in source[: at - 1]), new, *(s.decode() for s in source[at - 1 + old.count("\n") + (not old.endswith("\n")):])]))
            except (SyntaxError, ValueError):
                continue
            number += 1
            yield (-round(worst, 3) + 0.15 * rank, file, number), Edit(file, at, old, new, what)


def applied(text: str, e: Edit) -> str:
    lines = text.splitlines(keepends=True)
    count = len(e.old.splitlines())
    if "".join(lines[e.line - 1 : e.line - 1 + count]) != e.old:
        raise NeedsInput(f"{e.file} line {e.line} is not what the change says it is.")
    return "".join([*lines[: e.line - 1], e.new, *lines[e.line - 1 + count :]])


def search(runner: Runner, texts: dict[str, str], queue: list[Edit], failing: list[str], passing: set[str], whole: float, seconds: float) -> tuple[list[Edit], int, bool]:
    """The edits that fix every failing test and break none, how many were
    tried, and whether time ran out. The answer does not depend on which
    worker is faster, unless time runs out."""
    end = time.monotonic() + seconds

    def works(e: Edit) -> bool | None:
        if time.monotonic() > end:
            return None
        files = {e.file: applied(texts[e.file], e)}
        first = runner(files, failing, whole, stop=True)
        if not first or any(first["outcome"].get(t) != "passed" for t in failing):
            return False
        every = runner(files, [], whole)
        return bool(every) and "failed" not in every["outcome"].values() and all(every["outcome"].get(t) == "passed" for t in (*failing, *passing))

    good, tried = [], 0
    stop = len(queue)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        while tried < stop:
            batch = queue[tried : min(stop, tried + 4 * AT_ONCE)]
            for i, ok in enumerate(pool.map(works, batch)):
                if ok is None:
                    return good, tried + i, True
                if ok:
                    good.append(batch[i])
                    stop = min(stop, tried + i + FURTHER) if len(good) == 1 else stop
            tried += len(batch)
    return good, tried, False
