from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from queue import SimpleQueue

from . import skill


@skill("execution.run_tests", "1.0.0")
class Runner:
    """Runs chosen tests of a Python project with changed files, many at a time
    and each in a copy of its own, and can say which lines they used."""

    def __init__(self, project: Path, seconds: float, count: int = 8):
        self.folder, self.seconds = tempfile.TemporaryDirectory(), seconds
        self.free: SimpleQueue = SimpleQueue()
        self.workers = []
        # Nothing of the caller's environment, which may hold keys, reaches the code under test.
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.folder.name, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}
        for n in range(count):
            copy = Path(self.folder.name, str(n), "project")
            shutil.copytree(project, copy)
            w = subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("_tests.py")), str(copy)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd=self.folder.name)
            self.workers.append(w)
            self.free.put(w)

    def __call__(self, files: dict[str, str], tests: list[str], whole: float, trace: bool = False, stop: bool = False) -> dict | None:
        w = self.free.get()
        try:
            w.stdin.write(json.dumps({"files": files, "tests": tests, "seconds": self.seconds, "whole": whole, "trace": trace, "stop": stop}) + "\n")
            w.stdin.flush()
            return json.loads(w.stdout.readline() or "null")
        finally:
            self.free.put(w)

    def close(self) -> None:
        for w in self.workers:
            w.kill()
            w.wait()
            w.stdin.close()
            w.stdout.close()
        self.folder.cleanup()
