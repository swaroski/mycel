"""What a building normally uses at each hour of the week and temperature, and
where it used more. Plain least squares, without any library."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from statistics import median

SEASON = 10  # days to each side that show whether the building runs higher or lower than its yearly pattern
HOUR = dt.timedelta(hours=1)
DAYTIME = range(7, 20)  # heating and cooling follow the weather differently by day


@dataclass
class Hour:
    at: dt.datetime
    kwh: float
    celsius: float | None = None

    @property
    def slot(self) -> int:
        return self.at.weekday() * 24 + self.at.hour


def solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gauss with pivots. A column that says nothing new gets weight 0."""
    n = len(b)
    m = [[*row, y] for row, y in zip(a, b)]
    used = []
    for c in range(n):
        p = max((r for r in range(n) if r not in used), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-9 * (1 + a[c][c]):
            used.append(p)
            m[p] = [0.0] * (n + 1)
            m[p][c] = 1.0
            continue
        used.append(p)
        for r in range(n):
            if r != p and m[r][c]:
                f = m[r][c] / m[p][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[p])]
    return [m[p][n] / m[p][c] for c, p in enumerate(used)]


class Normal:
    """One level for each hour of the week, plus slopes on the temperature."""

    def __init__(self, hours: list[Hour], weather: bool = True):
        warm = sorted(h.celsius for h in hours if h.celsius is not None)
        self.knots = [warm[len(warm) * q // 10] for q in (2, 5, 8)] if weather and len(warm) >= 0.8 * len(hours) and len(warm) > 500 else []
        self.middle = warm[len(warm) // 2] if warm else 0.0
        self.slopes: list[float] = []
        self.shift: dict[tuple[int, bool], float] = {}
        self._fit(hours)
        for _ in range(2):  # odd hours must not shape what counts as normal
            off = [h.kwh - self.expected(h) for h in hours]
            limit = 5 * 1.4826 * median(abs(o) for o in off)
            kept = [h for h, o in zip(hours, off) if abs(o) <= limit]
            if limit <= 0 or len(kept) < 0.7 * len(hours) or len({h.slot for h in kept}) < len(self.level):
                break
            self._fit(kept)
        self._season(hours)

    def _features(self, h: Hour) -> list[float]:
        if not self.knots:
            return []
        t = self.middle if h.celsius is None else h.celsius
        bends = [t, *(max(0.0, t - k) for k in self.knots)]
        rest = [0.0] * len(bends)
        return bends + rest if h.at.hour in DAYTIME else rest + bends

    def _fit(self, hours: list[Hour]) -> None:
        slots = defaultdict(list)
        for h in hours:
            slots[h.slot].append((h.kwh, self._features(h)))
        n = 8 if self.knots else 0
        a, b, means = [[0.0] * n for _ in range(n)], [0.0] * n, {}
        for slot, seen in slots.items():
            y0 = sum(y for y, _ in seen) / len(seen)
            x0 = [sum(x[k] for _, x in seen) / len(seen) for k in range(n)]
            means[slot] = (y0, x0)
            for y, x in seen:
                d = [x[k] - x0[k] for k in range(n)]
                for i in range(n):
                    if d[i]:
                        b[i] += d[i] * (y - y0)
                        for j in range(n):
                            a[i][j] += d[i] * d[j]
        self.slopes = solve(a, b) if n else []
        self.level = {slot: y0 - sum(w * x for w, x in zip(self.slopes, x0)) for slot, (y0, x0) in means.items()}
        self.usual = sum(y for y, _ in means.values()) / len(means)

    def _season(self, hours: list[Hour]) -> None:
        """Holidays, terms and slow changes: the usual distance from the pattern in the days around."""
        days = defaultdict(list)
        for h in hours:
            days[h.at.toordinal(), h.at.hour in DAYTIME].append(h.kwh - self.expected(h))
        shift = {}
        for day in range(min(d for d, _ in days), max(d for d, _ in days) + 1):
            for daytime in (True, False):
                near = [o for d in range(day - SEASON, day + SEASON + 1) for o in days.get((d, daytime), ())]
                shift[day, daytime] = median(near) if near else 0.0
        self.shift = shift

    def expected(self, h: Hour) -> float:
        pattern = self.level.get(h.slot, self.usual) + sum(w * x for w, x in zip(self.slopes, self._features(h)))
        return max(0.0, pattern + self.shift.get((h.at.toordinal(), h.at.hour in DAYTIME), 0.0))


def error(hours: list[Hour], weather: bool = True) -> float | None:
    """How far the pattern is off on weeks it has not seen, as a share of mean
    use: root mean square over four rounds, each leaving out every fourth week."""
    week = [(h.at - hours[0].at).days // 7 for h in hours]
    if max(week) < 7:
        return None
    total = 0.0
    for turn in range(4):
        normal = Normal([h for h, w in zip(hours, week) if w % 4 != turn], weather)
        total += sum((h.kwh - normal.expected(h)) ** 2 for h, w in zip(hours, week) if w % 4 == turn)
    mean = sum(h.kwh for h in hours) / len(hours)
    return (total / len(hours)) ** 0.5 / mean if mean else None


@dataclass
class Event:
    first: dt.datetime
    last: dt.datetime
    kwh: float
    expected: float


def unusual(hours: list[Hour], normal: Normal) -> list[Event]:
    """Stretches of at least three hours well above normal."""
    off = [h.kwh - normal.expected(h) for h in hours]
    by_hour = defaultdict(list)
    for h, o in zip(hours, off):
        by_hour[h.at.weekday() > 4, h.at.hour].append(abs(o))
    mean = sum(h.kwh for h in hours) / len(hours)
    spread = {k: max(1.4826 * median(v), 0.02 * mean) for k, v in by_hour.items()}
    z = [o / spread[h.at.weekday() > 4, h.at.hour] for h, o in zip(hours, off)]
    # Three times the usual distance for an hour, or twice for a whole six hours.
    high = [x > 3 for x in z]
    for i in range(len(z) - 5):
        if hours[i + 5].at - hours[i].at <= 6 * HOUR and sum(min(x, 4) for x in z[i : i + 6]) > 12:
            for k in range(i, i + 6):
                high[k] = high[k] or z[k] > 1
    out, run = [], []
    for i in range(len(hours) + 1):
        near = i < len(hours) and (not run or hours[i].at - hours[run[-1]].at <= 2 * HOUR)
        if i < len(hours) and high[i] and near:
            run.append(i)
        elif run and (not near or i == len(hours) or hours[i].at - hours[run[-1]].at >= 2 * HOUR):
            if len(run) >= 3:
                part = range(run[0], run[-1] + 1)
                out.append(Event(hours[run[0]].at, hours[run[-1]].at, sum(hours[k].kwh for k in part), sum(normal.expected(hours[k]) for k in part)))
            run = [i] if i < len(hours) and high[i] else []
    return sorted(out, key=lambda e: e.expected - e.kwh)
