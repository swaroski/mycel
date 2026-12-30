"""A saved run as a Jupyter notebook that holds its own files, to share or go on with."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from .core import NeedsInput, Result

MAX_BYTES = 10 << 20

WRITE = """import base64, pathlib, tempfile

folder = pathlib.Path(tempfile.mkdtemp())
files = {files}
for name, text in files.items():
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64decode(text[7:]) if text.startswith("base64:") else text.encode())"""
SOLVE = """from mycel import Problem, Solver

problem = Problem.from_file(folder / "problem.json")
result = Solver.load({solver!r}).solve(problem)
print(result.status)
print(result.summary)"""
CHECKS = """for c in result.verification:
    print({True: "pass", False: "FAIL", None: "not run"}[c.passed], c.name, c.detail, sep="  ")"""
TABLES = """for name, rows in result.solution.items():
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        print(f"\\n{name}, {len(rows)} rows")
        for row in rows[:10]:
            print(row)"""
FURTHER = """from mycel.scenarios import what_if

# What if a limit or a column were different? For example {"dearer": ["TABLE.COLUMN * 1.2"]}
scenarios = {}
if scenarios:
    print(what_if(Solver.load(result.solver), problem, scenarios).model_dump_json(indent=1))"""


def _cell(kind: str, text: str) -> dict[str, Any]:
    more = {"execution_count": None, "outputs": []} if kind == "code" else {}
    return {"cell_type": kind, "metadata": {}, "source": text.splitlines(keepends=True), **more}


def notebook(run: Path) -> str:
    """The run in `run`, as the text of an .ipynb file."""
    result = Result.model_validate_json((run / "result.json").read_text("utf-8"))
    files, size = {}, 0
    for path in [run / "problem.json", *sorted(p for p in (run / "inputs").rglob("*") if p.is_file())]:
        raw = path.read_bytes()
        size += len(raw)
        if size > MAX_BYTES:
            raise NeedsInput(f"The files of this run are larger than {MAX_BYTES >> 20} MB, too much for a notebook. Save the record instead.")
        try:
            text = raw.decode("utf-8")
            files[path.relative_to(run).as_posix()] = text if not text.startswith("base64:") else "base64:" + base64.b64encode(raw).decode()
        except UnicodeDecodeError:
            files[path.relative_to(run).as_posix()] = "base64:" + base64.b64encode(raw).decode()
    problem = json.loads(files["problem.json"])
    found = "\n".join(f"- {f.text} ({f.status})" for f in result.findings)
    cells = [
        _cell("markdown", f"# {problem.get('objective') or result.solver}\n\n{result.summary}\n\nSolved by `{result.solver}` {result.record.get('solver_version', '')}. It ended as {result.status}. The files are inside this notebook, and it needs `mycel` to run."),
        _cell("code", WRITE.replace("{files}", json.dumps(files, indent=1, ensure_ascii=False))),
        _cell("code", SOLVE.format(solver=result.solver)),
        _cell("markdown", "## How sure it is\n\n" + (found or "It says nothing further.")),
        _cell("code", CHECKS),
        _cell("markdown", "## The answer"),
        _cell("code", TABLES),
        _cell("markdown", "## Try something else"),
        _cell("code", FURTHER),
    ]
    return json.dumps({"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}, "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 4}, indent=1, ensure_ascii=False)
