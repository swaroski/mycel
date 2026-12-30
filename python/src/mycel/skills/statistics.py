from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from . import skill

if TYPE_CHECKING:
    import numpy as np


@skill("statistics.bootstrap_interval", "1.0.0")
def bootstrap_interval(units: Sequence[Any], statistic: Callable[[list[Any]], float], seed: int = 0, draws: int = 2000, level: float = 0.95) -> tuple[float, float]:
    """The range a statistic falls in when whole units (products, documents)
    are resampled with replacement. It needs no distribution assumption."""
    import random

    pick = random.Random(seed)
    found = sorted(statistic(pick.choices(units, k=len(units))) for _ in range(draws))
    cut = (1 - level) / 2
    return found[int(cut * draws)], found[min(draws - 1, int((1 - cut) * draws))]


@skill("statistics.holm", "1.0.0")
def holm(p: Sequence[float]) -> list[float]:
    """Chance figures corrected for how many were asked for at once, in the
    order given. Below 0.05, all of them together err in at most 5% of cases."""
    out, largest = [0.0] * len(p), 0.0
    for i, k in enumerate(sorted(range(len(p)), key=p.__getitem__)):
        largest = max(largest, min(1.0, p[k] * (len(p) - i)))
        out[k] = largest
    return out


@skill("statistics.variance", "1.0.0")
def variance(groups: list[np.ndarray]) -> dict[str, float]:
    """Whether several groups share one average: one-way analysis of variance."""
    import numpy as np
    from scipy import stats

    zero = groups[0][0]
    groups = [g - zero for g in groups]
    # A second pass on what is left after the average removes the rounding of the first.
    everything = np.concatenate(groups)
    middle = everything.mean()
    groups = [g - middle for g in groups]
    total = np.concatenate(groups).mean()
    means = [g.mean() + (g - g.mean()).mean() for g in groups]
    between = math.fsum(len(g) * (m - total) ** 2 for g, m in zip(groups, means))
    within = math.fsum(float(x) for g, m in zip(groups, means) for x in (g - m) ** 2)
    k, n = len(groups), len(everything)
    f = between / (k - 1) / (within / (n - k)) if within else math.inf
    return {"f": f, "between": k - 1, "within": n - k, "p": float(stats.f.sf(f, k - 1, n - k))}


@skill("statistics.pool", "1.0.0")
def pool(studies: list[tuple[float, float]], level: float) -> dict[str, float]:
    """One result from several studies, each given as a difference and its
    standard error. The studies may differ in truth (DerSimonian and Laird)."""
    from scipy import stats

    w = [1 / e**2 for _, e in studies]
    fixed = math.fsum(a * d for a, (d, _) in zip(w, studies)) / math.fsum(w)
    q = math.fsum(a * (d - fixed) ** 2 for a, (d, _) in zip(w, studies))
    k = len(studies)
    apart = max(0.0, (q - (k - 1)) / (math.fsum(w) - math.fsum(a * a for a in w) / math.fsum(w)))
    v = [1 / (e**2 + apart) for _, e in studies]
    middle = math.fsum(a * d for a, (d, _) in zip(v, studies)) / math.fsum(v)
    error = 1 / math.sqrt(math.fsum(v))
    reach = float(stats.norm.ppf((1 + level) / 2)) * error
    return {"difference": middle, "standard_error": error, "low": middle - reach, "high": middle + reach, "between_studies": apart, "q": q, "disagreement": max(0.0, 1 - (k - 1) / q) if q else 0.0, "p_disagreement": float(stats.chi2.sf(q, k - 1))}
