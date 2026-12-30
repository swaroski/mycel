"""Runs a project's tests, once for each line of JSON it is sent: the changed
files, the tests to run, and whether to note the lines they use. Every run is a
fork of this process, so pytest is loaded once and nothing carries over."""

from __future__ import annotations

import json
import os
import resource
import select
import signal
import sys
import time
from pathlib import Path

import pytest


class TooSlow(BaseException):
    """Not an Exception, so that the code under test does not catch it."""


class Watch:
    def __init__(self, root: str, seconds: float, trace: bool):
        self.root, self.seconds, self.trace = root + os.sep, seconds, trace
        self.outcome: dict[str, str] = {}
        self.why: dict[str, str] = {}
        self.lines: dict[str, list] = {}

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        seen: dict[str, set[int]] = {}

        def line(frame, event, _):
            if event == "line":
                seen[frame.f_code.co_filename].add(frame.f_lineno)
            return line

        def call(frame, event, _):
            name = frame.f_code.co_filename
            if not name.startswith(self.root):
                return None
            seen.setdefault(name, set())
            return line

        def late(*_):
            raise TooSlow(f"no end after {self.seconds:g} seconds")

        signal.signal(signal.SIGALRM, late)
        signal.setitimer(signal.ITIMER_REAL, self.seconds, 0.5)
        if self.trace:
            sys.settrace(call)
        try:
            yield
        finally:
            sys.settrace(None)
            signal.setitimer(signal.ITIMER_REAL, 0)
        if self.trace:
            self.lines[item.nodeid] = [[name[len(self.root):], sorted(its)] for name, its in seen.items() if its]

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.outcome[report.nodeid] = "failed"
            self.why.setdefault(report.nodeid, str(getattr(report.longrepr, "reprcrash", None) and report.longrepr.reprcrash.message or report.longrepr)[:300])
        elif report.when == "call" or report.skipped:
            self.outcome.setdefault(report.nodeid, "passed" if report.passed else "skipped")

    def pytest_collectreport(self, report):
        if report.failed:
            self.outcome[report.nodeid or "collection"] = "failed"
            self.why[report.nodeid or "collection"] = str(report.longrepr)[-300:]


def child(job: dict, root: str, out: int) -> None:
    os.setsid()
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    quiet = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(quiet, fd)
    os.chdir(root)
    sys.path[:0] = [root, os.path.join(root, "src")]
    watch = Watch(root, job["seconds"], job.get("trace", False))
    stop = ["-x"] if job.get("stop") else []
    pytest.main(["-q", "-p", "no:cacheprovider", "--rootdir", root, *stop, *job["tests"]], plugins=[watch])
    with os.fdopen(out, "w") as pipe:
        json.dump({"outcome": watch.outcome, "why": watch.why, "lines": watch.lines}, pipe)


def run(job: dict, root: str) -> dict | None:
    """None when the run died or took too long as a whole."""
    kept = {name: Path(root, name).read_bytes() for name in job["files"]}
    for name, text in job["files"].items():
        Path(root, name).write_text(text, "utf-8")
    into, out = os.pipe()
    pid = os.fork()
    if not pid:
        os.close(into)
        try:
            child(job, root, out)
        finally:
            os._exit(0)
    os.close(out)
    said, end = b"", time.monotonic() + job["whole"]
    while (left := end - time.monotonic()) > 0 and select.select([into], [], [], left)[0]:
        if not (part := os.read(into, 1 << 16)):
            break
        said += part
    os.close(into)
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    os.waitpid(pid, 0)
    for name, content in kept.items():
        Path(root, name).write_bytes(content)
    try:
        return json.loads(said)
    except ValueError:
        return None


if __name__ == "__main__":
    for request in sys.stdin:
        print(json.dumps(run(json.loads(request), os.path.realpath(sys.argv[1]))), flush=True)
