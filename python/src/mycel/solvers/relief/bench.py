from __future__ import annotations

from mycel.bench import near_best, solve_rows
from mycel.solvers.traffic.bench import network

ABOUT = "real road networks from Transportation Networks for Research (Stabler, Bar-Gera and Sall). The depots, stocks and priorities are invented, the needs are a tenth of the trips that end in each zone, and a road carries a part of its real capacity in each period, so that the roads are short. The least waiting is worked out a second way, as a flow of least cost through a network of places and periods (network simplex, from NetworkX). There is one item, and truck hours are not limited."
AT_ONCE = 2
# The network, its depots, the periods and by what the real capacity is divided.
CASES = {
    "SiouxFalls, 2 depots, 3 periods": ("SiouxFalls", ("10", "1"), 3, 100),
    "SiouxFalls, 3 depots, 6 periods": ("SiouxFalls", ("1", "13", "20"), 6, 200),
    "SiouxFalls, 4 depots, 12 periods": ("SiouxFalls", ("2", "7", "13", "24"), 12, 400),
    "Anaheim, 3 depots, 4 periods": ("Anaheim", ("1", "15", "30"), 4, 100),
    "Anaheim, 5 depots, 6 periods": ("Anaheim", ("3", "9", "18", "27", "36"), 6, 200),
}


def cases(quick: bool) -> list[str]:
    return list(CASES)[: 1 if quick else None]


def least_waiting(roads: list[dict], needs: list[dict], stock: dict[str, int], periods: int) -> int:
    import networkx as nx

    g = nx.DiGraph()
    g.add_node("rest", demand=sum(stock.values()) - sum(n["tons"] for n in needs))
    for d, tons in stock.items():
        g.add_node(("stock", d), demand=-tons)
        g.add_edge(("stock", d), "rest", weight=0)
    for t in range(periods):
        for r in roads:
            for a, b in ((r["from"], r["to"]), (r["to"], r["from"])):
                g.add_edge((a, t), (b, t), weight=0, capacity=r["tons_per_period"])
        for d in stock:
            g.add_edge(("stock", d), (d, t), weight=0)
    for n in needs:
        g.add_node(("need", n["place"]), demand=n["tons"])
        for t in range(periods):
            g.add_edge((n["place"], t), ("need", n["place"]), weight=n["priority"] * t)
        g.add_edge("rest", ("need", n["place"]), weight=n["priority"] * periods)
    return nx.network_simplex(g)[0]


def run(case: str) -> dict:
    name, depots, periods, part = CASES[case]
    links, trips = network(name)
    plain = lambda n: n.split()[0]  # noqa: E731
    roads: dict[frozenset, dict] = {}
    for r in links:
        a, b = plain(r["from"]), plain(r["to"])
        road = roads.setdefault(frozenset((a, b)), {"from": a, "to": b, "hours": max(0.01, float(r["minutes"]) / 60), "tons_per_period": 0})
        road["tons_per_period"] += round(float(r["capacity"]) / part)
    wanted: dict[str, float] = {}
    for t in trips:
        wanted[plain(t["to"])] = wanted.get(plain(t["to"]), 0.0) + float(t["trips"])
    needs = [{"place": p, "item": "food", "tons": round(v / 10), "priority": 1 + int(p) % 3} for p, v in wanted.items() if p not in depots and round(v / 10)]
    stock = {d: sum(n["tons"] for n in needs) // len(depots) for d in depots}
    least = least_waiting(list(roads.values()), needs, stock, periods)
    r, seconds = solve_rows("disaster-logistics", {"depots": [{"depot": d, "item": "food", "tons": v} for d, v in stock.items()], "needs": needs, "roads": list(roads.values())}, parameters={"periods": periods})
    waiting = lambda m: round(m.get("weighted_waiting", 0), 1)  # noqa: E731
    return {"status": r.status, "roads": len(roads), "places": len(needs), "waiting": waiting(r.metrics), "least_by_network_flow": least, "gap": round(waiting(r.metrics) / least - 1, 9), "most_urgent_first": waiting(r.baseline), "seconds": seconds}


summary = near_best
