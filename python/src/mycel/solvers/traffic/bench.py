from __future__ import annotations

import csv
import os
import tempfile
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "public road networks from Transportation Networks for Research (Stabler, Bar-Gera and Sall), against the published flows, which are balanced far more finely than any count of traffic. The files are for academic research. Lower is better."
SOURCE = "https://raw.githubusercontent.com/bstabler/TransportationNetworks/master"
FOLDER = {"SiouxFalls": "SiouxFalls", "Anaheim": "Anaheim", "Barcelona": "Barcelona", "Winnipeg": "Winnipeg"}
SECONDS = 60
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return list(FOLDER)[: 1 if quick else None]


def fetched(case: str, part: str) -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "traffic" / f"{case}_{part}.tntp"
    if not path.exists():
        request = urllib.request.Request(f"{SOURCE}/{FOLDER[case]}/{path.name}", headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(1 << 24)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_text("utf-8")


def network(case: str) -> tuple[list[dict], list[dict]]:
    text, through = fetched(case, "net"), 1
    for line in text.splitlines():
        if "<FIRST THRU NODE>" in line:
            through = int(line.split(">")[1].split()[0])
    # Nobody drives through a zone, so each is split into a start and an end.
    out, into = (lambda n: f"{n} out" if n < through else str(n)), (lambda n: f"{n} in" if n < through else str(n))
    rows = [line.replace(";", "").split() for line in text.split("<END OF METADATA>")[1].splitlines() if line.strip() and not line.lstrip().startswith("~")]
    roads = [{"from": out(int(r[0])), "to": into(int(r[1])), "capacity": r[2], "minutes": r[4], "b": r[5], "power": r[6]} for r in rows]
    trips, origin = [], 0
    for line in fetched(case, "trips").split("<END OF METADATA>")[1].splitlines():
        if line.startswith("Origin"):
            origin = int(line.split()[1])
        elif line.strip()[:1].isdigit():
            for pair in line.replace(" ", "").split(";"):
                if ":" in pair:
                    to, count = pair.split(":")
                    if float(count) > 0 and int(to) != origin:
                        trips.append({"from": out(origin), "to": into(int(to)), "trips": count})
    return roads, trips


def run(case: str) -> dict:
    began, (roads, trips) = time.perf_counter(), network(case)
    with tempfile.TemporaryDirectory() as folder:
        files = {}
        for name, rows in (("roads", roads), ("trips", trips)):
            files[name] = str(Path(folder) / f"{name}.csv")
            with open(files[name], "w", newline="") as f:
                writer = csv.DictWriter(f, rows[0])
                writer.writeheader()
                writer.writerows(rows)
        r = Solver.load("traffic-planner").solve(Problem(datasets=files), time_limit=SECONDS)
    published = {}
    for line in fetched(case, "flow").splitlines()[1:]:
        if len(cells := line.replace(";", "").replace(":", "").split()) >= 3:
            published[int(cells[0]), int(cells[1])] = float(cells[2])
    plain = lambda name: int(name.split()[0])  # noqa: E731
    known = [published[plain(x["from"]), plain(x["to"])] for x in r.solution["roads"]]
    area = lambda flows: sum(float(x["minutes"]) * v * (1 + float(x["b"]) / (float(x["power"]) + 1) * (v / float(x["capacity"])) ** float(x["power"])) for x, v in zip(roads, flows))  # noqa: E731
    mine = [x["flow"] for x in r.solution["roads"]]
    return {
        "roads": len(roads), "pairs_of_places": len(trips), "status": r.status, "gap": r.metrics["gap"],
        "above_best_objective": round(area(mine) / area(known) - 1, 8), "flows_off_by": round(sum(abs(a - b) for a, b in zip(mine, known)) / sum(known), 6),
        "everyone_on_the_free_way_off_by": round(r.baseline["vehicle_hours"] / r.metrics["vehicle_hours"] - 1, 3), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "balances_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "worst_above_best_objective": max(r["above_best_objective"] for r in rows), "worst_flows_off_by": max(r["flows_off_by"] for r in rows),
    }
