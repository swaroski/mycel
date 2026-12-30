from __future__ import annotations

import math
import re
import sqlite3
from collections import Counter
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from .check import check

MOST_QUERIES, MOST_TABLES, MOST_INDEXES = 200, 5, 1500
YES = {"yes": True, "true": True, "1": True, "no": False, "false": False, "0": False}


class Params(Strict):
    keeps: float = Field(0.1, gt=0, le=1, description="The share of rows that a condition with <, >, BETWEEN or LIKE keeps, where the queries do not say")
    random_page: float = Field(4.0, ge=1, le=100, description="What a page read out of order costs against one read in order. 4 is PostgreSQL's default, and 1.1 is common for solid-state disks")
    widest: int = Field(4, ge=2, le=8, description="The most columns in one index")


def yes(raw: str) -> bool:
    if raw.lower() not in YES:
        raise ValueError(f"{raw!r} is not yes or no")
    return YES[raw.lower()]


def name(raw: str) -> str:
    if not re.fullmatch(r"[A-Za-z_]\w*", raw):
        raise ValueError(f"{raw!r} is not a plain name of letters, digits and _")
    return raw.lower()


def share(raw: str) -> float:
    value = tables.number(raw)
    if not 0 < value <= 1:
        raise ValueError(f"{raw!r} is not a share above 0 and up to 1")
    return value


def label(index: tuple[str, tuple[str, ...]]) -> str:
    return f"{index[0]} ({', '.join(index[1])})"


class Data:
    def __init__(self, problem: Problem, params: Params):
        from . import model

        files, self.params = problem.datasets, params
        self.limits = constraints.at_most(problem)
        self.tables: dict[str, Any] = {}
        keys: dict[str, list[str]] = {}
        for r in tables.read(files["columns"], {"table": name, "column": name, "rows": tables.positive, "distinct": tables.positive}, {"bytes": tables.positive, "key": yes}):
            t = self.tables.setdefault(r["table"], model.Table(r["rows"], {}, {}))
            if r["column"] in t.width:
                raise NeedsInput(f"Line {r.line} of columns has {r['table']}.{r['column']} a second time.")
            if r["rows"] != t.rows or r["rows"] < 1:
                raise NeedsInput(f"Line {r.line} of columns says {r['rows']:g} rows. Give every column of {r['table']} the same number, at least 1.")
            t.distinct[r["column"]], t.width[r["column"]] = min(max(1.0, r["distinct"]), r["rows"]), 8.0 if r["bytes"] is None else r["bytes"]
            if r["key"]:
                keys.setdefault(r["table"], []).append(r["column"])
        self.have = {(t, tuple(c)): "" for t, c in keys.items()}  # with the names of those that can be dropped
        for r in tables.read(files["indexes"], {"index": tables.text, "table": name, "columns": tables.text}) if "indexes" in files else []:
            columns = tuple(c.strip().lower() for c in r["columns"].split(";") if c.strip())
            if r["table"] not in self.tables or not columns or any(c not in self.tables[r["table"]].width for c in columns):
                raise NeedsInput(f"Line {r.line} of indexes names a table or a column that is not in columns.")
            self.have.setdefault((r["table"], columns), r["index"])
        rows = tables.read(files["queries"], {"query": tables.text, "sql": tables.text, "runs": tables.positive}, {"keeps": share})
        if len(rows) > MOST_QUERIES:
            raise TooLarge(f"There are {len(rows)} queries, and this solver takes {MOST_QUERIES}. Keep the ones with the most total time.")
        self.queries, wrong = [], []
        empty = sqlite3.connect(":memory:")
        for t, table in self.tables.items():
            empty.execute(f'create table "{t}" ({", ".join(chr(34) + c + chr(34) for c in table.width)})')
        for r in rows:
            try:
                q = model.parse(r["query"], r["sql"], r["runs"], r["keeps"] or params.keeps, self.tables)
                # SQLite reads it too, which finds misspelled columns and broken SQL, and says what is read.
                seen: set[tuple[str, str]] = set()
                empty.set_authorizer(lambda action, a, b, *_: seen.add((a, b)) or sqlite3.SQLITE_OK if action == sqlite3.SQLITE_READ else sqlite3.SQLITE_OK)
                empty.execute("explain " + model.TOKEN.sub(lambda f: "null" if f.lastgroup == "p" else f.group(), r["sql"]))
                for u in q.uses.values():
                    u.reads = {c for t, c in seen if t == u.table and c} if q.kind == "select" else set(self.tables[u.table].width)
                if len(q.uses) > MOST_TABLES:
                    raise TooLarge(f"{q.name} joins {len(q.uses)} tables, and this solver takes {MOST_TABLES}.")
                self.queries.append(q)
            except (ValueError, sqlite3.Error) as e:
                wrong.append(f"Line {r.line} of queries, {r['query']}: {e}.")
        if len({q.name for q in self.queries}) < len(self.queries):
            wrong.append("Two queries have the same name. Every query needs its own.")
        if wrong:
            raise NeedsInput(wrong[:5])
        self.costs = model.Costs(self.tables, params.random_page)
        self.possible = [i for i in model.candidates(self.queries, self.tables, params.widest) if i not in self.have]
        if len(self.possible) > MOST_INDEXES:
            raise TooLarge(f"These queries could use {len(self.possible):,} indexes, and this solver takes {MOST_INDEXES:,}. Lower `widest`, or leave out queries that run rarely.")
        # For every query: ways to join, then steps, then what each index costs there. Without one it is the key None.
        self.ways = []
        for q in self.queries:
            ways = []
            for steps in self.costs.ways(q, [*self.have, *self.possible]) if q.kind != "insert" else []:
                made = []
                for step in steps:
                    now = min((c, i or ("", ())) for i, c in step.items() if i is None or i in self.have)
                    made.append((now, {i: c for i, c in step.items() if i is not None and i not in self.have and c < now[0] - 1e-9}))
                ways.append(made)
            self.ways.append(ways)

    def cost(self, at: int, chosen: set) -> tuple[float, list[tuple[str, tuple[str, ...]]]]:
        """What one run of a query costs, and the indexes it then reads."""
        best: tuple[float, list] = (math.inf if self.ways[at] else 0.0, [])
        for steps in self.ways[at]:
            picks = [min([now, *((c, i) for i, c in more.items() if i in chosen)]) for now, more in steps]
            if (total := math.fsum(c for c, _ in picks)) < best[0] - 1e-9:
                best = total, [i for _, i in picks if i[0]]
        q = self.queries[at]
        return best[0] + math.fsum(self.costs.upkeep(q, i) for i in sorted({*self.have, *chosen})), best[1]


class DatabaseOptimizer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def _candidate(self, data: Data, method: str, chosen: set, proven: bool = False) -> Candidate:
        rows, first, last, used = [], 0.0, 0.0, Counter()
        for at, q in enumerate(data.queries):
            before, (after, uses) = data.cost(at, set())[0], data.cost(at, chosen)
            rows.append({"query": q.name, "runs": q.runs, "before": before, "after": after, "uses": [label(i) for i in uses]})
            first, last = first + q.runs * before, last + q.runs * after
            used.update(set(uses))
        indexes = [{"table": t, "columns": ";".join(c), "megabytes": data.tables[t].size(c), "used_by": used[t, c], "statement": f"create index ix_{t}_{'_'.join(c)} on {t} ({', '.join(c)})"} for t, c in sorted(chosen)]
        size = math.fsum(i["megabytes"] for i in indexes)
        solution = {"method": method, "indexes": indexes, "queries": rows, "totals": {"before": first, "after": last, "megabytes": size}}
        metrics = {"work_saved": round(1 - last / first, 4) if first else 0.0, "megabytes": round(size, 1), "new_indexes": len(chosen), "before": round(first), "after": round(last), "proven_optimal": proven}
        return Candidate(name=method, solution=solution, metrics=metrics, score=last, time_limited=method == "least work" and not proven)

    def _fits(self, data: Data, chosen: set) -> bool:
        return math.fsum(data.tables[t].size(c) for t, c in chosen) <= data.limits.get("size", math.inf) + 1e-9 and len(chosen) <= data.limits.get("indexes", math.inf)

    def baseline(self, data: Data) -> Candidate:
        chosen: set = set()
        for q in sorted(data.queries, key=lambda q: (-q.runs, q.name)):
            for u in q.uses.values():
                if u.equal:
                    column = max(sorted(u.equal), key=lambda c: data.tables[u.table].distinct[c])
                    if (index := (u.table, (column,))) not in data.have and self._fits(data, chosen | {index}):
                        chosen.add(index)
        return self._candidate(data, "an index for each filter", chosen)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        m = compute.LinearModel()
        whole = math.fsum(q.runs * data.cost(at, set())[0] for at, q in enumerate(data.queries)) or 1.0
        weigh = lambda cost: cost / whole * 1e4  # noqa: E731  numbers the optimizer handles well
        take = {i: m.var(cost=weigh(math.fsum(q.runs * data.costs.upkeep(q, i) for q in data.queries))) for i in data.possible}
        for at, q in enumerate(data.queries):
            plain, ways, one = data.cost(at, set())[0], [], {}
            for steps in data.ways[at]:
                # A way that is no better with every index than today's is left out, unless it is today's.
                if math.fsum(min([now[0], *more.values()]) for now, more in steps) < plain - 1e-9 or not ways:
                    ways.append(steps)
            if q.runs and any(more for steps in ways for _, more in steps):
                today = min(data.ways[at], key=lambda steps: math.fsum(now[0] for now, _ in steps))
                for steps in [*ways, *([today] if today not in ways else [])]:
                    way = m.var()
                    one[way] = 1.0
                    for now, more in steps:
                        terms = {m.var(high=1, cost=weigh(q.runs * now[0]), integer=False): 1.0, way: -1.0}
                        for i, cost in more.items():
                            x = m.var(high=1, cost=weigh(q.runs * cost), integer=False)
                            terms[x] = 1.0
                            m.add({x: 1.0, take[i]: -1.0}, high=0)
                        m.add(terms, 0, 0)
                m.add(one, 1, 1)
        if "size" in data.limits:
            m.add({x: data.tables[t].size(c) for (t, c), x in take.items()}, high=data.limits["size"])
        if "indexes" in data.limits:
            m.add({x: 1.0 for x in take.values()}, high=data.limits["indexes"])
        found = m.solve(seconds=seconds * 0.6)
        chosen = {i for i, x in take.items() if found.values and found.values[x] > 0.5}
        return [self._candidate(data, "least work", self._trim(data, chosen), found.status == "optimal")]

    def _trim(self, data: Data, chosen: set) -> set:
        """Leaves out what brings nothing, and adds or swaps single indexes while that helps."""
        total = lambda some: math.fsum(q.runs * data.cost(at, some)[0] for at, q in enumerate(data.queries))  # noqa: E731
        now, better = total(chosen), True
        while better:
            better = False
            for i in sorted(chosen):
                if (cost := total(chosen - {i})) <= now + 1e-9 * max(1.0, now):
                    chosen, now, better = chosen - {i}, cost, True
            for i in data.possible:
                if i not in chosen and self._fits(data, chosen | {i}) and (cost := total(chosen | {i})) < now - 1e-6 * max(1.0, now):
                    chosen, now, better = chosen | {i}, cost, True
        return chosen

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, best.solution
        findings = [Finding(status="estimate", text=f"{i['statement']}: {i['megabytes']:,.0f} MB, read by {i['used_by']} quer{'y' if i['used_by'] == 1 else 'ies'}.") for i in s["indexes"]]
        findings.append(Finding(status="estimate", text=f"One index for each filter would save {b['work_saved']:.1%} of the work with {b['megabytes']:,.0f} MB, against {m['work_saved']:.1%} with {m['megabytes']:,.0f} MB here."))
        gains = sorted(s["queries"], key=lambda q: q["runs"] * (q["after"] - q["before"]))
        for q in [q for q in gains if q["after"] < q["before"]][:3]:
            findings.append(Finding(status="estimate", text=f"{q['query']} gets {q['before'] / q['after']:,.3g} times cheaper."))
        if slower := [q["query"] for q in gains if q["after"] > q["before"] * (1 + 1e-9)]:
            findings.append(Finding(status="estimate", text=f"{', '.join(slower[:5])} get dearer, because new indexes have to be kept up to date."))
        left = max(s["queries"], key=lambda q: q["runs"] * q["after"])
        if s["totals"]["after"]:
            findings.append(Finding(status="estimate", text=f"{left['query']} is then the largest part, with {left['runs'] * left['after'] / s['totals']['after']:.0%} of the work left."))
        read = {u for q in s["queries"] for u in q["uses"]}
        if idle := [f"{n} on {label(i)}" for i, n in data.have.items() if n and label(i) not in read]:
            findings.append(Finding(status="uncertain", text=f"None of these queries needs {', '.join(idle[:5])}. Before you drop one, make sure that nothing else uses it and that it does not keep values unique."))
        findings.append(Finding(status="estimate", text="The optimizer reports that no other set of these indexes does less work." if m["proven_optimal"] else "The time ran out before the optimizer could rule out a better set."))
        findings.append(Finding(status="assumption", text="Values are spread evenly and columns do not depend on each other. Compare EXPLAIN on a copy of the real data before you rely on it."))
        if not s["indexes"]:
            return "No new index is worth its size and upkeep for these queries.", findings
        return f"Create {len(s['indexes'])} indexes of {m['megabytes']:,.0f} MB in all. By the cost model, the queries then do {m['work_saved']:.1%} less work.", findings
