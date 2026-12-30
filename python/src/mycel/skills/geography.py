from __future__ import annotations

import math

from . import skill

EARTH = 6371.0088  # kilometres, the mean radius


@skill("geography.distance", "1.0.0")
def distance(a: tuple[float, float], b: tuple[float, float], radius: float = EARTH) -> float:
    """The way over the ground between two points given as latitude and
    longitude in degrees, in the unit of `radius`."""
    (p, l), (q, m) = (tuple(map(math.radians, x)) for x in (a, b))
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin((m - l) / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(min(1.0, h)))
