"""Has a language model write the change for code-repair, on the faults of its benchmark.

    OPENROUTER_API_KEY=... python tools/compare_repair_with_a_model.py OUT.json MODEL

The model sees the faulty program, the tests the search sees and why they fail,
and answers once. The solver tests its change. It costs money. Only programs
written for the benchmark are sent.
"""

import json
import re
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from compare_with_models import ask

from mycel import Problem, Solver
from mycel.bench import _module, table

RULES = """Some of the tests below fail because of a fault in the program. Correct the program for every input, not only for these tests, and leave the tests alone.

{files}

Failing now:
{why}

End with your change as a JSON list in a ```json block, in this form: [{{"file": "x.py", "old": "text that is in the file exactly once", "new": "text to put there"}}]"""


def one(case: str, model: str) -> dict:
    bench, solver, (name, n) = _module("code-repair"), Solver.load("code-repair"), case.split()
    code, faults, _ = bench.PROGRAMS[name]
    broken = code.replace(*faults[int(n) - 1])
    seen = bench.files(name, broken, 0)
    with tempfile.TemporaryDirectory() as folder:
        with zipfile.ZipFile(Path(folder, "code.zip"), "w") as z:
            for file, text in seen.items():
                z.writestr(file, text)
        problem = {"code": str(Path(folder, "code.zip"))}
        data = solver.prepare(Problem(datasets=problem), solver.Params(test_seconds=1))
        why = "\n".join(f"{t}: {data.before['why'].get(t, '')}" for t in data.failing)
        data.runner.close()
        text, usage, _ = ask(model, RULES.format(files="\n\n".join(f"{f}:\n```python\n{t}```" for f, t in seen.items()), why=why))
        row = {"case": case, "passes_seen_tests": False, "passes_hidden_tests": False, "cost": usage.get("cost") or 0}
        blocks = re.findall(r"```json\s*(.*?)```", text, re.S)
        if blocks:
            Path(folder, "change.json").write_text(blocks[-1])
            # One round: only the model's change, and no search after it.
            r = solver.solve(Problem(datasets={**problem, "change": str(Path(folder, "change.json"))}, parameters={"test_seconds": 1}), max_iterations=1)
            row["passes_seen_tests"] = r.status == "solved"
            if r.status == "solved":
                fixed = broken
                for e in r.solution["edits"]:
                    fixed = sys.modules[type(solver).__module__].model.applied(fixed, sys.modules[type(solver).__module__].Edit(**e))
                row["passes_hidden_tests"] = bench.passes(solver, bench.files(name, fixed, 1))
            elif r.questions:
                row["refused"] = r.questions[0]
    return row


if __name__ == "__main__":
    out, model = sys.argv[1:]
    began, bench = time.time(), _module("code-repair")
    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(lambda c: one(c, model), bench.cases(False)))
    n, total = len(rows), lambda k: sum(r[k] for r in rows)
    search = {r["case"]: r for r in json.loads((Path(__file__).parent.parent / "benchmarks" / "code-repair.json").read_text())["cases"]}
    # The search goes first. The model is asked where the search found nothing.
    joined = sum(search[r["case"]]["passes_hidden_tests"] if search[r["case"]]["passes_seen_tests"] else r["passes_hidden_tests"] for r in rows)
    summary = {"model_passes_seen_tests": f"{total('passes_seen_tests')} of {n}", "model_right_on_hidden_tests_too": f"{total('passes_hidden_tests')} of {n}", "search_right_on_hidden_tests_too": f"{sum(r['passes_hidden_tests'] for r in search.values())} of {n}", "search_then_model": f"{joined} of {n}", "model_cost_dollars": round(total("cost"), 4)}
    print(table(rows), summary, f"{time.time() - began:.0f} s", sep="\n")
    Path(out).write_text(json.dumps({"model": model, "date": time.strftime("%Y-%m-%d"), "summary": summary, "cases": rows}, indent=2) + "\n")
