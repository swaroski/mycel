from __future__ import annotations

import csv
import os
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from sys import modules

from mycel.core import Problem, Solver

ABOUT = "310 failures caused on purpose in two microservice systems, Sock Shop (ss) and Train Ticket (tt), from RCAEval (Pham et al., 2025). The method was adjusted on a third system, Online Boutique (ob). Its 30 faults in the code are listed because only its traces say which calls failed, and they are left out of the totals. Higher is better."
SOURCE = "https://huggingface.co/datasets/phamquiluan/RCAEval/resolve/8b6c06a7a15bcecdbf70b611a13b789c5925dc17/"
SHOP, TICKET = ("carts", "catalogue", "orders", "payment", "user"), ("ts-auth-service", "ts-order-service", "ts-route-service", "ts-train-service", "ts-travel-service")
SERVICES = {"re1ss": SHOP, "re1tt": TICKET}
# Faults in the code itself, with the logs, and how often each was repeated.
CODE_FAULTS = {
    "re3ss": {"carts_f1": 4, "carts_f3": 4, "carts_f4": 4, "front-end_f1": 3, "front-end_f2": 3, "front-end_f3": 3, "orders_f1": 3, "orders_f3": 3, "orders_f4": 3},
    "re3tt": {"ts-auth-service_f1": 4, "ts-auth-service_f2": 4, "ts-auth-service_f3": 4, "ts-auth-service_f4": 3, "ts-route-service_f1": 3, "ts-route-service_f2": 3, "ts-route-service_f3": 6, "ts-route-service_f4": 3},
    "re3ob": {"adservice_f3": 3, "adservice_f4": 3, "adservice_f5": 3, "cartservice_f1": 3, "currencyservice_f1": 3, **{f"emailservice_f{n}": 3 for n in range(1, 6)}},
}
TUNED = "re3ob"
AT_ONCE = 3  # a large case takes 1 GB


def failures(case: str) -> list[str]:
    suite, fault = case.split(" ")
    if suite in SERVICES:
        return [f"{suite}_{s}_{fault}_{n}" for s in SERVICES[suite] for n in range(1, 6)]
    return [f"{suite}_{kind}_{n}" for kind, times in CODE_FAULTS[suite].items() if kind.endswith(fault) for n in range(1, times + 1)]


def cases(quick: bool) -> list[str]:
    return ["re1ss cpu"] if quick else [*(f"{s} {f}" for s in SERVICES for f in ("cpu", "mem", "disk", "delay", "loss")), *(f"{s} f{n}" for s in CODE_FAULTS for n in range(1, 6 if s == TUNED else 5))]


def fetched(name: str) -> Path:
    """Downloaded once, 270 MB in all. MIT licence."""
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "rcaeval" / name
    if not path.exists():
        with urllib.request.urlopen(SOURCE + name, timeout=60) as reply:
            content = reply.read(1 << 26)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(f".{os.getpid()}")
        part.write_bytes(content)
        part.replace(path)
    return path


def written(failure: str, folder: Path) -> tuple[dict[str, str], str]:
    """One failure as the solver's files, and when it was caused."""
    import pyarrow.parquet as parquet

    table = parquet.read_table(fetched(f"{failure}/metrics.parquet"))
    times = table["time"].to_pylist()
    files = {"metrics": str(folder / "metrics.csv")}
    with open(files["metrics"], "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(("time", "service", "metric", "value"))
        for column in table.column_names[1:]:
            service, metric = column.rsplit("_", 1)
            # A gap in a counter means that nothing was counted.
            out.writerows((t, service, metric, 0 if v is None or v != v else v) for t, v in zip(times, table[column].to_pylist()))
    if failure.startswith("re3"):
        files["logs"] = str(folder / "logs.csv")
        table = parquet.read_table(fetched(f"{failure}/logs.parquet"))
        with open(files["logs"], "w", newline="") as f:
            out = csv.writer(f)
            out.writerow(("time", "service", "message"))
            out.writerows((int(str(t)[:10]), s, m) for t, s, m in zip(*(table[c].to_pylist() for c in ("timestamp", "container_name", "message"))) if s and m and m.strip())
    if failure.startswith(TUNED):
        files["traces"] = str(folder / "traces.csv")
        table = parquet.read_table(fetched(f"{failure}/traces.parquet"))
        with open(files["traces"], "w", newline="") as f:
            out = csv.writer(f)
            out.writerow(("time", "service", "operation", "span", "parent", "status"))
            out.writerows((t / 1000, *rest) for t, *rest in zip(*(table[c].to_pylist() for c in ("startTimeMillis", "serviceName", "operationName", "spanID", "parentSpanID", "statusCode"))))
    return files, fetched(f"{failure}/inject_time.txt").read_text().strip()


def _model(solver: Solver):
    return modules[type(solver).__module__].model


def run(case: str) -> dict:
    began, names = time.perf_counter(), failures(case)
    needed = [f"{n}/{f}" for n in names for f in ("metrics.parquet", "inject_time.txt", *(["logs.parquet"] if n.startswith("re3") else []), *(["traces.parquet"] if n.startswith(TUNED) else []))]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetched, needed))
    solver, passed, first, three, peak, found, off, services, plain = Solver.load("incident-finder"), 0, 0, 0, 0, 0, [], 0, 0
    for name in names:
        guilty = name.split("_")[1]
        with tempfile.TemporaryDirectory() as folder:
            files, start = written(name, Path(folder))
            told = solver.solve(Problem(datasets=files, parameters={"started": start}))
            # Without the start, and then the usual look at the peaks with it.
            data = solver.prepare(Problem(datasets=files), solver.Params())
            alone = solver.propose(data, 0, [], 0)[0]
            data.start = float(start)
            data.moved = [m for s in data.signals if (m := _model(solver).move(s, data.start))]
            lines = _model(solver).lines(data.log, data.start)
            plain += _model(solver).rank(data.signals, lines, data.calls, data.start)[0].service == guilty
        order = [s["service"] for s in told.solution["suspects"]]
        passed += told.status == "solved"
        first += order[0] == guilty
        three += guilty in order[:3]
        peak += solver.baseline(data).solution["suspects"][0]["service"] == guilty
        found += alone.solution["suspects"][0]["service"] == guilty
        off.append(abs(alone.solution["started"] - float(start)) / 60)
        services = max(services, told.metrics["suspects"])
    return {
        "failures": len(names), "services": services, "checked": passed, "first_guess_right": first, "in_first_three": three, "highest_peak_right": peak,
        "first_right_without_start": found, "first_right_without_traces": plain, "start_off_minutes": round(sorted(off)[len(off) // 2], 1), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    tuned = [r for r in rows if r["case"].startswith(TUNED)]
    rows = [r for r in rows if r not in tuned]
    n = sum(r["failures"] for r in rows)
    share = lambda key: f"{sum(r[key] for r in rows)} of {n}"  # noqa: E731
    return {
        "diagnoses_that_pass_every_check": share("checked"), "first_guess_right": share("first_guess_right"), "in_first_three": share("in_first_three"),
        "highest_peak_right": share("highest_peak_right"), "first_right_without_the_start": share("first_right_without_start"),
        **({"tuning_system_first_right_with_traces_and_without": f"{sum(r['first_guess_right'] for r in tuned)} and {sum(r['first_right_without_traces'] for r in tuned)} of {sum(r['failures'] for r in tuned)}"} if tuned else {}),
    }
