"""How conversions grow with spend: a x spend^b, with b between 0 and 1, so that
each further unit of money brings a little less."""

from __future__ import annotations

from dataclasses import dataclass
from math import exp, log
from random import Random

USUAL, STEEP, FLAT = 0.7, 0.95, 0.2  # b where nothing is known, and how far it may go
SPREAD = 0.15  # how far b usually lies from that, as a standard deviation


@dataclass
class Curve:
    a: float
    b: float
    unsure: float = 0.0  # of b, as a standard deviation

    def at(self, spend: float) -> float:
        return self.a * spend**self.b if spend > 0 else 0.0


def fit(weeks: dict[str, list[tuple[float, float]]]) -> dict[str, Curve]:
    """A curve for each campaign from its weeks of spend and conversions. What a
    campaign says about its own b counts as much as it is sure of it, and the
    rest comes from the others."""
    told: dict[str, tuple[float, float]] = {}
    for name, rows in weeks.items():
        points = [(log(s), log(c + 0.5)) for s, c in rows if s > 0]
        if len(points) < 4:
            continue
        x, y = sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)
        across = sum((p[0] - x) ** 2 for p in points)
        if across < 1e-6:
            continue
        b = sum((p[0] - x) * (p[1] - y) for p in points) / across
        off = sum((p[1] - y - b * (p[0] - x)) ** 2 for p in points) / max(1, len(points) - 2)
        told[name] = b, max(off, 1e-4) / across
    weight = {n: 1 / (v + SPREAD**2) for n, (_, v) in told.items()}
    prior = (sum(weight[n] * min(max(b, 0), 1) for n, (b, _) in told.items()) + USUAL / SPREAD**2) / (sum(weight.values()) + 1 / SPREAD**2)
    out = {}
    for name, rows in weeks.items():
        b, v = told.get(name, (prior, 1e9))
        b = min(STEEP, max(FLAT, (b / v + prior / SPREAD**2) / (1 / v + 1 / SPREAD**2)))
        out[name] = level(rows, b, (1 / (1 / v + 1 / SPREAD**2)) ** 0.5)
    return out


def level(rows: list[tuple[float, float]], b: float, unsure: float = 0.0) -> Curve:
    """The curve of this b through the latest weeks, which count most."""
    recent = [(s, c) for s, c in rows[-8:] if s > 0]
    return Curve(sum(c for _, c in recent) / sum(s**b for s, _ in recent) if recent else 0.0, b, unsure)


def drawn(weeks: dict[str, list[tuple[float, float]]], curves: dict[str, Curve], r: Random) -> dict[str, Curve]:
    """Other curves that the same weeks allow: b anywhere it may lie, and the level by chance."""
    together, out = r.gauss(0, SPREAD / (len(weeks) + 1) ** 0.5), {}
    for name, rows in weeks.items():
        c = curves[name]
        b = min(STEEP, max(FLAT, r.gauss(c.b, c.unsure) + together * (c.unsure / SPREAD) ** 2))
        recent = [w for w in rows[-8:] if w[0] > 0]
        out[name] = level(r.choices(recent, k=len(recent)), b) if recent else c
    return out


def divide(curves: dict[str, Curve], value: dict[str, float], least: dict[str, float], most: dict[str, float], budget: float) -> dict[str, float]:
    """The spend at which the last unit of money earns the same in every campaign
    that is not at a limit of its own, and never less than it costs."""

    def spend(price: float) -> dict[str, float]:
        out = {}
        for n, c in curves.items():
            earns = value[n] * c.a * c.b
            out[n] = min(most[n], max(least[n], exp(log(earns / price) / (1 - c.b)) if earns > 0 else 0.0))
        return out

    low, high = 1.0, 1e9
    if sum(spend(low).values()) <= budget:
        return spend(low)
    for _ in range(200):
        middle = (low * high) ** 0.5
        low, high = (middle, high) if sum(spend(middle).values()) > budget else (low, middle)
    return spend(high)
