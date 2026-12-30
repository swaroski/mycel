"""Cash at the end of each month, over many runs of the same business."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

RUNS = 10_000
MONTH = 365.25 / 12  # days
TENTH = 1.2815515655446004  # a normal draw is below minus this in one run of ten
TRY = "\0"  # starts the name of a change that is only tried once
LATEST = 3.0  # delays are not drawn further out than this


@dataclass
class Flow:
    name: str
    sign: int
    amount: float  # money a month, or a share of `of`
    low: float
    high: float
    swing: float
    delay: float  # days
    delay_high: float
    start: int | None  # months from the first one
    end: int | None
    every: int
    of: str | None
    change: str | None

    def due(self, month: int) -> bool:
        if self.start is None:
            return self.end is None or month <= self.end
        return self.start <= month and (self.end is None or month <= self.end) and (month - self.start) % self.every == 0


@dataclass
class Edit:
    change: str
    name: str
    by: float  # 0.1 for 10% more
    delay: float | None  # days, in place of the usual ones
    start: int
    sooner: float = 0.0


class World:
    """The same draws for every plan, so that two plans differ only in what is changed."""

    def __init__(self, flows: list[Flow], edits: list[Edit], months: int, together: float, seed: int):
        self.flows, self.edits, self.months, self.together, self.seed = flows, edits, months, together, seed
        self.names = sorted({f.name for f in flows})
        latest = [f.delay + (f.delay_high - f.delay) * LATEST / TENTH for f in flows]
        self.before = math.ceil(max(latest) / MONTH) + 1  # months of earlier sales that may still be paid
        self.common = self._normal(0)
        self.kept: dict[tuple, np.ndarray] = {}

    def _normal(self, stream: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        luck = np.random.default_rng([self.seed, stream])
        return luck.standard_normal(RUNS), luck.standard_normal(RUNS), luck.standard_normal((RUNS, self.before + self.months))

    def draws(self, name: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        level, late, swing = self._normal(1 + self.names.index(name))
        if self.together and any(f.name == name and f.sign > 0 for f in self.flows):
            a, b = math.sqrt(self.together), math.sqrt(1 - self.together)
            level, swing = a * self.common[0] + b * level, a * self.common[2] + b * swing
        return level, late, swing

    def touching(self, name: str) -> set[str]:
        """The changes that move a line, or a line that it is a share of."""
        near = {name} | {f.of for f in self.flows if f.name == name and f.of}
        return {f.change for f in self.flows if f.name in near and f.change} | {e.change for e in self.edits if e.name in near}

    def earned(self, name: str, plan: frozenset[str]) -> list[tuple[Flow, np.ndarray]]:
        """What falls due in each month, for each row of a line."""
        level, _, swing = self.draws(name)
        out = []
        for f in self.flows:
            if f.name != name or f.change and f.change not in plan:
                continue
            size = np.maximum(0.0, f.amount + np.where(level < 0, f.amount - f.low, f.high - f.amount) * level / TENTH)
            on = np.array([f.due(m) for m in range(-self.before, self.months)], float)
            value = size[:, None] * np.maximum(0.0, 1 + f.swing * swing) * on
            if f.of:
                value = value * sum((v for _, v in self.earned(f.of, plan)), np.zeros(1))
            for e in self.edits:
                if e.name == name and e.change in plan:
                    value[:, self.before + e.start :] *= 1 + e.by
            out.append((f, value))
        return out

    def paid(self, name: str, plan: frozenset[str]) -> np.ndarray:
        """What a line has brought or cost by the end of each month. What falls due is spread evenly over its month."""
        late, total = self.draws(name)[1], np.zeros((RUNS, self.months))
        moved = [e for e in self.edits if e.name == name and e.change in plan and (e.delay is not None or e.sooner)]
        last = max(moved, key=lambda e: (e.start, e.delay or 0.0), default=None)
        split = self.before + (last.start if last else self.months)
        for f, value in self.earned(name, plan):
            days = f.delay + (f.delay_high - f.delay) * np.clip(late, 0, LATEST) / TENTH
            old, new = value.copy(), value
            old[:, split:], new[:, :split] = 0, 0
            total += f.sign * self._by(old, days / MONTH)
            if last:
                total += f.sign * self._by(new, np.maximum(0.0, days - last.sooner if last.delay is None else np.full(RUNS, last.delay)) / MONTH)
        return total

    def _by(self, value: np.ndarray, wait: np.ndarray) -> np.ndarray:
        sums = np.concatenate([np.zeros((RUNS, 1)), np.cumsum(value, axis=1)], axis=1)

        def until(end: np.ndarray) -> np.ndarray:
            at = np.clip(end + self.before, 0, value.shape[1])
            whole = np.minimum(at.astype(int), value.shape[1] - 1)
            low = np.take_along_axis(sums, whole, axis=1)
            return low + (at - whole) * (np.take_along_axis(sums, whole + 1, axis=1) - low)

        return until(np.arange(1, self.months + 1)[None, :] - wait[:, None]) - until(-wait[:, None])

    def cash(self, plan: frozenset[str]) -> np.ndarray:
        """Without the money at the start."""
        total = np.zeros((RUNS, self.months))
        for name in self.names:
            key = (name, plan & self.touching(name))
            if key in self.kept:
                total += self.kept[key]
                continue
            part = self.paid(name, key[1])
            total += part
            if not any(c.startswith(TRY) for c in key[1]):
                self.kept[key] = part
        return total
