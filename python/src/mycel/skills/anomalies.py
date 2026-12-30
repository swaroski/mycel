"""What does not fit with the rest."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from collections.abc import Sequence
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
