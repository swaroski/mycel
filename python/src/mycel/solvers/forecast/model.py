"""Forecasts many items at once. `sold` is items x periods and `first` the period in which each item was first sold."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# How fast a smoothed level follows new sales. 1 is the last period alone.
SPEEDS = np.array([0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0])
LEAST, ORIGINS, ROUNDS, ENOUGH = 6, 6, 3, 60
SIMPLE = "same period a year before"
KINDS = ("recent average", "smoothed level", "smoothed level with half the trend")
SHARED = ", season of all items"
METHODS = [SIMPLE, *KINDS, *(k + SHARED for k in KINDS)]


def season(sold: np.ndarray, first: np.ndarray, year: int, least: int) -> np.ndarray:
    """How far each period of the year lies above the year around it. All ones for an item without a clear season."""
    n, now = sold.shape
    out, half = np.ones((n, year)), year // 2
    if now < least:
        return out
    run = np.cumsum(np.pad(sold, ((0, 0), (1, 0))), axis=1)
    at = np.arange(half, now - half)
    # A year that starts and ends in the middle of a period, or a whole number of periods around the middle one.
    around = (run[:, at + half + 1] - run[:, at - half]) / year if year % 2 else (run[:, at + half] - run[:, at - half] + run[:, at + half + 1] - run[:, at - half + 1]) / (2 * year)
    good = (at[None] - half >= first[:, None]) & (around > 0)
    share = np.where(good, sold[:, at] / np.where(good, around, 1), 0)
    for s in range(year):
        seen = at % year == s
        count = good[:, seen].sum(1)
        out[:, s] = np.where(count, share[:, seen].sum(1) / np.maximum(count, 1), np.nan)
    live = np.arange(now)[None] >= first[:, None]
    long = now - first
    off = np.where(live, sold - np.where(live, sold, 0).sum(1, keepdims=True) / long[:, None], 0)
    whole = np.maximum((off**2).sum(1), 1e-300)
    like = (off[:, year:] * off[:, :-year]).sum(1) / whole
    # Whether the item resembles itself a year before more than chance would have it, at 95%.
    pairs = np.maximum(long - year, 1)
    clear = like * long / pairs > 1.645 / np.sqrt(pairs)
    out[~(clear & (long >= least) & np.isfinite(out).all(1) & (out.sum(1) > 0))] = 1
    return out / out.mean(1, keepdims=True)


def ahead(sold: np.ndarray, first: np.ndarray, year: int, horizon: int) -> np.ndarray:
    """Methods x items x periods ahead."""
    n, now = sold.shape
    every, first = np.arange(n), np.minimum(first, now - 1)
    long, t, steps = now - first, np.arange(now), np.arange(horizon)
    live = t[None] >= first[:, None]
    recent = np.minimum(year, long)
    parts = []
    for shape in (season(sold, first, year, 2 * year), np.repeat(season(sold.sum(0, keepdims=True), first.min(keepdims=True), year, 2 * year), n, axis=0)):
        usual = shape[:, t % year]
        x = np.where(usual > 0.1, sold / np.maximum(usual, 0.1), np.nan)
        # In a month in which nothing is ever sold, the sales say nothing about the level.
        x[every, first] = np.where(np.isnan(x[every, first]), sold[every, first], x[every, first])
        for k in range(1, now):
            x[:, k] = np.where(np.isnan(x[:, k]), x[:, k - 1], x[:, k])
        x = np.where(live, x, 0)
        run = np.cumsum(np.pad(x, ((0, 0), (1, 0))), axis=1)
        begin = np.minimum(4, long)
        level = np.repeat(((run[every, first + begin] - run[every, first]) / begin)[:, None], len(SPEEDS), axis=1)
        wrong = np.zeros_like(level)
        for k in range(now):
            miss = np.where(live[:, k][:, None], x[:, k][:, None] - level, 0)
            wrong += miss**2
            level = level + SPEEDS * miss
        best = (wrong > wrong.min(1, keepdims=True) * (1 + 1e-9) + 1e-12).argmin(1)
        level, speed = level[every, best], SPEEDS[best]
        age = np.where(live, t[None] - first[:, None], 0)
        middle = (long - 1) / 2
        slope = ((age - middle[:, None]) * x * live).sum(1) / np.maximum(long * (long**2 - 1) / 12, 1e-9)
        drift = slope[:, None] / 2 * (steps[None] + ((1 - (1 - speed) ** long) / speed)[:, None])
        average = (run[:, now] - run[every, now - recent]) / recent
        later = shape[:, (now + steps) % year]
        parts += [average[:, None] * later, level[:, None] * later, np.maximum(0, level[:, None] + drift) * later]
    if now >= year:
        again = sold[:, now - year + steps % year]
        parts.insert(0, np.where((long >= year)[:, None], again, parts[0]))
    else:
        parts.insert(0, parts[0])
    return np.stack(parts)


@dataclass
class Choice:
    pick: np.ndarray  # the method of each item
    record: np.ndarray  # how each method did over all items, 1 being the average method
    forecast: np.ndarray
    low: np.ndarray
    high: np.ndarray


class Planner:
    def __init__(self, sold: np.ndarray, first: np.ndarray, year: int, horizon: int, level: float):
        self.sold, self.first, self.year, self.horizon, self.level = sold, first, year, horizon, level
        self.step, self._made = max(1, horizon // 3), {}

    def at(self, cut: int) -> np.ndarray:
        if cut not in self._made:
            self._made[cut] = ahead(self.sold[:, :cut], self.first, self.year, self.horizon)
        return self._made[cut]

    def cuts(self, now: int) -> list[int]:
        """The earlier dates from which forecasts are tried, with nothing after `now` known."""
        return [c for j in range(ORIGINS) if (c := now - self.horizon - j * self.step) >= LEAST]

    def rounds(self) -> list[int]:
        """The dates at which the whole method is tested."""
        now = self.sold.shape[1]
        return [c for j in range(1, ROUNDS + 1) if len(self.cuts(c := now - j * self.horizon)) > 1]

    def choose(self, now: int, always: int | None = None) -> Choice:
        """The method for each item: its own record counts as much as the record over all items."""
        h, n = self.horizon, len(self.sold)
        cuts = self.cuts(now)
        off = np.stack([np.where((c - self.first >= LEAST)[None, :, None], self.at(c) - self.sold[None, :, c : c + h], np.nan) for c in cuts], axis=2)
        known = np.isfinite(off[0, :, :, 0]).any(1)
        size = np.sqrt(np.nansum(off**2, axis=(2, 3)) / np.maximum(1, np.isfinite(off).sum(axis=(2, 3)))).T
        rank = np.log(np.maximum(size, 0.01 * size.mean(1, keepdims=True)) + 1e-12)
        rank = np.where(known[:, None], rank - rank.mean(1, keepdims=True), 0)
        overall = rank.sum(0) / max(1, known.sum())
        pick = np.round(rank + overall, 9).argmin(1) if always is None else np.full(n, always)
        every = np.arange(n)
        mine, forecast = off[pick, every], self.at(now)[pick, every]
        # An item's spread: between how much its sales jump and how far its own forecasts were off.
        jump = np.array([np.abs(np.diff(self.sold[i, f:now])).mean() if now - f > 1 else 0.0 for i, f in enumerate(self.first)])
        spread = np.where(known, np.sqrt(jump * size[every, pick]), jump)
        use = known & (spread > 0)
        z, cut = mine[use] / spread[use][:, None, None], (1 - self.level) / 2
        # Forecasts from dates close together share their errors, so they count as fewer.
        apart = use.sum() * ((len(cuts) - 1) * self.step + h) / h
        share = max(0.0, cut - (1 - cut) / apart) if apart else 0.0
        low, high = np.zeros(h), np.zeros(h)
        for s in range(h if use.any() else 0):
            for wide in range(h):
                near = z[:, :, max(0, s - wide) : s + wide + 1]
                near = near[np.isfinite(near)]
                if len(near) >= ENOUGH:
                    break
            low[s], high[s] = np.quantile(near, [share, 1 - share])
        reach = spread[:, None]
        return Choice(pick, np.exp(overall), forecast, np.maximum(0, np.minimum(forecast, forecast - high * reach)), np.maximum(forecast, forecast - low * reach))
