"""Runs Lean on a text."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from mycel import compute

# What runs code while a file is read, or changes how the rest of it is read.
# A word in a comment counts too: telling them apart is where mistakes are made.
_REFUSED = re.compile(r"#eval|\b(?:run_cmd|run_elab|run_meta|run_tac|by_elab|eval_expr|macro|macro_rules|elab|elab_rules|syntax|declare_syntax_cat|initialize|builtin_\w+|init|unsafe|implemented_by|extern|export|native_decide|native|simproc|dsimproc|simproc_decl|include_str|include_bytes|skipKernelTC)\b|\bLean\.|\bLean\b(?!-)")
_IMPORT = re.compile(r"\bimport\b(?:\s+all)?\s+([^\s]+)")
MAX_TEXT = 200_000
# Two threads with 64 MB of stack each. Lean sets aside far more by itself, and
# does not start where memory is limited, as in the server's sandbox.
SMALL = ["-j2", "-s65536"]


def refused(text: str) -> str | None:
    """Why this text will not be given to Lean, if it will not."""
    if len(text) > MAX_TEXT:
        return f"is longer than {MAX_TEXT:,} characters"
    if found := _REFUSED.search(text):
        return f"has the word `{found[0]}` on line {text.count(chr(10), 0, found.start()) + 1}, which can run code or change the language"
    if other := [m for m in _IMPORT.findall(text) if m.split(".")[0] not in ("Init", "Std")]:
        return f"imports {other[0]}, and only Init and Std are here"
    return None


def run(program: str, args: list[str], folder: Path, seconds: float, **env: str) -> tuple[int | None, str]:
    """The exit code, or None when it had to be stopped, and what was printed."""
    home = compute.lean()
    assert home
    path = f"{home / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin"
    return compute.execute([home / "bin" / program, *args], folder, seconds, **{"PATH": path, **env})


def compiled(text: str, folder: Path, seconds: float) -> tuple[bool, list[tuple[int, int, str, str]]]:
    """Compiles a text to `Main.olean` in `folder`. Whether Lean ended by itself,
    and what it said: line, column, severity and text."""
    (folder / "Main.lean").write_text(text, "utf-8")
    code, out = run("lean", [*SMALL, "--json", "-o", "Main.olean", "Main.lean"], folder, seconds)
    said = []
    for line in out.splitlines():
        try:
            m = json.loads(line)
            said.append((m["pos"]["line"], m["pos"]["column"], m["severity"], m["data"]))
        except (ValueError, KeyError, TypeError):
            if line.strip():
                said.append((0, 0, "error", line.strip()[:300]))
    return code is not None, said
