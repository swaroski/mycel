from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import skill

if TYPE_CHECKING:
    import numpy as np

YEAR = 52
RECENT = 26


@dataclass
class Outlook:
    mean: np.ndarray  # series x week ahead
    # How far past quarters ended up from what this method said, over all series: 1.2 is 20% above.
    misses: np.ndarray


def _season(total: np.ndarray, horizon: int) -> np.ndarray:
    """The shape of the same weeks a year ago for all series together, against
    the half year before them. One series alone is too noisy to show a season."""
    import numpy as np

    n = len(total)
    if n < YEAR + RECENT:
        return np.ones(horizon)
    before = total[n - YEAR - RECENT : n - YEAR].mean()
    if before <= 0:
        return np.ones(horizon)
    return np.array([total[max(0, n - YEAR + h - 1) : n - YEAR + h + 2].mean() for h in range(horizon)]) / before


@skill("forecasting.outlook", "1.0.0")
def outlook(past: np.ndarray, horizon: int) -> Outlook:
    """Forecasts many related weekly series: each one's mean over the last 26
    weeks, times a season shared by all of them. Also returns how wrong the
    same rule was at earlier dates, pooled over all series."""
    import numpy as np

    def at(upto: int) -> np.ndarray:
        level = past[:, max(0, upto - RECENT) : upto].mean(1)
        return level[:, None] * _season(past[:, :upto].sum(0), horizon)

    n, found = past.shape[1], []
    for back in range(6):
        cut = n - horizon - 4 * back
        if cut < horizon:
            break
        said, was = at(cut).mean(1), past[:, cut : cut + horizon].mean(1)
        seen = said >= 3  # ratios of almost nothing say nothing
        found.append(np.clip(was[seen] / said[seen], 0.2, 4))
    misses = np.concatenate(found) if found else np.ones(1)
    return Outlook(at(n), misses if len(misses) else np.ones(1))
