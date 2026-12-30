"""The graph of who uses whom, read from rows or from Python imports, and the
cheapest set of uses that breaks every circle in it."""

from __future__ import annotations

import ast
import time
import zipfile
from collections import defaultdict, deque
from pathlib import PurePosixPath

from mycel import compute
from mycel.core import NeedsInput, Problem, TooLarge
from mycel.skills import tables
from mycel.skills.graphs import circles, follow, shortest

MOST, MAX_BYTES = 5000, 100 << 20
Edge = tuple[str, str]


def _positive(raw: str) -> int:
    n = tables.whole(raw)
    if n < 1:
        raise ValueError(f"{raw!r} is not 1 or more")
    return n


def read(problem: Problem, tests: bool) -> tuple[set[str], dict[Edge, int], dict[Edge, str]]:
    """The modules, how many places each use has, and where the first one is."""
    given = [r for r in ("dependencies", "code") if r in problem.datasets]
    if len(given) != 1:
        raise NeedsInput("Give either dependencies, as rows, or code, as a zip file.")
    if given == ["code"]:
        found = _python(problem.datasets["code"], tests)
    else:
        names, weight, where = set(), defaultdict(int), {}
        for r in tables.read(problem.datasets["dependencies"], {"module": tables.text, "uses": tables.text}, {"count": _positive}):
            names |= {r["module"], r["uses"]}
            if r["module"] != r["uses"]:
                weight[r["module"], r["uses"]] += r["count"] or 1
                where.setdefault((r["module"], r["uses"]), f"line {r.line}")
        found = names, dict(weight), where
    if len(found[0]) > MOST:
        raise TooLarge(f"There are {len(found[0])} modules, and this solver takes {MOST}. Join them by package.")
    return found


def _python(archive: str, tests: bool) -> tuple[set[str], dict[Edge, int], dict[Edge, str]]:
    source: dict[PurePosixPath, bytes] = {}
    try:
        with zipfile.ZipFile(archive) as z:
            files = [i for i in z.infolist() if i.filename.endswith(".py") and not i.is_dir()]
            if sum(i.file_size for i in files) > MAX_BYTES or len(files) > 4 * MOST:
                raise TooLarge(f"The project has more than {MAX_BYTES >> 20} MB of Python. Send the part you ask about.")
            for i in files:
                path = PurePosixPath(i.filename)
                if tests or not (path.name.startswith("test_") or path.name == "conftest.py" or {"test", "tests"} & set(path.parts[:-1])):
                    source[path] = z.read(i)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
        raise NeedsInput(f"code: this is not a zip file that can be read ({e}).") from None
    if not source:
        raise NeedsInput("There is no Python file in the zip file.")
    packages = {p.parent for p in source if p.name == "__init__.py"}
    name: dict[PurePosixPath, str] = {}
    for path in sorted(source):
        # A folder without __init__.py inside a package is part of it as well.
        top = next((p.parent for p in reversed(path.parents) if p in packages), path.parent)
        for root in (top, PurePosixPath(".")):
            parts = path.relative_to(root).with_suffix("").parts
            name[path] = ".".join(parts[:-1] if parts[-1] == "__init__" and len(parts) > 1 else parts)
            # Two loose scripts can have one name. The second goes by its whole path.
            if name[path] not in {n for p, n in name.items() if p != path}:
                break
    known, weight, where = set(name.values()), defaultdict(int), {}
    for path, text in sorted(source.items()):
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError) as e:
            raise NeedsInput(f"{path} is not valid Python: {e}") from None
        me = name[path]
        package = me if path.name == "__init__.py" else me.rpartition(".")[0]
        for node in ast.walk(tree):
            uses = set()
            if isinstance(node, ast.Import):
                uses = {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = package.split(".")
                    base = ".".join([*parts[: len(parts) - node.level + 1], *([base] if base else [])])
                # `from package import thing` uses the module `thing` if there is one, or else the package.
                uses = {f"{base}.{a.name}" if f"{base}.{a.name}" in known else base for a in node.names}
            for use in uses:
                while use and use not in known:
                    use = use.rpartition(".")[0]
                if use and use != me:
                    weight[me, use] += 1
                    at = f"{path}:{node.lineno}"
                    where[me, use] = min(where.get((me, use), at), at, key=lambda w: int(w.rpartition(":")[2]))
    return known, dict(weight), where


def greedy(names, edges) -> set[Edge]:
    """The uses that lead back to where a walk through the program came from."""
    out, state, back = follow(edges), {}, set()
    for start in sorted(names):
        work = [(start, iter(out[start]))] if start not in state else []
        state.setdefault(start, 1)
        while work:
            node, rest = work[-1]
            for nxt in rest:
                if state.get(nxt) == 1:
                    back.add((node, nxt))
                elif nxt not in state:
                    state[nxt] = 1
                    work.append((nxt, iter(out[nxt])))
                    break
            else:
                state[node] = 2
                work.pop()
    return back


def cheapest(names, weight: dict[Edge, int], seconds: float) -> tuple[set[Edge], bool, list[tuple[list[str], float]]]:
    """The cheapest cuts, whether they are proven so, and circles with weights
    that no smaller cut can satisfy. It learns circles as it goes: cut the ones it
    knows as cheaply as possible, look for one that is left, and repeat."""
    until, cut, proven, proof = time.monotonic() + seconds, set(), True, []
    for group in circles(names, weight):
        inside = set(group)
        mine = {e: w for e, w in weight.items() if e[0] in inside and e[1] in inside}
        known: dict[tuple[str, ...], list[Edge]] = {}
        chosen: set[Edge] = set()
        while True:
            left = [e for e in mine if e not in chosen]
            out, fresh = follow(left), 0
            for a, b in sorted(left):
                path = shortest(out, b, a)
                if path:
                    turn = path.index(min(path))
                    key = tuple(path[turn:] + path[:turn])
                    if key not in known:
                        known[key] = [*zip(key, key[1:]), (key[-1], key[0])]
                        fresh += 1
                if fresh and time.monotonic() > until:
                    break
            if not fresh:
                break
            m = compute.LinearModel()
            at = {e: m.var(cost=mine[e]) for e in sorted({e for c in known.values() for e in c})}
            for c in known.values():
                m.add({at[e]: 1 for e in c}, low=1)
            found = m.solve("highs", max(1.0, until - time.monotonic()))
            if found.status != "optimal" or time.monotonic() > until:
                proven = False
                # Out of time: finish with cuts that surely break what is left.
                chosen |= greedy(group, [e for e in mine if e not in chosen])
                break
            chosen = {e for e, v in at.items() if found.values[v] > 0.5}
        cut |= chosen
        proof += _weights(known, mine)
    return cut, proven, proof


def _weights(known: dict[tuple[str, ...], list[Edge]], weight: dict[Edge, int]) -> list[tuple[list[str], float]]:
    import numpy as np
    from scipy.optimize import linprog
    from scipy.sparse import csr_matrix

    row = {e: i for i, e in enumerate(sorted({e for c in known.values() for e in c}))}
    pairs = [(row[e], j) for j, c in enumerate(known.values()) for e in c]
    a = csr_matrix((np.ones(len(pairs)), tuple(zip(*pairs))), shape=(len(row), len(known)))
    found = linprog(-np.ones(len(known)), A_ub=a, b_ub=[weight[e] for e in row], method="highs-ds")
    # A hair less than found, so that rounding cannot push a use over its count.
    return [(list(c), round(float(v) * (1 - 1e-9), 10)) for c, v in zip(known, found.x) if v > 1e-9] if found.status == 0 else []


def affected(names, edges) -> dict[str, int]:
    """How many modules use each one, directly or through others."""
    groups = circles(names, edges)
    of = {n: i for i, g in enumerate(groups) for n in g}
    singles = [n for n in sorted(names) if n not in of]
    groups = groups + [[n] for n in singles]
    of |= {n: len(groups) - len(singles) + i for i, n in enumerate(singles)}
    users: list[set[int]] = [set() for _ in groups]
    for a, b in {(of[a], of[b]) for a, b in edges if of[a] != of[b]}:
        users[b].add(a)
    bits, position = [0] * len(groups), {n: i for i, n in enumerate(sorted(names))}
    own = [sum(1 << position[n] for n in g) for g in groups]
    # From the modules nobody uses down to the ones everybody does.
    waiting = [len(u) for u in users]
    uses = defaultdict(set)
    for b, us in enumerate(users):
        for a in us:
            uses[a].add(b)
    queue = deque(i for i, n in enumerate(waiting) if not n)
    while queue:
        g = queue.popleft()
        for b in uses[g]:
            bits[b] |= bits[g] | own[g]
            waiting[b] -= 1
            if not waiting[b]:
                queue.append(b)
    return {n: bin(bits[of[n]] | own[of[n]]).count("1") - 1 for n in sorted(names)}
