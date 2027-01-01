"""The public page of solvers lists what each solver really reads."""
import json
from pathlib import Path

import pytest

from mycel.core import BUILTIN, read_manifest

PAGE = Path(__file__).parents[2] / "web" / "src" / "marketing" / "solvers.json"


@pytest.mark.skipif(not PAGE.exists(), reason="the website is not in this copy")
def test_the_page_lists_every_solver_with_its_files():
    page = {s["name"]: (s["area"], s["files"]) for s in json.loads(PAGE.read_text("utf-8"))}
    real = {}
    for folder in BUILTIN.iterdir():
        if (folder / "solver.yaml").is_file():
            m = read_manifest(folder)
            real[m.name] = (m.area, [{"name": k, "needed": d.required, "about": d.description, "columns": d.columns} for k, d in m.datasets.items()])
    assert page == real
