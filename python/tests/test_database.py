import copy
import itertools

import pytest

from mycel import Problem, Solver
from mycel.core import BUILTIN

pytest.importorskip("scipy")
EXAMPLE = BUILTIN / "database" / "example" / "problem.yaml"
solver = Solver.load("database-optimizer")
COLUMNS = "table,column,rows,distinct,bytes,key\nt,id,100000,100000,8,yes\nt,a,100000,50,8,\nt,b,100000,2000,8,\nt,c,100000,90000,8,\nu,id,500,500,8,yes\nu,name,500,480,20,\n"


@pytest.fixture(scope="module")
def example():
    problem = Problem.from_file(EXAMPLE)
    return problem, solver.solve(problem)


def ask(folder, queries, *constraints, **parameters):
    (folder / "columns.csv").write_text(COLUMNS)
    (folder / "queries.csv").write_text("query,sql,runs\n" + "".join(f'q{i},"{sql}",{runs}\n' for i, (sql, runs) in enumerate(queries)))
    problem = Problem(datasets={n: str(folder / f"{n}.csv") for n in ("columns", "queries")}, constraints=list(constraints), parameters=parameters)
    return problem, solver.solve(problem)


def test_example_is_solved_and_repeats(example):
    problem, r = example
    assert r.status == "solved" and r.metrics["proven_optimal"] and r.metrics["after"] < r.baseline["after"] and r.metrics["megabytes"] <= 600
    assert solver.solve(problem).solution == r.solution


def test_the_checker_catches_changed_indexes(example):
    problem, r = example

    def failed(change):
        s = copy.deepcopy(r.solution)
        change(s)
        return {c.name for c in solver.check(problem, solver.params(problem), s) if c.passed is False and c.required}

    assert failed(lambda s: None) == set()
    assert "indexes" in failed(lambda s: s["indexes"][0].update(columns="nothing"))
    assert "indexes" in failed(lambda s: s["indexes"][0].update(statement="drop table orders"))
    assert "costs" in failed(lambda s: s["queries"][0].update(after=1.0))
    assert "costs" in failed(lambda s: s["indexes"].pop())
    assert "limits" in {c.name for c in solver.check(problem.model_copy(update={"constraints": ["size <= 9"]}), solver.params(problem), r.solution) if c.passed is False}


def test_it_finds_the_best_of_every_set(tmp_path):
    queries = [("select c from t where a = ? and b = ?", 50), ("select a, b from t where c > ? order by c limit 5", 40), ("select u.name from u join t on t.b = u.id where t.a = ?", 3), ("select id from t where b = ? order by c", 9), ("insert into t (id, a, b, c) values (?, ?, ?, ?)", 4000)]
    for limit in ("indexes <= 1", "indexes <= 2", "size <= 6"):
        problem, r = ask(tmp_path, queries, limit, widest=2)
        data = solver.prepare(problem, solver.params(problem))
        sets = [set(s) for n in range(3) for s in itertools.combinations(data.possible, n) if solver._fits(data, set(s))]
        best = min(sum(q.runs * data.cost(at, s)[0] for at, q in enumerate(data.queries)) for s in sets)
        assert r.status == "solved" and r.solution["totals"]["after"] == pytest.approx(best), limit


def test_both_readings_of_the_sql_agree(tmp_path):
    """The checker reads the SQL by itself, so a difference shows as costs that do not match."""
    sql = [
        "SELECT a, count(*) FROM t WHERE c > 120 AND b IN (1, 2, 3) GROUP BY a ORDER BY a DESC", "select x.c from t as x left join u y on x.b = y.id where (y.name like 'a%' or x.a = -5) and x.c between 1.5 and 9 order by x.c limit 3",
        "select t.id from t, u where t.b = u.id and 7 = u.id and t.a is null", "update t set b = b + 1, c = 'it''s; and or' where a = $1 and c < :top", "delete from t where (a = ? and b = ?)", "select u.name from u inner join t on (t.b = u.id and t.c >= %s) where t.a = @who order by u.name, t.c desc",
    ]
    _, r = ask(tmp_path, [(s, 10) for s in sql])
    assert r.status == "solved", [c.detail for c in r.verification if not c.passed]


def test_a_lookup_costs_what_it_should(tmp_path):
    # 100,000 rows of 32 + 28 bytes are 732.4 pages, and reading them all adds 0.01 for each row.
    _, r = ask(tmp_path, [("select * from t where c = ?", 1)], widest=2)
    q = r.solution["queries"][0]
    assert q["before"] == pytest.approx(100000 * 60 / 8192 + 1000)
    # One page of the index, 1.11 entries of 34.3 bytes, and 1.11 rows from pages of their own.
    assert q["after"] == pytest.approx(4 + 10 / 9 * (24 / 0.7 / 8192 + 0.005) + 10 / 9 * 4.01)
    # Writes that cost more than the reads save.
    assert ask(tmp_path, [("select * from t where c = ?", 1), ("insert into t (id) values (?)", 1000)])[1].solution["indexes"] == []


@pytest.mark.parametrize("sql, words", [
    ("select d from t", "no such column"),
    ("select id from t where a in (select id from u)", "subqueries"),
    ("select id from missing", "not a table"),
    ("drop table t", "has to start with"),
    ("select id from t where a = ?::text", "not understood"),
])
def test_it_asks_about_sql_it_cannot_read(tmp_path, sql, words):
    _, r = ask(tmp_path, [(sql, 1)])
    assert r.status == "needs_input" and words in r.questions[0]
