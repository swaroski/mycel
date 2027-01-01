"""What does not fit with the rest."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from collections.abc import Sequence
from statistics import fmean as mean
from statistics import median

from . import skill

USUAL, WINDOW = 14, 28  # days it takes to know what is usual, and the most it looks back


@dataclass
class Rise:
    first: int  # days, counted from the first in the bill
    last: int
    compared: list[int]
    over: bool  # back to what it was


def expected(cost: list, usual: list[int], day: int):
    """The middle value of the same weekdays among the usual days."""
    return median([cost[d] for d in usual if (d - day) % 7 == 0] or [cost[d] for d in usual])


def _limit(cost: list[float], usual: list[int], least: float, share: float) -> float:
    """How far over the expected cost a day has to be."""
    level = median(cost[d] for d in usual)
    off = median(abs(cost[d] - expected(cost, [u for u in usual if u != d], d)) for d in usual) * 1.4826
    return max(least, share * level, 5 * off)


def _monthly(cost: list[float], start: dt.date, day: int) -> bool:
    """Whether the same charge fell on this day of the month before."""
    today = start + dt.timedelta(day)
    before = (today.replace(day=1) - dt.timedelta(1))
    before = before.replace(day=min(today.day, before.day))
    near = [cost[d] for d in range((before - start).days - 1, (before - start).days + 2) if 0 <= d < day]
    return bool(near) and cost[day] <= 1.2 * max(near)


@skill("anomalies.rises", "1.0.0")
def rises(cost: list[float], start: dt.date, least: float, share: float) -> list[Rise]:
    """Stretches of days that cost more than the days before them, with the
    weekday and charges that come every month taken into account."""
    out: list[Rise] = []
    usual, day = list(range(min(USUAL, len(cost)))), USUAL
    while day < len(cost):
        window = usual[-WINDOW:]
        limit = _limit(cost, window, least, share)
        high = lambda d, by: cost[d] > expected(cost, window, d) + by  # noqa: E731
        if not high(day, limit) or _monthly(cost, start, day) and not (day + 1 < len(cost) and high(day + 1, limit)):
            usual.append(day)
            day += 1
            continue
        # It lasts until two days in a row are back to what they were, or the bill ends.
        last = day
        while last + 1 < len(cost) and (high(last + 1, limit / 2) or last + 2 < len(cost) and high(last + 2, limit / 2)):
            last += 1
        # The bill's own last day is often not complete.
        over = last < len(cost) - 2
        out.append(Rise(day, last, window, over))
        # Costs that stay up become usual, so that a second rise on top of the first is seen.
        seen = day + USUAL
        if last < seen:
            usual, day = [*window], last + 1
            continue
        usual, day = list(range(day, seen)), seen
        while day <= last and not cost[day] > expected(cost, usual[-WINDOW:], day) + _limit(cost, usual[-WINDOW:], least, share):
            usual.append(day)
            day += 1
        if day <= last:
            out[-1].last, out[-1].over = day - 1, False
    return out


def _even(values: list[float]) -> list[float]:
    """The values without what each weekday does to them."""
    n = len(values)
    middle = [sum(values[max(0, i - 3) : i + 4]) / len(values[max(0, i - 3) : i + 4]) for i in range(n)]
    inside = range(3, n - 3)
    if min(values) >= 0 and all(middle[i] > 0 for i in inside):
        times = [median(values[i] / middle[i] for i in inside if i % 7 == w) for w in range(7)]
        if min(times) > 0.2:
            return [v / times[i % 7] for i, v in enumerate(values)]
    plus = [median(values[i] - middle[i] for i in inside if i % 7 == w) for w in range(7)]
    return [v - plus[i % 7] for i, v in enumerate(values)]


@skill("anomalies.shifts", "1.0.0")
def shifts(values: list[float], least: float, sure: float = 5.0) -> list[Rise]:
    """Days on which a daily figure began to run higher or lower, by at least
    `least`. Means of one, three and seven days are held against the four weeks
    before, or against their line where they have a clear trend, and have to lie
    `sure` standard errors away."""
    n = len(values)
    if n <= USUAL:
        return []
    even = _even(values)
    # Two lags, so that a figure that wanders does not look quiet.
    steps = [[a - b for a, b in zip(even[lag:], even)] for lag in (1, 7)]
    noise = max(*(1.4826 * median(abs(x - median(all_)) for x in all_) / 2**0.5 for all_ in steps), 1e-12)

    def away(usual: list[int], day: int, k: int) -> tuple[float, float]:
        """How far the mean of `k` days lies from what was usual, and in standard errors."""
        m, x, y = len(usual), mean(usual), mean(even[d] for d in usual)
        spread = sum((d - x) ** 2 for d in usual)
        slope = sum((d - x) * (even[d] - y) for d in usual) / spread
        ahead = day + (k - 1) / 2 - x
        error = 1 / k + 1 / m
        # A figure that has fallen scatters less than it did, so these days count by themselves too.
        here = max(noise, 1.4826 * median(abs(even[d] - y - slope * (d - x)) for d in usual))
        if abs(slope) * spread**0.5 > sure * here:
            y, error = y + slope * ahead, error + ahead**2 / spread
        off = mean(even[day : day + k]) - y
        return off, off / (here * error**0.5)

    out: list[Rise] = []
    was: float | None = None  # the level before the last change that lasts
    usual, day = list(range(USUAL)), USUAL
    while day < n:
        window = usual[-WINDOW:]
        hit = next((k for k in (7, 3, 1) if day + k <= n and abs((a := away(window, day, k))[0]) > least and abs(a[1]) > sure + (k == 1)), 0)
        if not hit:
            usual.append(day)
            day += 1
            continue
        # The mean moves before its first day does, so look for the stretch that stands out most.
        way = 1 if away(window, day, hit)[0] > 0 else -1
        first = max(((way * away(window, d, k)[0] * k**0.5, d) for d in range(day, min(day + hit, n)) for k in range(1, min(USUAL, n - d) + 1)), key=lambda x: x[0])[1]
        window = (usual + list(range(day, first)))[-WINDOW:]
        level = mean(even[d] for d in window)
        jump = mean(even[first : first + 3]) - level
        # It is over when the next day, and three days taken together, are more than half way back.
        last = first
        while last + 1 < n and max(even[last + 1] * way, mean(even[last + 1 : last + 4]) * way) > (level + jump / 2) * way:
            last += 1
        if last < n - 2 and last - first + 1 < USUAL:
            out.append(Rise(first, last, window, True))
            usual, day = usual + list(range(day, first)), last + 1
            continue
        # What lasts is the new usual, so that a second change on top of it is seen.
        if out and not out[-1].over:
            out[-1].last, out[-1].over = first - 1, True
        if was is None or abs(mean(even[first : first + 7]) - was) > abs(level - was) / 2:
            out.append(Rise(first, n - 1, window, False))
            was = level
        else:  # back to what it was before the last change
            was = None
        usual, day = list(range(first, min(first + 7, n))), first + 7
    return out


@skill("anomalies.outliers", "1.0.0")
def outliers(values: Sequence[float], reach: float = 10.0) -> tuple[list[int], float, float]:
    """The places of values that lie farther from the middle one than `reach`
    times the width of the middle half, and the two ends of that half. Finds
    none where fewer than five values differ."""
    ordered = sorted(values)
    if len(set(ordered)) < 5:
        return [], 0.0, 0.0
    low, middle, high = (ordered[int(len(ordered) * q)] for q in (0.25, 0.5, 0.75))
    return ([i for i, v in enumerate(values) if abs(v - middle) > reach * (high - low)] if high > low else []), low, high
