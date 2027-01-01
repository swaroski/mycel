from __future__ import annotations

import calendar

from mycel.bench import fetched, near_best, solve_rows

ABOUT = "the Rio Grande at Otowi Bridge in New Mexico, mean flow of every month from 1990 to 2019 (US Geological Survey, public domain). The reservoir, the well, the three users and what water is worth to them are invented. The best value is worked out a second way, as a flow of least cost through a network of months (network simplex, from NetworkX). Harvests, losses and minimums are not tested."
AT_ONCE = 3
URL = "https://waterservices.usgs.gov/nwis/stat/?format=rdb&sites=08313000&statReportType=monthly&statTypeCd=mean&parameterCd=00060&startDT=1990-01&endDT=2019-12"
SHA = "5edbbe14b60e521dccdf74a1179098bbd011452d4ff5efd0448958f3af9ac603"
# What a unit is worth, the share of the mean flow it asks for, and how much of that in each month.
USERS = {
    "town": (9, 0.15, [1] * 12),
    "orchards": (5, 0.35, [0, 0, 0.5, 1, 1.8, 2.4, 2.6, 2.2, 1.2, 0.3, 0, 0]),
    "hay": (2, 0.5, [0, 0, 0.3, 1.2, 2, 2.5, 2.5, 2, 1.2, 0.3, 0, 0]),
}
PUMPING = 3


def cases(quick: bool) -> list[str]:
    return [f"room for {months} months" for months in ((2,) if quick else (0, 1, 2, 4, 8, 16))]


def flows() -> dict[str, int]:
    """The water of every month, in cubic feet per second for a day. The file also says when it was fetched, which is left out."""
    part = lambda raw: "\n".join(" ".join(line.split("\t")[-3:]) for line in raw.decode().splitlines() if line.startswith("USGS")).encode()  # noqa: E731
    rows = [line.split() for line in fetched("usgs", "otowi.txt", URL, SHA, part).decode().splitlines()]
    return {f"{y}-{int(m):02d}": round(float(q) * calendar.monthrange(int(y), int(m))[1]) for y, m, q in rows}


def most_value(river: dict[str, int], wants: dict[tuple[str, str], int], room: int, pump: int) -> int:
    import networkx as nx

    g, months = nx.DiGraph(), list(river)
    g.add_node("end", demand=sum(river.values()) + pump * len(months))
    for i, p in enumerate(months):
        g.add_node(("river", p), demand=-river[p])
        g.add_node(("well", p), demand=-pump)
        g.add_edge(("river", p), "end", weight=0)
        g.add_edge(("well", p), "end", weight=0)
        if room and i + 1 < len(months):
            g.add_edge(("river", p), ("river", months[i + 1]), weight=0, capacity=room)
        for u, (worth, _, _) in USERS.items():
            g.add_edge((u, p), "end", weight=-worth, capacity=wants[u, p])
            g.add_edge(("river", p), (u, p), weight=0)
            g.add_edge(("well", p), (u, p), weight=PUMPING)
    return -nx.network_simplex(g)[0]


def run(case: str) -> dict:
    river, months = flows(), int(case.split()[2])
    mean = sum(river.values()) / len(river)
    room, pump = round(mean * months), round(mean / 20)
    wants = {(u, p): round(mean * share * season[int(p[5:]) - 1]) for u, (_, share, season) in USERS.items() for p in river}
    data = {
        "demands": [{"user": u, "period": p, "demand": d, "value": USERS[u][0]} for (u, p), d in wants.items()],
        "sources": [{"source": "river", "period": p, "available": q, "cost": 0} for p, q in river.items()] + [{"source": "well", "period": p, "available": pump, "cost": PUMPING} for p in river],
    }
    if room:
        data["storage"] = [{"source": "river", "capacity": room}]
    best = most_value(river, wants, room, pump)
    r, seconds = solve_rows("water-optimizer", data)
    found = round(r.metrics.get("net_value", 0))
    return {"status": r.status, "months": len(river), "net_value": found, "best_by_network_flow": best, "gap": round(1 - found / best, 9), "same_cut_for_everyone": round(r.baseline.get("net_value", 0)), "seconds": seconds}


summary = near_best
