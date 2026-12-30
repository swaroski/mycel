from __future__ import annotations

import datetime as dt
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


@skill("forecasting.outlook", "1.1.0")
def outlook(past: np.ndarray, horizon: int) -> Outlook:
    """Forecasts many related weekly series: each one's mean over the last 26
    weeks, times a season shared by all of them. With a year and a half of data it
    takes the middle of that and the series' own weeks of a year ago. Also returns how wrong the
    same rule was at earlier dates, pooled over all series."""
    import numpy as np

    def at(upto: int) -> np.ndarray:
        level = past[:, max(0, upto - RECENT) : upto].mean(1)
        shared = level[:, None] * _season(past[:, :upto].sum(0), horizon)
        return shared if upto < YEAR + RECENT else (shared + own(upto)) / 2

    def own(upto: int) -> np.ndarray:
        """Each series' own weeks of a year ago, moved by how much all of them
        grew since. It knows a Christmas product, and the shared season does not."""
        then, now = past[:, upto - YEAR - RECENT : upto - YEAR].sum(), past[:, upto - RECENT : upto].sum()
        weeks = np.stack([past[:, max(0, upto - YEAR + h - 1) : upto - YEAR + h + 2].mean(1) for h in range(horizon)], axis=1)
        return weeks * (now / then if then > 0 else 1.0)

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


@dataclass
class Hourly:
    method: str
    values: list[tuple[dt.datetime, float]]
    # The last stretch as long as the forecast, predicted from what came before it: when each day began, predicted, real.
    tested: list[tuple[dt.datetime, float, float]]
    # How far whole days were from what was said, as shares of it. Four of five days lay between them.
    low: float
    high: float


WEEK, HOUR = dt.timedelta(7), dt.timedelta(hours=1)


@skill("forecasting.hourly", "1.0.0")
def hourly(past: dict[dt.datetime, float], days: int) -> Hourly | None:
    """Forecasts an hourly series for some days ahead. Of a few simple rules it
    takes the one that did best on earlier stretches, and tests it on the last
    one. None if there is too little to learn from."""
    from statistics import mean, median

    end, first = max(past) + HOUR, min(past)
    ahead = dt.timedelta(days)
    # The same hour of the week before `until`, newest first.
    weeks = lambda at, until, most: [past[t] for k in range(1, 60) if (t := at - k * WEEK) < until and t in past][:most]  # noqa: E731

    def last_year(at: dt.datetime, until: dt.datetime) -> float | None:
        before, now = past.get(at - 52 * WEEK), [(past[t], past[t - 52 * WEEK]) for n in range(1, 28 * 24, 5) if (t := until - n * HOUR) in past and t - 52 * WEEK in past]
        level = sum(b for _, b in now)
        return before * sum(a for a, _ in now) / level if before is not None and level > 0 and len(now) > 60 else None

    rules = {
        "the same hour a week before": lambda at, until: (weeks(at, until, 1) or [None])[0],
        "the average of the same hour in 4 weeks": lambda at, until: mean(w) if (w := weeks(at, until, 4)) else None,
        "the middle of the same hour in 8 weeks": lambda at, until: median(w) if (w := weeks(at, until, 8)) else None,
        "the same hour a year before, at the present level": last_year,
    }

    def tried(rule, until: dt.datetime) -> list[tuple[dt.datetime, float, float]] | None:
        out = []
        for d in range(days):
            hours = [until + dt.timedelta(d, h * 3600) for h in range(24)]
            if all(h in past for h in hours):
                said = [rule(h, until) for h in hours]
                if None in said:
                    return None
                out.append((hours[0], sum(said), sum(past[h] for h in hours)))
        return out

    off = lambda rows: sum(abs(p - r) for _, p, r in rows)  # noqa: E731
    cuts = [end - n * ahead for n in range(1, 6) if end - n * ahead - first >= dt.timedelta(28)]
    if len(cuts) < 2:
        return None
    held = {name: [tried(rule, c) for c in cuts] for name, rule in rules.items()}
    known = {name: rounds for name, rounds in held.items() if None not in rounds and rounds[0] and any(rounds[1:])}
    if not known:
        return None
    best = min(known, key=lambda name: sum(off(rows) for rows in known[name][1:]))
    values = [(at, rules[best](at, end)) for at in (end + n * HOUR for n in range(24 * days))]
    if any(v is None for _, v in values):
        return None
    shares = sorted(r / p for rows in known[best] for _, p, r in rows if p > 0) or [1.0]
    return Hourly(best, values, known[best][0], min(1.0, shares[len(shares) // 10]), max(1.0, shares[-1 - len(shares) // 10]))
