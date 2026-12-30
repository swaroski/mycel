from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Mandl's network of 15 stops and 15,570 trips with line plans published for it, taken as one hour. The fleet, the bus size and the frequencies are chosen here, so the figures cannot be set beside those of the papers."
SOURCE = "https://raw.githubusercontent.com/RenatoArbex/TransitNetworkDesign/d673ab1ae1d61c104a2bcb99224c37ad2cefa8f6/Mandl/Mandl1/"
FILES = {
    "mandl1_demand.txt": "88a0b90504136fc5fc63e080f720fe674c226319279d0ee19dfedc05c5f95533",
    "mandl1_links.txt": "7aefd6ae0f0c327a304345500e1cd6b6d42dd0e179e1cb62c1afa4bb6ee132b0",
    "literature_solutions_for_mandl1_20181025.txt": "c87e627a0e95a71732515b45f4bf73c3b7428cb60297700286e34255d813fecd",
}
PLANS = [f"{who} {lines}" for who, lines in [
    ("Mandl (1980)", "4 routes"), ("Baaj and Mahmassani (1991)", "6 lines"), ("Baaj and Mahmassani (1991)", "7 lines"), ("Baaj and Mahmassani (1991)", "8 lines"),
    ("Nikolic (2013)", "4 routes"), ("Nikolic (2013)", "6 routes"), ("Nikolic (2013)", "7 routes"), ("Nikolic (2013)", "8 routes"),
    ("Bagloee and Ceder (2011)", "12 routes"), ("Buba and Lee (2018)", "12 routes"),
]]  # fmt: skip
BUSES, ROOM = 100, 70
RATES = [1, 2, 3, 4, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60]
AT_ONCE = 1


def cases(quick: bool) -> list[str]:
    return PLANS[: 2 if quick else None]


def fetched(name: str) -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "mandl" / name
    if not path.exists():
        request = urllib.request.Request(SOURCE + name, headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != FILES[name]:
            raise ValueError(f"{name} is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_text("utf-8-sig")


def run(case: str) -> dict:
    links = {(a, b): float(m) for a, b, m in (x.split(",") for x in fetched("mandl1_links.txt").split()[1:])}
    text = [x.strip() for x in fetched("literature_solutions_for_mandl1_20181025.txt").splitlines()]
    at = text.index(case)
    rows = ["line,stop,minutes"]
    for n, route in enumerate(text[at + 2 : at + 2 + int(text[at + 1])], 1):
        stops = route.split("-")
        rows += [f"{n},{b},{links[a, b] if a else ''}" for a, b in zip(["", *stops], stops)]
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "lines.csv").write_text("\n".join(rows))
        trips = [x for x in fetched("mandl1_demand.txt").split()[1:] if float(x.split(",")[2])]
        (Path(folder) / "demand.csv").write_text("\n".join(["from,to,passengers", *trips]))
        r = Solver.load("public-transit").solve(
            Problem(
                datasets={"lines": str(Path(folder) / "lines.csv"), "demand": str(Path(folder) / "demand.csv")},
                constraints=[f"buses <= {BUSES}", "load <= 100%"],
                parameters={"capacity": ROOM, "frequencies": RATES, "layover": 0},
            )
        )
    m, b = r.metrics, r.baseline
    return {"lines": int(text[at + 1]), "status": r.status, "minutes": m.get("minutes_per_passenger"), "simple_way": b.get("minutes_per_passenger"), "highest_load": m.get("highest_load"), "simple_way_load": b.get("highest_load"), "gap": m.get("gap"), "seconds": round(r.record["seconds"], 1)}


def summary(rows: list[dict]) -> dict:
    good = [r for r in rows if r["status"] == "solved"]
    fair = [r for r in good if r["simple_way_load"] <= 1]
    return {
        "solved": f"{len(good)} of {len(rows)}",
        "proven_best_or_within_1_percent": sum(r["gap"] <= 0.01 for r in good),
        "simple_way_overfills_buses": sum(r["simple_way_load"] > 1 for r in good),
        "mean_saving_where_it_does_not": f"{sum(1 - r['minutes'] / r['simple_way'] for r in fair) / len(fair):.1%}" if fair else None,
    }
