from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from . import skill


@skill("statistics.bootstrap_interval", "1.0.0")
def bootstrap_interval(units: Sequence[Any], statistic: Callable[[list[Any]], float], seed: int = 0, draws: int = 2000, level: float = 0.95) -> tuple[float, float]:
    """The range a statistic falls in when whole units (products, documents)
    are resampled with replacement. It needs no distribution assumption."""
    import random

    pick = random.Random(seed)
    found = sorted(statistic(pick.choices(units, k=len(units))) for _ in range(draws))
    cut = (1 - level) / 2
    return found[int(cut * draws)], found[min(draws - 1, int((1 - cut) * draws))]
