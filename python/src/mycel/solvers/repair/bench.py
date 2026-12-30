from __future__ import annotations

import tempfile
import time
import zipfile
from pathlib import Path
from sys import modules

from mycel.core import Problem, Solver

ABOUT = "30 faults written by hand into 10 small invented programs, some of which need more than one small edit. The solver sees every other test. A fix counts as right only if it also passes the tests it did not see. Easier than real projects, which are larger and have fewer tests."
AT_ONCE = 2  # each uses eight processes

# Name: the right code, faults as (right text, wrong text), and tests as (expression, result).
PROGRAMS: dict[str, tuple[str, list[tuple[str, str]], list[tuple[str, str]]]] = {
    "price": (
        "def price(amount, count, member):\n    total = amount * count\n    if count >= 10:\n        total = total * 0.9\n    if member and total > 20:\n        total -= 5\n    return round(total, 2)\n",
        [("count >= 10", "count > 10"), ("member and total > 20", "member or total > 20"), ("    if member and total > 20:\n        total -= 5\n", "")],
        [("price(2, 10, False)", "18.0"), ("price(1, 10, False)", "9.0"), ("price(3, 9, False)", "27"), ("price(30, 1, False)", "30"), ("price(30, 1, True)", "25"), ("price(50, 1, True)", "45"), ("price(5, 1, True)", "5"), ("price(4, 1, True)", "4")],
    ),
    "average": (
        "def average(values):\n    if not values:\n        return 0\n    total = 0\n    for v in values:\n        total += v\n    return total / len(values)\n",
        [("total += v", "total = v"), ("total / len(values)", "total // len(values)"), ("    if not values:\n        return 0\n", "")],
        [("average([1, 2])", "1.5"), ("average([1, 4])", "2.5"), ("average([])", "0"), ("average(())", "0"), ("average([4, 4, 4])", "4"), ("average([1, 2, 6])", "3")],
    ),
    "overlap": (
        "def overlap(a, b):\n    first = max(a[0], b[0])\n    last = min(a[1], b[1])\n    return max(0, last - first)\n",
        [("max(a[0], b[0])", "min(a[0], b[0])"), ("last - first", "first - last"), ("min(a[1], b[1])", "min(a[1], b[0])")],
        [("overlap((1, 5), (3, 9))", "2"), ("overlap((3, 9), (1, 5))", "2"), ("overlap((1, 2), (4, 5))", "0"), ("overlap((4, 5), (1, 2))", "0"), ("overlap((0, 10), (2, 3))", "1"), ("overlap((2, 4), (0, 10))", "2")],
    ),
    "pages": (
        "def pages(items, size):\n    out = []\n    start = 0\n    while start < len(items):\n        out.append(items[start:start + size])\n        start += size\n    return out\n",
        [("start < len(items)", "start < len(items) - 1"), ("start += size", "start += size + 1"), ("items[start:start + size]", "items[start:size]")],
        [("pages([1, 2, 3], 2)", "[[1, 2], [3]]"), ("pages([1, 2, 3, 4, 5], 2)", "[[1, 2], [3, 4], [5]]"), ("pages([], 3)", "[]"), ("pages([1], 3)", "[[1]]"), ("pages([1, 2, 3, 4], 2)", "[[1, 2], [3, 4]]"), ("pages([7, 8, 9, 6], 1)", "[[7], [8], [9], [6]]")],
    ),
    "find": (
        "def find(values, wanted):\n    low, high = 0, len(values) - 1\n    while low <= high:\n        middle = (low + high) // 2\n        if values[middle] == wanted:\n            return middle\n        if values[middle] < wanted:\n            low = middle + 1\n        else:\n            high = middle - 1\n    return -1\n",
        [("low <= high", "low < high"), ("low = middle + 1", "low = middle"), ("values[middle] < wanted", "values[middle] > wanted")],
        [("find([1, 3, 5], 5)", "2"), ("find([1, 3, 5, 7], 7)", "3"), ("find([1, 3, 5], 1)", "0"), ("find([2, 4], 2)", "0"), ("find([1, 3, 5], 4)", "-1"), ("find([], 4)", "-1"), ("find([4], 4)", "0"), ("find([9], 9)", "0")],
    ),
    "words": (
        "def words(text):\n    counts = {}\n    for word in text.lower().split():\n        word = word.strip('.,')\n        if word:\n            counts[word] = counts.get(word, 0) + 1\n    return counts\n",
        [("counts.get(word, 0) + 1", "counts.get(word, 1) + 1"), ("text.lower().split()", "text.split()"), ("        if word:\n            counts[word]", "        if word not in counts:\n            counts[word]")],
        [("words('a b a')", "{'a': 2, 'b': 1}"), ("words('c c c')", "{'c': 3}"), ("words('The the')", "{'the': 2}"), ("words('Go go GO')", "{'go': 3}"), ("words('one, two.')", "{'one': 1, 'two': 1}"), ("words('one , one')", "{'one': 2}")],
    ),
    "merge": (
        "def merge(a, b):\n    out, i, j = [], 0, 0\n    while i < len(a) and j < len(b):\n        if a[i] <= b[j]:\n            out.append(a[i])\n            i += 1\n        else:\n            out.append(b[j])\n            j += 1\n    return out + a[i:] + b[j:]\n",
        [("a[i] <= b[j]", "a[i] >= b[j]"), ("out + a[i:] + b[j:]", "out + a[i:]"), ("i < len(a) and j < len(b)", "i < len(a) or j < len(b)")],
        [("merge([1, 3], [2, 4])", "[1, 2, 3, 4]"), ("merge([1, 5], [2, 7])", "[1, 2, 5, 7]"), ("merge([], [1])", "[1]"), ("merge([], [3, 4])", "[3, 4]"), ("merge([2], [])", "[2]"), ("merge([5, 6], [])", "[5, 6]")],
    ),
    "account": (
        "class Account:\n    def __init__(self, balance, limit=0):\n        self.balance = balance\n        self.limit = limit\n\n    def take(self, amount):\n        if amount <= 0 or self.balance - amount < -self.limit:\n            return False\n        self.balance -= amount\n        return True\n\n\ndef after(balance, limit, *amounts):\n    account = Account(balance, limit)\n    return [account.take(a) for a in amounts], account.balance\n",
        [("< -self.limit", "<= -self.limit"), ("amount <= 0 or", "amount < 0 or"), ("self.balance -= amount", "self.balance = amount")],
        [("after(10, 0, 10)", "([True], 0)"), ("after(5, 5, 10)", "([True], -5)"), ("after(10, 0, 0)", "([False], 10)"), ("after(3, 1, 0)", "([False], 3)"), ("after(10, 0, 4, 7)", "([True, False], 6)"), ("after(9, 0, 2, 3)", "([True, True], 4)"), ("after(1, 0, -5)", "([False], 1)"), ("after(2, 2, 5)", "([False], 2)")],
    ),
    "leap": (
        "def days(year, month):\n    if month == 2:\n        leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)\n        return 29 if leap else 28\n    return 30 if month in (4, 6, 9, 11) else 31\n",
        [("and (year % 100 != 0 or year % 400 == 0)", ""), ("year % 100 != 0 or", "year % 100 == 0 or"), ("(4, 6, 9, 11)", "(4, 6, 8, 11)")],
        [("days(1900, 2)", "28"), ("days(2100, 2)", "28"), ("days(2000, 2)", "29"), ("days(2400, 2)", "29"), ("days(2024, 2)", "29"), ("days(2028, 2)", "29"), ("days(2023, 2)", "28"), ("days(2025, 2)", "28"), ("days(2024, 9)", "30"), ("days(2023, 9)", "30"), ("days(2024, 8)", "31"), ("days(2023, 8)", "31")],
    ),
    "retry": (
        "def retry(job, times):\n    last = None\n    for attempt in range(times):\n        try:\n            return job(attempt)\n        except ValueError as e:\n            last = str(e)\n    return last\n\n\ndef job(works_at):\n    def run(attempt):\n        if attempt < works_at:\n            raise ValueError(f'failed {attempt}')\n        return 'done'\n    return run\n",
        [("range(times)", "range(1, times)"), ("attempt < works_at", "attempt <= works_at"), ("last = str(e)", "return str(e)")],
        [("retry(job(0), 1)", "'done'"), ("retry(job(0), 2)", "'done'"), ("retry(job(2), 3)", "'done'"), ("retry(job(1), 2)", "'done'"), ("retry(job(5), 2)", "'failed 1'"), ("retry(job(5), 3)", "'failed 2'"), ("retry(job(1), 1)", "'failed 0'"), ("retry(job(3), 1)", "'failed 0'")],
    ),
}


def cases(quick: bool) -> list[str]:
    return [f"{name} {n}" for name, (_, faults, _) in PROGRAMS.items() for n in range(1, len(faults) + 1)][: 6 if quick else None]


def files(name: str, code: str, half: int) -> dict[str, str]:
    """The program with every other test."""
    tests = "".join(f"\n\ndef test_{n}():\n    assert {call} == {result}\n" for n, (call, result) in enumerate(PROGRAMS[name][2]) if n % 2 == half)
    return {f"{name}.py": code, f"test_{name}.py": f"from {name} import *\n{tests}"}


def passes(solver: Solver, its: dict[str, str]) -> bool:
    with tempfile.TemporaryDirectory() as folder:
        for n, t in its.items():
            Path(folder, n).write_text(t)
        runner = modules[type(solver).__module__].model.Runner(Path(folder), 2, 1)
        try:
            ran = runner({}, [], 60)
        finally:
            runner.close()
    return bool(ran and ran["outcome"]) and "failed" not in ran["outcome"].values()


def run(case: str) -> dict:
    began, solver, (name, n) = time.perf_counter(), Solver.load("code-repair"), case.split()
    model = modules[type(solver).__module__].model
    code, faults, _ = PROGRAMS[name]
    right, wrong = faults[int(n) - 1]
    assert code.count(right) == 1 and passes(solver, files(name, code, 0)) and passes(solver, files(name, code, 1)), case
    broken = code.replace(right, wrong)
    with tempfile.TemporaryDirectory() as folder:
        with zipfile.ZipFile(Path(folder, "code.zip"), "w") as z:
            for file, text in files(name, broken, 0).items():
                z.writestr(file, text)
        r = solver.solve(Problem(datasets={"code": str(Path(folder, "code.zip"))}, parameters={"test_seconds": 1}), time_limit=60)
    s = r.solution
    hidden = lambda e: passes(solver, files(name, model.applied(broken, model.Edit(**{k: v for k, v in e.items() if k != "diff"})), 1))  # noqa: E731
    fixed = r.status == "solved"
    first = fixed and hidden(s["edits"][0])
    line = code[: code.index(right)].count("\n") + 1
    return {
        "passes_seen_tests": fixed, "passes_hidden_tests": first, "one_listed_passes_hidden": first or fixed and any(map(hidden, s["others"])),
        "fault_line_in_first_three": any(abs(x["line"] - line) < 1 for x in s["suspects"][:3]), "other_fixes": r.metrics["other_fixes"], "edits_tried": r.metrics["edits_tried"], "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    share = lambda key: f"{sum(r[key] for r in rows)} of {len(rows)}"  # noqa: E731
    return {"passes_the_tests_it_saw": share("passes_seen_tests"), "right_on_hidden_tests_too": share("passes_hidden_tests"), "a_right_one_is_listed": share("one_listed_passes_hidden"), "fault_line_in_first_three": share("fault_line_in_first_three")}
