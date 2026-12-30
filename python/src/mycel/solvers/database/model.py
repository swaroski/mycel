"""Reads simple SQL, and works out what a query costs with a set of indexes. The
cost counts pages and rows, in the way of PostgreSQL's planner but simpler."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import permutations

PAGE, ROW_EXTRA, ENTRY_EXTRA, FULL = 8192, 28, 16, 0.7  # bytes, and how full the pages of an index are
CPU_ROW, CPU_ENTRY = 0.01, 0.005
TOKEN = re.compile(r"""\s+|(?P<s>'(?:[^']|'')*')|(?P<q>"[^"]+"|`[^`]+`)|(?P<n>\d+(?:\.\d+)?)|(?P<p>\?\d*|[:$@]\w+|%s)|(?P<w>\w+)|(?P<o><=|>=|<>|!=|\|\||[-+*/=<>(),.;])""")
CLAUSES = ("from", "where", "group", "having", "order", "limit", "offset")
JOINING = {"join", "inner", "left", "outer", "cross"}

Index = tuple[str, tuple[str, ...]]  # table and columns


@dataclass
class Table:
    rows: float
    distinct: dict[str, float]
    width: dict[str, float]

    @property
    def pages(self) -> float:
        return max(1.0, self.rows * (sum(self.width.values()) + ROW_EXTRA) / PAGE)

    def entry(self, columns: tuple[str, ...]) -> float:
        return (sum(self.width[c] for c in columns) + ENTRY_EXTRA) / FULL

    def size(self, columns: tuple[str, ...]) -> float:
        """Megabytes."""
        return self.rows * self.entry(columns) / 1e6


@dataclass
class Use:
    """One table in a query, with the conditions on it."""

    table: str
    equal: dict[str, int] = field(default_factory=dict)  # column -> number of values
    ranges: set[str] = field(default_factory=set)
    share: float = 1.0  # of the rows that the other conditions keep
    reads: set[str] = field(default_factory=set)
    after: set[str] = field(default_factory=set)  # a left join comes after these


@dataclass
class Query:
    name: str
    runs: float
    kind: str
    keeps: float
    uses: dict[str, Use] = field(default_factory=dict)
    joins: list[tuple[str, str, str, str]] = field(default_factory=list)
    order: list[tuple[str, str]] = field(default_factory=list)
    sorts: bool = False
    limit: float | None = None
    sets: set[str] = field(default_factory=set)


def tokens(sql: str) -> list[tuple[str, str]]:
    out, at = [], 0
    while at < len(sql):
        found = TOKEN.match(sql, at)
        if not found:
            raise ValueError(f"{sql[at : at + 12]!r} is not understood")
        if found.lastgroup:
            text = found.group()
            out.append(("w", text[1:-1].lower()) if found.lastgroup == "q" else (found.lastgroup, text.lower() if found.lastgroup == "w" else text))
        at = found.end()
    while out and out[-1][1] == ";":
        out.pop()
    return out


def split(words: list[tuple[str, str]], at: set[str]) -> list[list[tuple[str, str]]]:
    """Parts between the words in `at`, outside brackets. The `and` of a between stays."""
    parts, depth, between = [[]], 0, False
    for t in words:
        depth += (t[1] == "(") - (t[1] == ")") if t[0] == "o" else 0
        between |= t[1] == "between" and not depth
        if t[1] in at and t[0] != "s" and not depth and not (between and t[1] == "and"):
            parts.append([])
            continue
        between &= t[1] != "and" or depth > 0
        parts[-1].append(t)
    return parts


def parse(name: str, sql: str, runs: float, keeps: float, tables: dict[str, Table]) -> Query:
    words = tokens(sql)
    kind = words[0][1] if words else ""
    if kind not in ("select", "insert", "update", "delete"):
        raise ValueError("it has to start with SELECT, INSERT, UPDATE or DELETE")
    if any(w == ("w", "select") for w in words[1:]) or any(w in (("w", "union"), ("w", "with")) for w in words):
        raise ValueError("subqueries and unions are not understood. Give each part as a query of its own")
    if odd := [w for w in ("using", "natural", "right", "full") if ("w", w) in words]:
        raise ValueError(f"{odd[0].upper()} is not understood. Write the join with ON, or as a LEFT JOIN")
    q = Query(name, runs, kind, keeps)

    def add(part: list[tuple[str, str]]) -> str:
        part = [t for t in part if t[1] != "as"]
        if not part or part[0][1] not in tables or len(part) > 2:
            raise ValueError(f"{' '.join(t[1] for t in part) or 'nothing'} is not a table in columns")
        alias = part[-1][1]
        q.uses[alias] = Use(part[0][1])
        return alias

    def column(t: list[tuple[str, str]]) -> tuple[str, str] | None:
        if len(t) == 3 and t[1][1] == "." and t[0][1] in q.uses and t[2][1] in tables[q.uses[t[0][1]].table].width:
            return t[0][1], t[2][1]
        if len(t) == 1 and t[0][0] == "w":
            return next(((a, t[0][1]) for a, u in q.uses.items() if t[0][1] in tables[u.table].width), None)
        return None

    def value(t: list[tuple[str, str]]) -> bool:
        return (len(t) == 1 and t[0][0] in "snp") or (len(t) == 2 and t[0][1] == "-" and t[1][0] == "n")

    def condition(part: list[tuple[str, str]]) -> None:
        while part and part[0][1] == "(" and part[-1][1] == ")" and len(split(part[1:-1], {"or"})) == 1 and part[1:-1].count(("o", "(")) == part[1:-1].count(("o", ")")) and not any(t[1] == "in" for t in part):
            inner = split(part[1:-1], {"and"})
            if len(inner) > 1:
                for i in inner:
                    condition(i)
                return
            part = part[1:-1]
        at = next((i for i, t in enumerate(part) if t[1] in ("=", "<", ">", "<=", ">=", "in", "between", "like", "is")), None)
        if at is None or len(split(part, {"or"})) > 1:
            return
        a, op, b = part[:at], part[at][1], part[at + 1 :]
        if value(a) and column(b):
            a, b = b, a
        if (left := column(a)) is None:
            return
        use, name = q.uses[left[0]], left[1]
        right = column(b)
        if op == "=" and right and right[0] != left[0]:
            q.joins.append((*left, *right))
        elif op == "=" and value(b):
            use.equal[name] = 1
        elif op == "in" and b and b[0][1] == "(" and all(value(v) for v in split(b[1:-1], {","})):
            use.equal[name] = max(use.equal.get(name, 1), len(split(b[1:-1], {","})))
        elif (op in ("<", ">", "<=", ">=") and value(b)) or (op == "between" and all(value(v) for v in split(b, {"and"}))):
            use.ranges.add(name)
        elif op == "like" or (op == "is" and len(b) == 1):
            use.share *= keeps

    if kind == "insert":
        at = next((i for i, t in enumerate(words) if t[1] in ("(", "values")), len(words))
        add(words[2:at])
        return q
    clauses, now, depth = defaultdict(list), "select", 0
    for t in words[1:]:
        depth += (t[1] == "(") - (t[1] == ")") if t[0] == "o" else 0
        if t[0] == "w" and not depth and (t[1] in CLAUSES or (kind == "update" and t[1] == "set")):
            now = t[1]
        else:
            clauses[now].append(t)
    if kind == "update":
        add(clauses["select"])
        for part in split(clauses["set"], {","}):
            q.sets.add(part[0][1])
    else:
        outer = False
        for i, part in enumerate(split(clauses["from"], {",", "join"})):
            head, *on = split([t for t in part if t[1] not in JOINING], {"on"})
            before = set(q.uses)
            alias = add(head)
            q.uses[alias].after = before if outer else set()
            for c in on[0:1]:
                for one in split(c, {"and"}):
                    condition(one)
            outer = any(t[1] == "left" for t in part)
    for one in split(clauses["where"], {"and"}) if clauses["where"] else []:
        condition(one)
    grouped = bool(clauses["group"])
    wanted = split(clauses["group"] or clauses["order"], {","}) if clauses["group"] or clauses["order"] else []
    if wanted:
        q.sorts = True
        ways = {("desc" if p[-1][1] == "desc" else "asc") for p in wanted}
        plain = [column([t for t in p if t[1] not in ("asc", "desc", "by")]) for p in wanted]
        q.order = [p for p in plain if p] if None not in plain and len(ways) == 1 else []
    if clauses["limit"] and not grouped and clauses["limit"][0][0] == "n" and not re.search(r"\b(count|sum|avg|min|max)\s*\(", sql, re.I):
        q.limit = float(clauses["limit"][0][1])
    return q


class Costs:
    def __init__(self, tables: dict[str, Table], random_page: float):
        self.tables, self.random = tables, random_page

    def kept(self, q: Query, u: Use, bound: frozenset[str], columns: set[str] | None = None) -> float:
        """The share of a table's rows that the conditions on some columns keep."""
        d, out = self.tables[u.table].distinct, 1.0 if columns is not None else u.share
        for c in u.equal.keys() | bound | u.ranges:
            if columns is None or c in columns:
                out *= min(1.0, (1 if c in bound else u.equal[c]) / d[c]) if c in bound or c in u.equal else q.keeps
        return out

    def rows(self, q: Query, u: Use, bound: frozenset[str]) -> float:
        found = self.tables[u.table].rows * self.kept(q, u, bound)
        return max(1.0, found) if u.after else found

    def access(self, q: Query, u: Use, bound: frozenset[str], index: Index | None, part: float = 1.0) -> float:
        """Reading what one table gives, once. `part` is how far it has to read."""
        t = self.tables[u.table]
        if index is None:
            return part * (t.pages + t.rows * CPU_ROW)
        prefix = []
        for c in index[1]:
            if c in u.equal or c in bound:
                prefix.append(c)
                continue
            if c in u.ranges:
                prefix.append(c)
            break
        entries = max(1.0, t.rows * self.kept(q, u, bound, set(prefix)) * part)
        cost = self.random + entries * t.entry(index[1]) / PAGE + entries * CPU_ENTRY
        if not u.reads <= set(index[1]):
            fetched = max(1.0, t.rows * self.kept(q, u, bound, set(index[1])) * part)
            cost += min(fetched, t.pages) * self.random + fetched * CPU_ROW
        return cost

    def in_order(self, q: Query, alias: str, index: Index | None) -> bool:
        if not q.order or index is None or any(a != alias for a, _ in q.order):
            return False
        fixed = {c for c, n in q.uses[alias].equal.items() if n == 1}
        have, want = [c for c in index[1] if c not in fixed], [c for _, c in q.order if c not in fixed]
        return have[: len(want)] == want

    def ways(self, q: Query, indexes: list[Index]) -> list[list[dict[Index | None, float]]]:
        """For every order of the tables, what each costs with each index."""
        out = []
        for order in permutations(q.uses):
            if any(not q.uses[a].after <= set(order[:i]) for i, a in enumerate(order)):
                continue
            bounds, rows, before = [], [], 1.0
            for i, a in enumerate(order):
                bounds.append(frozenset({c for x, c, y, _ in q.joins if x == a and y in order[:i]} | {c for x, _, y, c in q.joins if y == a and x in order[:i]}))
                before *= self.rows(q, q.uses[a], bounds[-1])
                rows.append(before)
            if any(i and not b and any(a in (x, y) for x, _, y, _ in q.joins) for i, (a, b) in enumerate(zip(order, bounds))):
                continue  # a table without a link to those before, though it has one to a later table
            total, steps = max(1.0, rows[-1]), []
            sort = total * math.log2(max(2.0, total)) * CPU_ENTRY if q.sorts else 0.0
            for i, a in enumerate(order):
                u, step = q.uses[a], {}
                for index in [None, *(x for x in indexes if x[0] == u.table)]:
                    if i == 0:
                        ready = not q.sorts or self.in_order(q, a, index)
                        part = min(1.0, q.limit / total) if q.limit is not None and ready and len(order) == 1 else 1.0
                        step[index] = self.access(q, u, frozenset(), index, part) + (0.0 if ready else sort)
                    else:
                        # Looked up once for every row before, or read once and matched in memory.
                        once = self.access(q, u, frozenset(), index) + (rows[i - 1] + self.tables[u.table].rows * self.kept(q, u, frozenset())) * CPU_ROW
                        step[index] = min(once, max(1.0, rows[i - 1]) * self.access(q, u, bounds[i], index))
                steps.append(step)
            out.append(steps)
        return out

    def upkeep(self, q: Query, index: Index) -> float:
        """What one run of a query costs to keep an index up to date."""
        u = next(iter(q.uses.values()))
        if q.kind == "select" or index[0] != u.table or (q.kind == "update" and not q.sets & set(index[1])):
            return 0.0
        return self.random * {"insert": 1.0, "delete": self.rows(q, u, frozenset()), "update": 2 * self.rows(q, u, frozenset())}[q.kind]


def candidates(queries: list[Query], tables: dict[str, Table], widest: int) -> list[Index]:
    """Every index of one or two columns that some query could use, and longer
    ones made of a query's equalities, then a range or its order, then the rest it reads."""
    out: dict[Index, None] = {}
    for q in queries:
        for alias, u in q.uses.items():
            if q.kind == "insert":
                continue
            linked = {c for x, c, _, _ in q.joins if x == alias} | {c for _, _, y, c in q.joins if y == alias}
            order = [c for a, c in q.order if a == alias]
            useful = sorted(u.equal.keys() | linked | u.ranges | set(order))
            for n in (1, 2):
                for columns in permutations(useful, n):
                    out[u.table, columns] = None
            for same in {frozenset(u.equal), frozenset(u.equal.keys() | linked), *(frozenset(u.equal.keys() | {c}) for c in linked)}:
                heads = list(permutations(sorted(same))) if len(same) <= 3 else [tuple(sorted(same, key=lambda c: (-tables[u.table].distinct[c], c)))]
                for head in heads:
                    for tail in [(), tuple(c for c in order if c not in head), *((c,) for c in sorted(u.ranges - same))]:
                        key = head + tail
                        rest = tuple(sorted(u.reads - set(key)))
                        for columns in (key, key + rest):
                            if 0 < len(columns) <= widest:
                                out[u.table, columns] = None
    return sorted(out)
