"""Judges a set of indexes from the files. It imports nothing from the solver, and
reads the SQL in a way of its own. At last it runs the queries in SQLite."""

from __future__ import annotations

import csv
import math
import random
import re
import sqlite3
from typing import Any

from mycel.core import Check, Problem
from mycel.skills.constraints import broken as over

ROWS, MOST_STEPS = 10_000, 3_000_000
COLUMN = r"(?:(\w+)\.)?([a-z_]\w*)"


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, empty: float) -> float:
    return float(raw.replace(",", "")) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent", required: bool = True) -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, required=required, detail="; ".join(broken[:3]) + more if broken else fine)


def _flat(sql: str) -> str:
    """One line in lower case, with a question mark for every value but a limit."""
    s = re.sub(r"'(?:[^']|'')*'|%s|[$:@]\w+|\?\d*", "?", sql.strip().rstrip("; \n")).lower()
    s = re.sub(r"[\"`]", "", s)
    s = re.sub(r"(<=|>=|<>|!=|(?<![<>!])=|<(?![=>])|(?<!<)>(?!=)|[(),])", r" \1 ", s)
    s = re.sub(r"(?<![\w.])(?:- ?)?\d+(\.\d+)?(?![\w.])", "?", re.sub(r"\blimit\s+(\d+)", r"limit n\1", s))
    return " ".join(s.split())


def _parts(text: str, word: str) -> list[str]:
    out, depth, at = [""], 0, 0
    for piece in re.split(rf"([()]|(?<![\w.]){word}(?![\w.]))", text):
        depth += (piece == "(") - (piece == ")")
        if piece == word and not depth:
            out.append("")
            at += 1
        else:
            out[at] += piece
    return [p.strip() for p in out]


class Query:
    def __init__(self, row: dict[str, str], tables: dict[str, dict[str, Any]], base: sqlite3.Connection, keeps: float):
        s = self.text = _flat(row["sql"])
        self.name, self.runs, self.kind, self.keeps = row["query"], _number(row["runs"], 0), s.split()[0], _number(row.get("keeps"), keeps)
        clause = lambda word: (re.findall(rf"\b{word} (.*?)(?= where | group by | having | order by | limit | offset |$)", s) or [""])[0]  # noqa: E731
        source = clause("from") if self.kind in ("select", "delete") else re.split(r" set | values |\(", s.split(" ", 1 if self.kind == "update" else 2)[-1])[0]
        self.table, self.after, self.sets = {}, {}, set()
        for left, name, alias in re.findall(r"(?:^|,|(\bleft )?(?:outer |inner |cross )*\bjoin )\s*(\w+)(?: as)?(?: (?!(?:on|join|left|inner|outer|cross)\b)(\w+))?", source):
            alias = alias or name
            self.after[alias] = set(self.table) if left else set()
            self.table[alias] = name
        if self.kind == "update":
            self.sets = {p.split("=")[0].strip() for p in _parts(clause("set"), ",")}
        self.equal, self.range = {a: {} for a in self.table}, {a: set() for a in self.table}
        self.share, self.links = dict.fromkeys(self.table, 1.0), []
        find = lambda a, c: a if a else next((x for x, t in self.table.items() if c in tables[t]["distinct"]), None)  # noqa: E731
        todo = [clause("where"), *re.findall(r" on (.*?)(?=(?: left| inner| outer| cross)* join |$)", source)] if self.kind != "insert" else []
        while todo:
            c = re.sub(r"between \? and \?", "between ?", todo.pop())
            if len(parts := _parts(c, "and")) > 1:
                todo += parts
            elif len(_parts(c, "or")) > 1 or not c:
                continue
            elif c[0] == "(" and c[-1] == ")":
                todo.append(c[1:-1].strip())
            elif m := re.fullmatch(rf"{COLUMN} = {COLUMN}", c):
                self.links.append((find(m[1], m[2]), m[2], find(m[3], m[4]), m[4]))
            elif m := re.fullmatch(rf"{COLUMN} (?:(=|<|>|<=|>=|between|like|is) (?:\?|null)|in \( (\?(?: , \?)*) \))", c) or re.fullmatch(rf"\? (?P<op>=|<|>|<=|>=) {COLUMN}", c):
                flipped = "op" in m.groupdict()
                a, col, op, many = (find(m[2], m[3]), m[3], m[1], None) if flipped else (find(m[1], m[2]), m[2], m[3], m[4])
                if op in ("like", "is"):
                    self.share[a] *= self.keeps
                elif op in (None, "="):
                    self.equal[a][col] = many.count("?") if many else self.equal[a].get(col, 1)
                else:
                    self.range[a].add(col)
        keys = [p.split() for p in _parts(clause("group by") or clause("order by"), ",")] if clause("group by") or clause("order by") else []
        self.sorts, plain = bool(keys), [re.fullmatch(COLUMN, k[0]) if len(k) == 1 or k[1:] in (["asc"], ["desc"]) else None for k in keys]
        self.order = [(find(m[1], m[2]), m[2]) for m in plain] if all(plain) and len({k[-1] == "desc" for k in keys}) == 1 else []
        limit = re.search(r" limit n(\d+)", s)
        self.limit = float(limit[1]) if limit and not clause("group by") and not re.search(r"\b(count|sum|avg|min|max) \(", s) else None
        read: set[tuple[str, str]] = set()
        base.set_authorizer(lambda action, a, b, *_: read.add((a, b)) or 0 if action == sqlite3.SQLITE_READ else 0)
        base.execute("explain " + self.sql(None))
        self.reads = {a: {c for x, c in read if x == t and c} if self.kind == "select" else set(tables[t]["distinct"]) for a, t in self.table.items()}

    def sql(self, luck: random.Random | None, most: dict[tuple[str, str], int] | None = None) -> str:
        """The query with values that the invented rows have."""
        s = re.sub(r"\blimit n", "limit ", self.text)
        if luck and most:
            spot, seen = {}, lambda m: most.get((self.table.get(m[1] or "", ""), m[2])) or next((n for (t, c), n in most.items() if c == m[2] and t in self.table.values()), 1)  # noqa: E731

            def edge(m: re.Match) -> str:
                n = seen(m)
                low = spot.setdefault(m[2], luck.randint(0, max(0, n - round(n * self.keeps))))
                high = low + round(n * self.keeps)
                both = len(re.findall(rf"\b{m[2]} (?:<=?|>=?) ", self.text)) > 1
                if m[3] == "between":
                    return f"{m[0][: -len('? and ?')]}{low} and {high}"
                return m[0][:-1] + str((low if both else n - round(n * self.keeps)) if m[3][0] == ">" else (high if both else round(n * self.keeps)))

            s = re.sub(rf"\b{COLUMN} (between) \? and \?", edge, s)
            s = re.sub(rf"\b{COLUMN} (<=?|>=?) \?", edge, s)
            s = re.sub(rf"\b{COLUMN} (=|in \([ ?,]*\))(?: \?)?", lambda m: re.sub(r"\?", lambda _: str(luck.randrange(seen(m))), m[0]), s) if self.kind != "insert" else s
        return s.replace("?", "null")


class Costs:
    def __init__(self, tables: dict[str, dict[str, Any]], random_page: float):
        self.tables, self.page = tables, random_page

    def width(self, t: str, columns: tuple[str, ...]) -> float:
        return (sum(self.tables[t]["bytes"][c] for c in columns) + 16) / 0.7

    def left(self, q: Query, a: str, bound: set[str], inside: tuple[str, ...] | None = None) -> float:
        """Rows of a table that stay after the conditions, or after those on the columns `inside`."""
        t = self.tables[q.table[a]]
        n = t["rows"] * (q.share[a] if inside is None else 1.0)
        for c, d in t["distinct"].items():
            if inside is None or c in inside:
                n *= min(1.0, 1 / d if c in bound else q.equal[a][c] / d if c in q.equal[a] else q.keeps if c in q.range[a] else 1.0)
        return n

    def read(self, q: Query, a: str, bound: set[str], index: tuple[str, ...] | None, part: float = 1.0) -> float:
        name, t = q.table[a], self.tables[q.table[a]]
        pages = max(1.0, t["rows"] * (sum(t["bytes"].values()) + 28) / 8192)
        if index is None:
            return part * (pages + 0.01 * t["rows"])
        n = 0
        while n < len(index) and (index[n] in bound or index[n] in q.equal[a]):
            n += 1
        n += n < len(index) and index[n] in q.range[a]
        walked = max(1.0, part * self.left(q, a, bound, index[:n]))
        cost = self.page + walked * (self.width(name, index) / 8192 + 0.005)
        if q.reads[a] - set(index):
            hit = max(1.0, part * self.left(q, a, bound, index))
            cost += self.page * min(hit, pages) + 0.01 * hit
        return cost

    def query(self, q: Query, have: set[tuple[str, tuple[str, ...]]]) -> tuple[float, set[tuple[str, tuple[str, ...]]]]:
        """The cheapest way to run a query, by trying every order of its tables."""
        mine = {a: [None, *sorted(c for t, c in have if t == name)] for a, name in q.table.items()}
        best = (math.inf, set()) if q.kind != "insert" else (0.0, set())

        def go(placed: tuple[str, ...], rows: float, cost: float, ready: bool, used: tuple) -> None:
            nonlocal best
            rest = [a for a in q.table if a not in placed]
            if not rest:
                n = max(1.0, rows)
                cost += 0.0 if ready else 0.005 * n * math.log2(max(2.0, n))
                if cost < best[0] - 1e-9:
                    best = cost, {u for u in used if u[1] is not None}
                return
            for a in rest:
                bound = {c for x, c, y, _ in q.links if x == a and y in placed} | {d for x, _, y, d in q.links if y == a and x in placed}
                if not q.after[a] <= set(placed) or (placed and not bound and any(a in (x, y) for x, _, y, _ in q.links)):
                    continue
                out = self.left(q, a, bound)
                out = max(1.0, out) if q.after[a] else out
                if placed:
                    local = self.left(q, a, set())
                    price = {i: min(self.read(q, a, set(), i) + 0.01 * (rows + local), max(1.0, rows) * self.read(q, a, bound, i)) for i in mine[a]}
                    i = min(mine[a], key=lambda i: (price[i], i or ()))
                    go((*placed, a), rows * out, cost + price[i], ready, (*used, (q.table[a], i)))
                    continue
                for i in mine[a]:
                    fixed = [c for c, n in q.equal[a].items() if n == 1]
                    want = [c for x, c in q.order if c not in fixed]
                    sorted_ = not q.sorts or bool(i and q.order and all(x == a for x, _ in q.order) and [c for c in i if c not in fixed][: len(want)] == want)
                    part = min(1.0, q.limit / max(1.0, out)) if q.limit is not None and sorted_ and len(q.table) == 1 else 1.0
                    go((a,), out, self.read(q, a, set(), i, part), sorted_, ((q.table[a], i),))

        if q.kind != "insert":
            go((), 1.0, 0.0, False, ())
        a, name = next(iter(q.table.items()))
        touched = {"select": 0.0, "insert": 1.0, "delete": 1.0, "update": 2.0}[q.kind] * (1.0 if q.kind == "insert" else self.left(q, a, set()) if q.kind != "select" else 0.0)
        return best[0] + self.page * touched * sum(t == name and (q.kind != "update" or bool(q.sets & set(c))) for t, c in have), best[1]


def _steps(base: sqlite3.Connection, sql: str) -> int:
    """How many steps SQLite takes, in tens. It stops a query that takes far too many."""
    count = 0

    def tick() -> int:
        nonlocal count
        count += 1
        return count > MOST_STEPS // 10

    base.set_progress_handler(tick, 10)
    try:
        base.execute(sql).fetchall()
    except sqlite3.OperationalError as e:
        if "interrupted" not in str(e):
            raise
    finally:
        base.set_progress_handler(None, 0)
        base.rollback()
    return count


def _tried(queries: list[Query], tables: dict[str, dict[str, Any]], have: set, new: dict, seed: int) -> list[Check]:
    """Invents rows of the same shape, and runs every query without and with the new indexes."""
    luck, base = random.Random(seed), sqlite3.connect(":memory:")
    scale, most = min(1.0, ROWS / max(t["rows"] for t in tables.values())), {}
    for name, t in tables.items():
        n = max(int(min(t["rows"], 50)), round(t["rows"] * scale))
        cells = []
        for c, d in t["distinct"].items():
            d = most[name, c] = max(1, min(n, max(int(min(d, 50)), round(d * scale))))
            cells.append(luck.sample(range(n), n) if d == n else [luck.randrange(d) for _ in range(n)])
        base.execute(f"create table {name} ({', '.join(t['distinct'])})")
        base.executemany(f"insert into {name} values ({', '.join('?' * len(cells))})", zip(*cells))
    for i, (name, columns) in enumerate(sorted(have)):
        base.execute(f"create index old_{i} on {name} ({', '.join(columns)})")
    base.execute("analyze")
    base.commit()
    runs = [(q, [q.sql(luck, most) for _ in range(3)]) for q in queries]
    before = [sum(_steps(base, s) for s in sqls) / 3 for _, sqls in runs]
    for statement in new.values():
        base.execute(statement)
    base.execute("analyze")
    base.commit()
    after = [sum(_steps(base, s) for s in sqls) / 3 for _, sqls in runs]
    plans = " ".join(str(row[3]) for _, sqls in runs for row in base.execute("explain query plan " + sqls[0]))
    idle = [i for i, s in new.items() if not re.search(rf"\bINDEX {s.split()[2]}\b", plans)]
    first, last = (sum(q.runs * n for q, n in zip(queries, counts)) for counts in (before, after))
    fine = f"on invented rows (at most {ROWS:,} in a table) the queries take {first / max(1, last):,.3g} times fewer steps in SQLite with the new indexes"
    return [
        _check("tried in SQLite", [] if last < first else [f"the queries take {last / max(1, first):.3g} times the steps in SQLite with the new indexes"], fine, "simulation"),
        _check("used by SQLite", [f"SQLite's own planner does not use {i[0]} ({', '.join(i[1])})" for i in idle], f"SQLite's own planner uses all {len(new)} new indexes", "simulation", required=False),
    ]


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)  # noqa: E731
    tables: dict[str, dict[str, Any]] = {}
    keys: dict[str, list[str]] = {}
    for r in _rows(problem.datasets["columns"]):
        name, c = r["table"].lower(), r["column"].lower()
        t = tables.setdefault(name, {"rows": _number(r["rows"], 0), "distinct": {}, "bytes": {}})
        t["distinct"][c], t["bytes"][c] = min(max(1.0, _number(r["distinct"], 1)), t["rows"]), _number(r.get("bytes"), 8.0)
        if r.get("key", "").lower() in ("yes", "true", "1"):
            keys.setdefault(name, []).append(c)
    have = {(t, tuple(c)) for t, c in keys.items()}
    if "indexes" in problem.datasets:
        have |= {(r["table"].lower(), tuple(c.strip().lower() for c in r["columns"].split(";") if c.strip())) for r in _rows(problem.datasets["indexes"])}
    base = sqlite3.connect(":memory:")
    for name, t in tables.items():
        base.execute(f"create table {name} ({', '.join(t['distinct'])})")
    queries, costs = [Query(r, tables, base, params["keeps"]) for r in _rows(problem.datasets["queries"])], Costs(tables, params["random_page"])

    new, broken, size = {}, [], 0.0
    for i in solution["indexes"]:
        key = i["table"], tuple(i["columns"].split(";"))
        if key[0] not in tables or not key[1] or any(c not in tables[key[0]]["distinct"] for c in key[1]) or key in have or key in new:
            broken.append(f"{i['table']} ({i['columns']}) names a column that is not there, or exists already")
            continue
        new[key] = i["statement"]
        megabytes = tables[key[0]]["rows"] * costs.width(*key) / 1e6
        size += megabytes
        if not near(megabytes, i["megabytes"]):
            broken.append(f"{i['table']} ({i['columns']}) takes {megabytes:,.2f} MB, not {i['megabytes']:,.2f}")
        if not re.fullmatch(rf"create index \w+ on {key[0]} \({', '.join(key[1])}\)", i["statement"]):
            broken.append(f"the statement for {i['table']} ({i['columns']}) makes another index")
    checks = [_check("indexes", broken, f"{len(new)} new indexes, on columns that are there"), _check("limits", over(problem, {"size": size, "indexes": len(new)}), f"{size:,.1f} MB in {len(new)} indexes", "constraint")]
    if broken:
        return checks

    said, broken = {q["query"]: q for q in solution["queries"]}, []
    if list(said) != [q.name for q in queries] or len(said) != len(solution["queries"]):
        return [*checks, _check("costs", ["the list of queries is not that of the file"], "")]
    first = last = 0.0
    reads: dict[tuple, int] = dict.fromkeys(new, 0)
    label = lambda i: f"{i[0]} ({', '.join(i[1])})"  # noqa: E731
    now: dict[str, float] = {}
    for q in queries:
        (a, _), (b, used), told = costs.query(q, have), costs.query(q, have | new.keys()), said[q.name]
        now[q.name] = b
        first, last = first + q.runs * a, last + q.runs * b
        if not (near(a, told["before"]) and near(b, told["after"]) and near(q.runs, told["runs"])):
            broken.append(f"{q.name} costs {a:,.4g} before and {b:,.4g} after, not {told['before']:,.4g} and {told['after']:,.4g}")
        if used != {i for i in have | new.keys() if label(i) in told["uses"]} or not set(told["uses"]) <= {label(i) for i in have | new.keys()} or len(told["uses"]) > len(q.table):
            broken.append(f"{q.name} reads {', '.join(map(label, used)) or 'no index'}")
        for i in used & new.keys():
            reads[i] += 1
    broken += [f"{label(i)} is read by {n} queries" for i, n in reads.items() if n != next(x["used_by"] for x in solution["indexes"] if (x["table"], tuple(x["columns"].split(";"))) == i)]
    t = solution["totals"]
    if not (near(first, t["before"]) and near(last, t["after"]) and near(size, t["megabytes"])):
        broken.append(f"the work goes from {first:,.4g} to {last:,.4g}, with {size:,.2f} MB")
    checks.append(_check("costs", broken, f"the cost of {len(queries)} queries worked out again, before and after"))

    if solution["method"] == "least work" and not broken:
        limits, better, tried = {c.name: c.value for c in problem.limits()}, [], 0

        def change(some: set, table: str) -> float:
            return sum(q.runs * (costs.query(q, have | some)[0] - now[q.name]) for q in queries if table in q.table.values())

        slack = 1e-5 * max(1.0, last)
        better += [f"without {label(i)} the work is less" for i in new if change(set(new) - {i}, i[0]) < -slack]
        for name in tables:
            touch = [(q, a) for q in queries for a, x in q.table.items() if x == name]
            useful = sorted({c for q, a in touch for c in [*q.equal[a], *q.range[a], *(c for x, c in q.order if x == a), *(c for x, c, _, _ in q.links if x == a), *(c for _, _, x, c in q.links if x == a)]})
            for columns in [(c,) for c in useful] + [(c, d) for c in useful for d in useful if c != d]:
                more = size + tables[name]["rows"] * costs.width(name, columns) / 1e6
                if (name, columns) not in have | new.keys() and more <= limits.get("size", math.inf) and len(new) < limits.get("indexes", math.inf):
                    tried += 1
                    if change(set(new) | {(name, columns)}, name) < -slack:
                        better.append(f"{name} ({', '.join(columns)}) in addition brings the work down")
        checks.append(_check("no better change", better, f"leaving out one of {len(new)} indexes, or adding one of {tried} others, is no better", "optimality"))
    if new and all(c.passed for c in checks):
        checks += _tried(queries, tables, have, new, problem.seed)
    return checks
