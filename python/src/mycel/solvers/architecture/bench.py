from __future__ import annotations

import importlib.metadata
import importlib.util
import tempfile
import time
import zipfile
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "the imports of public Python packages as they are installed here. The fewest places to change so that no circular import is left, beside removing every import that leads back on a walk through the program. Lower is better."
PACKAGES = ["setuptools", "pydantic", "numpy", "pip", "scipy", "ortools", "PIL", "yaml"]


def cases(quick: bool) -> list[str]:
    here = [p for p in PACKAGES if importlib.util.find_spec(p)]
    return here[:2] if quick else here


def run(case: str) -> dict:
    began, home = time.perf_counter(), Path(importlib.util.find_spec(case).origin).parent
    with tempfile.TemporaryDirectory() as folder:
        archive = f"{folder}/code.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for f in sorted(home.rglob("*.py")):
                z.write(f, f.relative_to(home.parent))
        r = Solver.load("architecture-review").solve(Problem(datasets={"code": archive}), time_limit=40)
    version = importlib.metadata.version({"PIL": "pillow", "yaml": "PyYAML"}.get(case, case))
    m = r.metrics
    return {
        "version": version, "status": r.status, "modules": m["modules"], "uses": m["uses"], "in_circles": m["modules_in_circles"], "places_to_change": m["places_to_change"],
        "at_least": m["at_least"], "every_use_that_leads_back": r.baseline["places_to_change"], "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    ours, theirs = (sum(r[k] for r in rows) for k in ("places_to_change", "every_use_that_leads_back"))
    return {
        "reviews_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}", "proven_smallest": f"{sum(r['at_least'] == r['places_to_change'] for r in rows)} of {len(rows)}",
        "places_to_change": ours, "every_use_that_leads_back": theirs,
    }
