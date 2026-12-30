#!/usr/bin/env python3
"""Writes THIRD-PARTY.md, the libraries mycel is built with, and
THIRD-PARTY-LICENSES.txt, their licence texts. Needs `cargo` and an installed
`web/node_modules`. With --check it only says whether the files are current.

    python3 scripts/credits.py
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Installed by whoever wants them, and never shipped with mycel.
PYTHON = [
    ("pydantic", "MIT", "always"), ("PyYAML", "MIT", "always"), ("numpy", "BSD-3-Clause and others", "optimize"), ("scipy", "BSD-3-Clause", "optimize"), ("ortools", "Apache-2.0", "cpsat"),
    ("pyscipopt", "MIT", "scip"), ("z3-solver", "MIT", "z3"), ("pyvrp", "MIT", "routing"), ("pytest", "MIT", "code"), ("pypdf", "BSD-3-Clause", "pdf"), ("Pillow", "MIT-CMU", "pdf"),
    ("pyomo", "BSD-3-Clause", "pyomo"), ("highspy", "MIT", "pyomo"), ("sympy", "BSD-3-Clause", "sympy"), ("simpy", "MIT", "simpy"), ("libsumo", "EPL-2.0 OR GPL-2.0-or-later", "sumo"),
    ("scikit-learn", "BSD-3-Clause", "sklearn"), ("torch", "BSD-3-Clause and others", "torch"), ("statsforecast", "Apache-2.0", "statsforecast"), ("duckdb", "MIT", "duckdb"), ("polars", "MIT", "polars"),
    ("networkx", "BSD-3-Clause", "networkx"), ("geopandas", "BSD-3-Clause", "geo"), ("osmnx", "MIT", "geo"), ("rasterio", "BSD-3-Clause", "geo"), ("pyarrow", "Apache-2.0", "bench"),
]
PROGRAMS = [
    ("Lean 4", "Apache-2.0", "https://github.com/leanprover/lean4", "checks proofs for theorem-prover"),
    ("Tesseract", "Apache-2.0", "https://github.com/tesseract-ocr/tesseract", "reads scanned pages for document-audit"),
    ("bubblewrap", "LGPL-2.0-or-later", "https://github.com/containers/bubblewrap", "holds the agents' commands in a sandbox"),
]
DATA = [
    ("Libron typeface", "OFL-1.1", "web/src/fonts/libron/OFL.txt", "headings in the web app"),
    ("Online Retail II, by Daqing Chen", "CC-BY-4.0", "https://archive.ics.uci.edu/dataset/502", "example of inventory-optimizer, summed by week"),
    ("Palmer penguins", "CC0-1.0", "https://github.com/allisonhorst/palmerpenguins", "example of hypothesis-finder"),
]


def crates() -> list[dict]:
    out = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--locked"], cwd=ROOT, capture_output=True, check=True).stdout)
    by, own = {p["id"]: p for p in out["packages"]}, set(out["workspace_members"])
    needs = {n["id"]: [d["pkg"] for d in n["deps"] if any(k["kind"] != "dev" for k in d["dep_kinds"])] for n in out["resolve"]["nodes"]}
    seen, line = set(), list(own)
    while line:
        if (one := line.pop()) not in seen:
            seen.add(one)
            line += needs[one]
    return [{"name": p["name"], "version": p["version"], "license": p["license"] or "see its text", "url": p["repository"] or "", "folder": Path(p["manifest_path"]).parent} for i in seen - own if (p := by[i])]


def modules() -> list[dict]:
    lock, out = json.loads((ROOT / "web/package-lock.json").read_text())["packages"], []
    for path, p in lock.items():
        if path and not p.get("dev") and (ROOT / "web" / path / "package.json").is_file():
            about = json.loads((ROOT / "web" / path / "package.json").read_text())
            source = about.get("repository") or ""
            url = source if isinstance(source, str) else source.get("url", "")
            url = re.sub(r"^(git\+)?(ssh://git@|git://)?|\.git$", "", url)
            url = url if url.startswith("http") or not url else "https://github.com/" + url.removeprefix("github:").removeprefix("github.com/")
            out.append({"name": about["name"], "version": about["version"], "license": about.get("license", "see its text"), "url": url, "folder": ROOT / "web" / path})
    return out


def table(rows: list[dict]) -> str:
    rows = sorted(rows, key=lambda r: (r["name"].lower(), r["version"]))
    return "| library | version | licence |\n|---|---|---|\n" + "\n".join(f"| {'[' + r['name'] + '](' + r['url'] + ')' if r['url'] else r['name']} | {r['version']} | {r['license'].replace('/', ' OR ') if '/' in r['license'] else r['license']} |" for r in rows)


def texts(rows: list[dict]) -> str:
    kept: dict[str, tuple[str, list[str]]] = {}
    for r in sorted(rows, key=lambda r: (r["name"].lower(), r["version"])):
        for f in sorted(r["folder"].iterdir()):
            if f.is_file() and re.match(r"(?i)(licen[cs]e|copying|notice|copyright|unlicense)", f.name):
                text = f.read_text("utf-8", "replace").strip()
                kept.setdefault(hashlib.sha256(" ".join(text.split()).encode()).hexdigest(), (text, []))[1].append(f"{r['name']} {r['version']}")
    return "\n\n".join(f"{'=' * 78}\n{', '.join(dict.fromkeys(who))}\n{'=' * 78}\n\n{text}" for text, who in kept.values()) + "\n"


def main() -> int:
    rust, web = crates(), modules()
    page = f"""# Third-party software

mycel is under the Apache License 2.0. It uses the work below, each part under
its own licence. The texts are in
[THIRD-PARTY-LICENSES.txt](THIRD-PARTY-LICENSES.txt). `scripts/credits.py`
writes both files.

## In the server

{table(rust)}

## In the web app

{table(web)}

## Python packages

None of them comes with mycel. `pip` installs the first two, and the others only
when you ask for the extra they belong to.

| package | licence | extra |
|---|---|---|
""" + "\n".join(f"| [{n}](https://pypi.org/project/{n}/) | {lic} | {extra} |" for n, lic, extra in PYTHON) + """

## Programs mycel can call

You install these yourself.

| program | licence | what for |
|---|---|---|
""" + "\n".join(f"| [{n}]({u}) | {lic} | {what} |" for n, lic, u, what in PROGRAMS) + """

## Fonts and data

| work | licence | where |
|---|---|---|
""" + "\n".join(f"| [{n}]({u}) | {lic} | {what} |" for n, lic, u, what in DATA) + "\n"
    wanted = {"THIRD-PARTY.md": page, "THIRD-PARTY-LICENSES.txt": texts(rust + web)}
    old = [n for n, text in wanted.items() if not (ROOT / n).is_file() or (ROOT / n).read_text("utf-8") != text]
    if "--check" in sys.argv:
        print(f"out of date: {', '.join(old)}. Run python3 scripts/credits.py" if old else "the credits are current")
        return bool(old)
    for n, text in wanted.items():
        (ROOT / n).write_text(text, "utf-8")
    print(f"{len(rust)} crates, {len(web)} web libraries, {len(PYTHON)} Python packages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
