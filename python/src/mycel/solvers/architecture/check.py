"""Judges an architecture review from the input files. It shares no code with
the solver, and never needs to find a circle itself."""

from __future__ import annotations

import csv
import io
import re
import tokenize
import zipfile
from collections import Counter, defaultdict
from fractions import Fraction
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def check(problem: Problem, s: dict[str, Any]) -> list[Check]:
    checks = []

    def say(name: str, broken: list[str], fine: str, kind: str = "independent") -> None:
        checks.append(Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + (f" and {len(broken) - 3} more" if len(broken) > 3 else "") if broken else fine))

    shown, wrong = [*s["cuts"], *s["violations"]], []
    if "code" in problem.datasets:
        uses = _imports(problem.datasets["code"], {m["module"] for m in s["modules"]}, bool(problem.parameters.get("tests")))
        with zipfile.ZipFile(problem.datasets["code"]) as z:
            for u in shown:
                file, _, line = u["where"].rpartition(":")
                text = "\n".join(z.read(file).decode("utf-8", "replace").splitlines()[int(line) - 1:][:40])
                if "import" not in text.split("\n")[0] or not re.search(rf"\b{re.escape(u['uses'].rpartition('.')[2])}\b", text) and not text.lstrip().startswith("from ."):
                    wrong.append(f"{u['where']} does not import {u['uses']}")
    else:
        uses = Counter()
        for r in _rows(problem.datasets["dependencies"]):
            if r["module"] != r["uses"]:
                uses[r["module"], r["uses"]] += int(r.get("count") or 1)
    wrong += [f"{u['module']} uses {u['uses']} in {uses[u['module'], u['uses']]} places" for u in shown if uses[u["module"], u["uses"]] != u["count"]]
    say("evidence", wrong, f"{len(shown)} uses looked up again in the input", "evidence")

    cut = {(c["module"], c["uses"]) for c in s["cuts"]}
    left = [e for e in uses if e not in cut]
    names = {n for e in uses for n in e} | {m["module"] for m in s["modules"]}
    # Take away modules that use nothing that is left. A circle can never go.
    waiting, users = Counter(a for a, _ in left), defaultdict(list)
    for a, b in left:
        users[b].append(a)
    ready = [n for n in names if not waiting[n]]
    gone = 0
    while ready:
        n = ready.pop()
        gone += 1
        for a in users[n]:
            waiting[a] -= 1
            if not waiting[a]:
                ready.append(a)
    say("no_circle_left", [f"{len(names) - gone} modules still wait for each other"] if gone < len(names) else [], f"without the {len(cut)} cuts, all {len(names)} modules can be put in an order")

    # Every circle needs a cut. Where circles share a use, their weights together may not pass its count.
    load: dict[tuple[str, str], Fraction] = defaultdict(Fraction)
    broken = []
    for p in s["proof"]:
        around, w = p["circle"], Fraction(p["weight"])
        for e in zip(around, [*around[1:], around[0]]):
            load[e] += w
        if w < 0:
            broken.append("a weight is negative")
    broken += [f"{a} uses {b} is counted too often" for (a, b), w in load.items() if w > uses[a, b]]
    bound, places = sum((Fraction(p["weight"]) for p in s["proof"]), Fraction(0)), sum(uses[e] for e in cut)
    tight = -(-(bound - Fraction(1, 10000)) // 1) >= places
    checks.append(Check(name="at_least", kind="optimality", required=bool(broken), passed=not broken and tight, detail="; ".join(broken[:3]) or f"the circles prove that at least {float(bound):.4g} places have to change, and the cuts change {places}"))

    back = defaultdict(list)
    for a, b in uses:
        back[b].append(a)
    off = []
    listed = s["modules"] if len(s["modules"]) <= 400 else s["modules"][:200] + s["modules"][-200:]
    for m in listed:
        seen, stack = {m["module"]}, [m["module"]]
        while stack:
            for a in back[stack.pop()]:
                if a not in seen:
                    seen.add(a)
                    stack.append(a)
        if len(seen) - 1 != m["affects"]:
            off.append(f"{m['module']} affects {len(seen) - 1}, and the review says {m['affects']}")
    say("affects", off, f"walked again from {len(listed)} modules")

    if "layers" in problem.datasets:
        layer = {r["prefix"]: float(r["layer"]) for r in _rows(problem.datasets["layers"])}

        def of(name: str) -> float | None:
            cuts = sorted((i for i in range(len(name) + 1) if i == len(name) or name[i] in "./" or name[i:i + 2] == "::"), reverse=True)
            return next((layer[name[:i]] for i in cuts if name[:i] in layer), None)

        real = {(a, b) for a, b in uses if (x := of(a)) is not None and (y := of(b)) is not None and y > x}
        said = {(v["module"], v["uses"]) for v in s["violations"]}
        say("layers", [f"{a} uses {b}" for a, b in sorted(real ^ said)], f"{len(real)} uses go against the layers", "constraint")
    return checks


def _imports(archive: str, known: set[str], tests: bool) -> Counter:
    """Finds the imports among the words of the code, where the solver parses it."""
    uses: Counter = Counter()
    with zipfile.ZipFile(archive) as z:
        files = {i.filename: z.read(i) for i in z.infolist() if i.filename.endswith(".py")}
    folders = {f.rpartition("/")[0] for f in files if f.rpartition("/")[2] == "__init__.py"}
    taken: set[str] = set()
    for file, raw in sorted(files.items(), key=lambda f: f[0].split("/")):
        *parents, last = file.split("/")
        if not tests and (last.startswith("test_") or last == "conftest.py" or "tests" in parents or "test" in parents):
            continue
        first = next((i for i in range(len(parents)) if "/".join(parents[: i + 1]) in folders), len(parents))
        for inside in (parents[first:], parents):
            me = ".".join(inside if last == "__init__.py" and inside else [*inside, last[:-3]])
            if me not in taken:
                break
        taken.add(me)
        # Only the code: strings and comments are left out, and a statement is one line.
        lines, line = [], []
        for t in tokenize.tokenize(io.BytesIO(raw).readline):
            if t.type == tokenize.NEWLINE or t.type == tokenize.OP and t.string in (";", ":"):
                lines.append(" ".join(line))
                line = []
            elif t.type not in (tokenize.COMMENT, tokenize.NL, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING, tokenize.STRING):
                line.append(t.string)
        for text in lines:
            words = text.split()
            if words[:1] == ["import"]:
                targets = {w.strip().split(" as ")[0].replace(" ", "") for w in " ".join(words[1:]).split(",")}
            elif words[:1] == ["from"] and "import" in words:
                at = words.index("import")
                base = "".join(words[1:at])
                dots = len(base) - len(base.lstrip("."))
                base = base.lstrip(".")
                if dots:
                    here = me.split(".") if last == "__init__.py" else me.split(".")[:-1]
                    here = here[: len(here) - dots + 1]
                    base = ".".join([*here, base] if base else here)
                things = [w.strip().split(" as ")[0].strip() for w in " ".join(words[at + 1:]).strip("() ").split(",")]
                targets = {f"{base}.{t}" if f"{base}.{t}" in known else base for t in things if t}
            else:
                continue
            for t in targets:
                while t and t not in known:
                    t = t.rpartition(".")[0]
                if t and t != me:
                    uses[me, t] += 1
    return uses
