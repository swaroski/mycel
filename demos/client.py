"""What the demos share: calls to a Mycel server. Needs only Python."""

import base64
import json
import os
import sys
import time
import urllib.request

SERVER = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:4000"


def call(path, body=None, raw=False):
    headers = {"content-type": "application/json"}
    if token := os.environ.get("MYCEL_TOKEN"):
        headers["authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(SERVER + path, data, headers), timeout=60) as r:
        return r.read() if raw else json.load(r)


def run(solver, files, **problem):
    """Solves and waits. `files` maps each dataset to the text of its table. Gives the id and the result."""
    sent = [{"name": f"{role}.csv", "content": base64.b64encode(text.encode()).decode()} for role, text in files.items()]
    body = {"objective": "", "constraints": [], "parameters": {}, "seed": 0, **problem, "datasets": {role: f"{role}.csv" for role in files}}
    return wait(call("/api/solves", {"solver": solver, "problem": body, "files": sent})["id"])


def wait(solve):
    while (now := call(f"/api/solves/{solve}"))["status"] == "running":
        time.sleep(0.3)
    return solve, now


def example(solver):
    """The problem that comes with a solver, and its tables by dataset."""
    asked = call(f"/api/solvers/{solver}/example")
    text = {f["name"]: base64.b64decode(f["content"]).decode() for f in asked["files"]}
    given = {k: v for k, v in asked["problem"].items() if k != "datasets" and v is not None}
    return {role: text[name] for role, name in asked["problem"]["datasets"].items()}, given


def track(solve):
    return call(f"/api/solves/{solve}/problems", {})


def solve(solver, change=None):
    """Solves the solver's own example, with its files changed if asked. Takes its problems in."""
    asked = call(f"/api/solvers/{solver}/example")
    if change:
        for f in asked["files"]:
            if f["name"] in change:
                f["content"] = base64.b64encode(change[f["name"]](base64.b64decode(f["content"]).decode()).encode()).decode()
    done, now = wait(call("/api/solves", {"solver": solver, "problem": asked["problem"], "files": asked["files"]})["id"])
    assert now["status"] == "solved", now
    print(f"{solver}: {track(done)}")
    return done


def problem(kind, subject):
    found = [p["id"] for p in call("/api/problems")["problems"] if (p["kind"], p["subject"]) == (kind, subject)]
    assert len(found) == 1, (kind, subject, found)
    return found[0]


def act(problem, **what):
    call(f"/api/problems/{problem}", {"version": call(f"/api/problems/{problem}")["version"], "do": what})


def state(problem):
    return call(f"/api/problems/{problem}")["state"]
