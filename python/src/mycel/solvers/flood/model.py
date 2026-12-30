"""Rain to runoff by curve number and the NRCS unit hydrograph, then through channels by the
Muskingum method and through basins by their volume. All series are m³ per time step."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

# The dimensionless unit hydrograph of the US soil service (NEH 630, chapter 16): time and flow, as shares of those of the peak.
TIME = np.array([*(i / 10 for i in range(21)), 2.2, 2.4, 2.6, 2.8, 3.0, 3.2, 3.4, 3.6, 3.8, 4.0, 4.5, 5.0])
FLOW = np.array([0, 0.03, 0.1, 0.19, 0.31, 0.47, 0.66, 0.82, 0.93, 0.99, 1, 0.99, 0.93, 0.86, 0.78, 0.68, 0.56, 0.46, 0.39, 0.33, 0.28, 0.207, 0.147, 0.107, 0.077, 0.055, 0.04, 0.029, 0.021, 0.015, 0.011, 0.005, 0])

KEPT = 3000  # waves kept in memory


@dataclass
class Net:
    step: float  # hours
    rain: np.ndarray  # mm in each step, with dry ones after the storm
    share: float  # of the storage that fills before anything runs off
    kind: dict[str, str]
    to: dict[str, str | None]
    order: list[str]  # from the top of the network down
    facts: dict[str, dict[str, float]]
    pieces: dict[str, int]
    seen: dict = field(default_factory=dict)
    count: int = 0


def runoff(mm: np.ndarray, curve: float, share: float) -> np.ndarray:
    """What runs off in each step."""
    storage = 25400 / curve - 254
    fallen = np.maximum(0, np.cumsum(mm) - share * storage)
    return np.diff(fallen**2 / np.maximum(fallen + storage, 1e-12), prepend=0.0)


def unit(lag: float, step: float) -> np.ndarray:
    """The share of the runoff of one step that arrives in each step after it."""
    peak = step / 2 + lag
    # Exact under the straight lines between the points of the table.
    fine = np.unique(np.concatenate([TIME * peak, np.arange(0, math.ceil(5 * peak / step) + 1) * step]))
    height = np.interp(fine / peak, TIME, FLOW)
    area = np.concatenate([[0], np.cumsum(np.diff(fine) * (height[1:] + height[:-1]) / 2)])
    return np.diff(np.interp(np.arange(0, math.ceil(5 * peak / step) + 1) * step, fine, area)) / area[-1]


def route(flow: np.ndarray, hours: float, x: float, step: float, pieces: int) -> np.ndarray:
    """A wave after a channel, by Muskingum in equal pieces."""
    from scipy.signal import lfilter

    k = hours / pieces
    if step > 2 * k * (1 - x):
        return flow  # through within the step
    down = 2 * k * (1 - x) + step
    for _ in range(pieces):
        flow = lfilter([(step - 2 * k * x) / down, (step + 2 * k * x) / down], [1, -(2 * k * (1 - x) - step) / down], flow)
    return flow


def run(net: Net, changes: list[tuple[str, str, float]] = [], rain: float = 1.0) -> dict[str, dict]:  # noqa: B006
    """What passes each element, what goes over, and what is left in it."""
    facts = {n: dict(f) for n, f in net.facts.items()}
    for element, column, change in changes:
        facts[element][column] += change
    seconds, out, keys = net.step * 3600, {}, {}
    above: dict[str, list[str]] = {n: [] for n in net.order}
    for n in net.order:
        if (down := net.to[n]) is not None:
            above[down].append(n)
        f = facts[n]
        # Most combinations of measures share most of their waves, so each is worked out once.
        # A key names an element with all that shapes its wave, and numbers stand for the keys above.
        key = n, rain, *(v for c, v in f.items() if c != "capacity"), *(keys[m] for m in above[n])
        if key not in net.seen:
            if len(net.seen) > KEPT:
                net.seen.clear()
            net.count += 1
            net.seen[key] = net.count, _one(net, n, f, sum((out[m]["flow"] for m in above[n]), np.zeros(len(net.rain))), rain)
        keys[n], out[n] = net.seen[key]
        if net.kind[n] == "channel":
            limit = f["capacity"]
            out[n] = {**out[n], "limit": limit, "over": np.maximum(0, out[n]["into"] - limit * seconds)}
    return out


def _one(net: Net, n: str, f: dict[str, float], into: np.ndarray, rain: float) -> dict:
    seconds = net.step * 3600
    if net.kind[n] == "catchment":
        depth = runoff(net.rain * rain, f["curve_number"], net.share)
        flow = np.convolve(depth, unit(f["lag_hours"], net.step))[: len(net.rain)] * f["area_km2"] * 1000
        return {"flow": flow, "over": None, "left": 0.0}
    if net.kind[n] == "channel":
        flow = route(into, f["travel_hours"], f["x"], net.step, net.pieces[n])
        return {"flow": flow, "into": into, "peak": float(into.max()) / seconds, "left": float(into.sum() - flow.sum())}
    level, highest, room, most, gone, spilled = 0.0, 0.0, f["volume"], f["release"] * seconds, [], []
    for v in into.tolist():
        level += v
        let = min(level, most)
        spill = max(0.0, level - let - room)
        level -= let + spill
        highest = max(highest, level + spill)
        gone.append(let + spill)
        spilled.append(spill)
    flow = np.array(gone)
    return {"flow": flow, "over": np.array(spilled), "peak": highest, "limit": room, "left": float(into.sum() - flow.sum())}


def overflow(result: dict[str, dict]) -> float:
    return sum(float(r["over"].sum()) for r in result.values() if r["over"] is not None)
