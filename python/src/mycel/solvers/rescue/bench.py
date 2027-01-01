from __future__ import annotations

import io
import math
import zipfile

from mycel.bench import fetched, near_best, solve_rows

ABOUT = "the orienteering problems of Tsiligirides (1984), as kept by KU Leuven, with the best scores in the table of a thesis at TalTech. One van collects as much as it can on the way to one charity within a time limit. A point is a donation and its score the weight. Driving takes whole minutes and is rounded up, so a published score can lie just out of reach. Shares between charities and more than one van are not tested."
AT_ONCE = 4
URL = "https://www.mech.kuleuven.be/en/mim/op/instances/TsiligiridesOP"
SHA = {
    1: "973ef6a5e82012fff6ebaa68096615be68111ab90b230e42dcf787db941deef7",
    2: "1fca710dd4b9ba644403f2d2d855bc85969bd97f32b8860ab7c1b48cbb78547c",
    3: "546b3cd571544e9cb5b1989c8731b97cb01219894f65b277652ff5291ce55a4f",
}
# The best score for each time limit, from https://digikogu.taltech.ee/en/Download/e884acce-52bd-4b7a-82ee-cdfd9efdbcd0 (table A.1).
BEST = {
    1: {15: 45, 20: 65, 25: 90, 30: 110, 35: 135, 40: 155, 46: 175, 50: 190, 55: 205, 60: 225, 65: 240, 70: 260, 73: 265, 75: 270, 80: 280, 85: 285},
    2: {15: 120, 20: 200, 23: 210, 25: 230, 27: 230, 30: 265, 32: 300, 35: 320, 38: 360, 40: 395, 45: 450},
    3: {15: 170, 20: 200, 25: 260, 30: 320, 35: 390, 40: 430, 45: 470, 50: 520, 55: 550, 60: 580, 65: 610, 70: 640, 75: 670, 80: 710, 85: 740, 90: 770, 95: 790, 100: 800, 105: 800, 110: 800},
}


def cases(quick: bool) -> list[str]:
    every = [f"set {k}, limit {t}" for k, v in BEST.items() for t in v]
    return every[::12] if quick else every[::4]


def run(case: str) -> dict:
    which, limit = (int(w.split()[1]) for w in case.split(", "))
    with zipfile.ZipFile(io.BytesIO(fetched("orienteering", f"set{which}.zip", f"{URL}{which}", SHA[which]))) as z:
        name = next(n for n in z.namelist() if n.endswith(".txt") and int(n[:-4].split("_")[-1]) == limit)
        lines = [[float(x) for x in line.split()] for line in z.read(name).decode().splitlines() if line.strip()]
    first, last, *points = lines[1:]
    step = 1400 // limit  # minutes of a day for one unit of time
    places = {"van": first[:2], "end": last[:2], **{f"p{i}": p[:2] for i, p in enumerate(points) if p[2]}}
    # The way ends at the charity, so the van is home at once from there.
    travel = [{"from": a, "to": b, "minutes": 0 if (a, b) == ("end", "van") else math.ceil(math.dist(p, q) * step - 1e-9)} for a, p in places.items() for b, q in places.items() if a != b]
    close = f"{limit * step // 60:02d}:{limit * step % 60:02d}"
    r, seconds = solve_rows(
        "food-rescue",
        {
            "donations": [{"donation": f"p{i}", "kg": p[2], "ready": "00:00", "spoils": "23:59"} for i, p in enumerate(points) if p[2]],
            "charities": [{"charity": "end", "people": 1, "opens": "00:00", "closes": close}],
            "vans": [{"van": "van", "room": 100000, "starts": "00:00", "ends": close}],
            "travel": travel,
        },
        parameters={"stop": 0, "fairness": 0},
    )
    stops, at, length = r.solution.get("stops", []), first[:2], 0.0
    for s in stops:
        there = places[s["place"]] if s["place"] in places else places[s["donation"]]
        at, length = there, length + math.dist(at, there)
    found, best = sum(s["kg"] for s in stops if s["place"] == "end"), BEST[which][limit]
    return {"status": r.status, "points": len(points), "found": found, "published_best": best, "gap": round(1 - found / best, 4), "length": round(length, 2), "limit": limit, "one_at_a_time": r.baseline.get("saved_kg"), "seconds": seconds}


def summary(rows: list[dict]) -> dict:
    return {**near_best(rows), "within_the_limit": f"{sum(r['length'] <= r['limit'] + 1e-6 for r in rows)} of {len(rows)}"}
