"""The search: many starts of differential evolution over the whole range, each finished by a
local method that uses slopes."""

from __future__ import annotations

import itertools
import math
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

EVERY = 6_000_000  # combinations up to which all are tried, when every parameter has steps
STARTS, ENOUGH, ROUNDS = 10, 4, 200  # starts, how many are enough when all agree, and rounds of each
BAD = 1e30


@dataclass
class Space:
    """`values` turns designs, one per row, into goals to make small and into overruns of limits,
    which are at most 0 when the limit is kept."""

    low: np.ndarray
    high: np.ndarray
    step: np.ndarray  # 0 for a parameter without steps
    values: Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]]
    margin: np.ndarray  # how far inside a limit to aim, so that rounding does not break it
    ends: float
    late: bool = False  # the time ran out, so another run may differ

    def over(self) -> bool:
        self.late = self.late or time.monotonic() > self.ends
        return self.late

    def snap(self, x: np.ndarray) -> np.ndarray:
        step = np.where(self.step > 0, self.step, 1.0)
        most = np.floor((self.high - self.low) / step + 1e-9)
        return np.where(self.step > 0, np.round(self.low + np.clip(np.round((x - self.low) / step), 0, most) * step, 12), np.clip(x, self.low, self.high))

    def judge(self, x: np.ndarray, aim: Callable[[np.ndarray], np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
        goals, over = self.values(x)
        value, total = aim(goals), np.maximum(over, 0).sum(axis=1)
        wrong = ~(np.isfinite(value) & np.isfinite(total))
        return np.where(wrong, BAD, value), np.where(wrong, BAD, np.where(over.max(axis=1, initial=0) <= 0, 0.0, total))


def better(a: tuple, b: tuple) -> np.ndarray:
    """Whether designs with (value, overrun) a are better than b: first the limits, then the goal."""
    return np.where((a[1] <= 0) & (b[1] <= 0), a[0] < b[0], a[1] < b[1])


def evolve(space: Space, aim: Callable, rng: np.random.Generator, rounds: int) -> np.ndarray:
    d = len(space.low)
    n = min(120, max(24, 10 * d))
    x = space.low + (rng.permuted(np.tile(np.arange(n), (d, 1)), axis=1).T + rng.random((n, d))) / n * (space.high - space.low)
    x = space.snap(x)
    seen = space.judge(x, aim)
    for _ in range(rounds):
        if space.over():
            break
        a, b, c = rng.integers(n, size=(3, n))
        best = int(np.lexsort(seen)[0])
        by, greedy = rng.uniform(0.4, 0.9, (n, 1)), rng.random((n, 1)) < 0.5
        new = np.where(greedy, x + by * (x[best] - x), x[c]) + by * (x[a] - x[b])
        keep = rng.random((n, d)) < rng.choice([0.3, 0.9], (n, 1))
        keep[np.arange(n), rng.integers(d, size=n)] = True
        new = np.where(keep, new, x)
        out = (new < space.low) | (new > space.high)
        new = space.snap(np.where(out, space.low + rng.random((n, d)) * (space.high - space.low), new))
        said = space.judge(new, aim)
        won = better(said, seen)
        x[won] = new[won]
        seen = tuple(np.where(won, s, o) for s, o in zip(said, seen))
        if not np.ptp(x, axis=0).any():
            break
    return x[int(np.lexsort(seen)[0])]


def polish(space: Space, x: np.ndarray, weight: np.ndarray, zero: np.ndarray, size: np.ndarray, steps: int = 200) -> np.ndarray:
    """Slides the parameters without steps down the slope. The largest weighted goal is what counts:
    minimize t with weight * (goal - zero) / size <= t and every limit kept."""
    from scipy.optimize import minimize

    free, wide = np.flatnonzero((space.step == 0) & (space.high > space.low)), space.high - space.low
    active = np.flatnonzero(weight > 0)
    if not len(free):
        return x

    def parts(z: np.ndarray) -> np.ndarray:
        """Everything that must be at least 0, for rows of moved parameters and t."""
        full = np.tile(x, (len(z), 1))
        full[:, free] = space.low[free] + z[:, :-1] * wide[free]
        goals, over = space.values(full)
        return np.nan_to_num(np.hstack([z[:, -1:] - weight[active] * (goals[:, active] - zero[active]) / size[active], -over - space.margin]), nan=-BAD, posinf=BAD, neginf=-BAD)

    def slopes(z: np.ndarray) -> np.ndarray:
        h = 1e-6
        moved = np.vstack([z + h * np.eye(len(z)), z - h * np.eye(len(z))])
        up, down = np.split(parts(moved), 2)
        return ((up - down) / (2 * h)).T

    at = (x[free] - space.low[free]) / wide[free]
    goals, _ = space.values(x[None])
    first = float((weight[active] * (goals[0, active] - zero[active]) / size[active]).max())
    if not math.isfinite(first):
        return x
    down = np.r_[np.zeros(len(free)), 1.0]
    with np.errstate(all="ignore"):
        try:
            found = minimize(lambda z: z[-1], np.r_[at, first], jac=lambda z: down, method="SLSQP", bounds=[(0, 1)] * len(free) + [(None, None)], constraints={"type": "ineq", "fun": lambda z: parts(z[None])[0], "jac": slopes}, options={"maxiter": steps, "ftol": 1e-14})
        except ValueError:
            return x
    if not np.isfinite(found.x).all():
        return x
    out = x.copy()
    out[free] = np.clip(space.low[free] + found.x[:-1] * wide[free], space.low[free], space.high[free])
    return out


def descend(space: Space, x: np.ndarray, weight: np.ndarray, zero: np.ndarray, size: np.ndarray) -> np.ndarray:
    """Polishes, and then tries the neighbors of parameters with steps, one and two at a time."""
    aim = scalar(weight, zero, size)
    judge = lambda y: tuple(v[0] for v in space.judge(y[None], aim))  # noqa: E731

    def finish(y: np.ndarray) -> np.ndarray:
        for _ in range(3):
            z = polish(space, y, weight, zero, size)
            if not better(judge(z), judge(y)):
                break
            y = z
        return y

    x = finish(x)
    stepped = np.flatnonzero((space.step > 0) & (space.high > space.low))
    moves = [m for m in itertools.product((-1, 0, 1), repeat=len(stepped)) if 0 < sum(map(abs, m)) <= 2] if len(stepped) <= 6 else [tuple(s * (i == k) for i in range(len(stepped))) for k in range(len(stepped)) for s in (-1, 1)]
    improved, tried = bool(moves), {tuple(x[stepped])}
    while improved and not space.over():
        improved = False
        for m in moves:
            y = x.copy()
            y[stepped] += np.array(m) * space.step[stepped]
            y = space.snap(y)
            if tuple(y[stepped]) in tried:
                continue
            tried.add(tuple(y[stepped]))
            y = polish(space, y, weight, zero, size, 40)
            if better(judge(y), judge(x)):
                x, improved = finish(y), True
                break
    return x


def scalar(weight: np.ndarray, zero: np.ndarray, size: np.ndarray) -> Callable[[np.ndarray], np.ndarray]:
    on = weight > 0
    return lambda goals: (weight[on] * (goals[:, on] - zero[on]) / size[on]).max(axis=1)


def every(space: Space, aim: Callable) -> np.ndarray | None:
    """The best of all combinations, when every parameter has steps and there are few enough."""
    if (space.step[space.high > space.low] == 0).any():
        return None
    levels = [np.round(np.arange(lo, hi + s * 1e-9, s), 12) if hi > lo else np.array([lo]) for lo, hi, s in zip(space.low, space.high, space.step)]
    total = math.prod(map(len, levels))
    if total > EVERY:
        return None
    best = None
    for start in range(0, total, 200_000):
        at = np.unravel_index(np.arange(start, min(total, start + 200_000)), [len(v) for v in levels])
        x = np.column_stack([v[i] for v, i in zip(levels, at)])
        value, over = space.judge(x, aim)
        k = int(np.lexsort((value, over))[0])
        if best is None or better((value[k], over[k]), best[0]):
            best = ((value[k], over[k]), x[k])
    return best[1]


def search(space: Space, weight: np.ndarray, zero: np.ndarray, size: np.ndarray, seed: list[int], starts: int = STARTS, known: list[np.ndarray] | None = None, rounds: int = ROUNDS) -> tuple[np.ndarray, float, bool]:
    """The best design found, the share of starts that ended as good, and whether all were tried."""
    aim, rounds = scalar(weight, zero, size), max(rounds, 60 * len(space.low))
    if (x := every(space, aim)) is not None:
        return x, 1.0, True
    tried, value, over = [descend(space, x, weight, zero, size) for x in known or []], np.zeros(0), np.zeros(0)
    first = len(tried)
    for k in range(starts):
        tried.append(descend(space, evolve(space, aim, np.random.default_rng([*seed, k]), rounds), weight, zero, size))
        value, over = space.judge(np.array(tried), aim)
        best = int(np.lexsort((value, over))[0])
        same = (over[first:] <= max(0.0, over[best])) & (value[first:] <= value[best] + 1e-5 * max(abs(value[best]), 1e-9))
        if space.over() or k + 1 >= ENOUGH and same.all():
            break
    return tried[best], float(same.mean()), False
