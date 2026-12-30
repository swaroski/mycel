"""Judges a change by running the tests in fresh copies of the project, with
plain pytest and its own report. It imports nothing from the solver."""

from __future__ import annotations

import difflib
import os
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as xml
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from mycel.core import Check, Problem

_ALONE = 5  # failing tests that are run again on the old code


def _pytest(root: Path, seconds: float, *tests: str) -> Counter | None:
    """How often each test, by class and name, ended in which way. None if the run did not end."""
    report = root.parent / "report.xml"
    report.unlink(missing_ok=True)
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root.parent), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": f"{root}{os.pathsep}{root / 'src'}"}
    run = subprocess.Popen([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", str(root), f"--junitxml={report}", *tests], cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        run.wait(seconds)
    except subprocess.TimeoutExpired:
        return None
    finally:
        try:
            os.killpg(run.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        run.wait()
    if not report.is_file():
        return None
    out: Counter = Counter()
    for case in xml.parse(report).iter("testcase"):
        kinds = {c.tag for c in case}
        out[case.get("classname"), case.get("name"), "failed" if kinds & {"failure", "error"} else "skipped" if "skipped" in kinds else "passed"] += 1
    return out


def _named(test: str) -> tuple[str, str]:
    path, *inner = test.split("::", 1)[0], *test.split("::", 1)[1:]
    head, bracket, rest = inner[0].partition("[") if inner else ("", "", "")
    *classes, name = head.split("::")
    return ".".join([path.removesuffix(".py").replace("/", "."), *classes]), name + bracket + rest


def _is_test(name: str) -> bool:
    path = PurePosixPath(name)
    return path.name == "conftest.py" or path.name.startswith("test_") or path.stem.endswith("_test") or bool({"test", "tests", "testing"} & set(path.parts[:-1]))


def check(problem: Problem, seconds: float, solution: dict[str, Any]) -> list[Check]:
    with tempfile.TemporaryDirectory() as folder:
        old, new = Path(folder, "old", "project"), Path(folder, "new", "project")
        for root in (old, new):
            with zipfile.ZipFile(problem.datasets["code"]) as z:
                z.extractall(root, [n for n in z.namelist() if not {"__pycache__", ".git"} & set(PurePosixPath(n).parts)])
        wrong = [f"{e['file']} is a test" for e in solution["edits"] if _is_test(e["file"])]
        for e in solution["edits"]:
            path = new / e["file"]
            if not path.resolve().is_relative_to(new.resolve()) or not path.is_file():
                wrong.append(f"{e['file']} is not in the project")
                continue
            lines = path.read_bytes().decode().splitlines(keepends=True)
            end = e["line"] - 1 + len(e["old"].splitlines())
            if "".join(lines[e["line"] - 1 : end]) != e["old"]:
                wrong.append(f"{e['file']} line {e['line']} is not what the change replaces")
                continue
            path.write_bytes("".join([*lines[: e["line"] - 1], e["new"], *lines[end:]]).encode())
        shown = []
        for name in sorted({e["file"] for e in solution["edits"]}) if not wrong else ():
            for line in difflib.unified_diff(*((root / name).read_bytes().decode().splitlines(keepends=True) for root in (old, new)), f"a/{name}", f"b/{name}"):
                shown.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
        if not wrong and "".join(shown) != solution["diff"]:
            wrong.append("the diff shown is not the change made")
        if not solution["edits"]:
            wrong.append("there is no change")
        checks = [Check(name="change", kind="constraint", passed=not wrong, detail="; ".join(wrong[:3]) or "it applies to the code that was sent, and touches no test")]
        if wrong:
            return checks

        whole = min(600.0, 30 + seconds * solution["tests"])
        failing = [f["test"] for f in solution["failing"]]
        after = _pytest(new, whole)
        again = _pytest(new, whole) if after else None
        missing = [t for t in failing if not after or not after[(*_named(t), "passed")]]
        broken = [name for (_, name, how), n in after.items() if how == "failed"] if after else ["the run did not end"]
        count = sum(after.values()) if after else 0
        if after and sum(n for (_, _, how), n in after.items() if how != "skipped") != solution["tests"]:
            broken.append(f"{count} tests ran, and there were {solution['tests']}")
        checks.append(Check(name="tests", kind="independent", passed=not missing and not broken, detail="; ".join([*(f"{t} still fails" for t in missing[:3]), *(f"failed: {b}" for b in broken[:3])]) or f"all {solution['tests']} tests pass in a fresh copy"))
        checks.append(Check(name="repeat", kind="independent", passed=after is not None and after == again, detail="a second run ended the same way" if after and after == again else "a second run ended differently"))
        fine = []
        for t in failing[:_ALONE]:
            alone = _pytest(old, seconds + 20, t)
            if alone and alone[(*_named(t), "passed")]:
                fine.append(t)
        checks.append(Check(name="fault", kind="baseline", passed=not fine, detail=f"passes without the change too: {', '.join(fine[:3])}" if fine else f"{min(len(failing), _ALONE)} of the failing tests fail again on the old code"))
        return checks
