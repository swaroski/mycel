"""How the sales of one item answer to its price: units = exp(a + b * log(price) + trend + season), fitted by Poisson
quasi-likelihood, which also takes periods without a sale. Periods next to each other may resemble each other."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats

LEAST, MOVES, VARIED, ROUNDS = 20, 3, 0.02, 3
YEAR = 365.25


@dataclass
class Effect:
    state: str  # known, unclear, hardly varied or too short
    value: float = 0.0
    low: float = 0.0
    high: float = 0.0
    noise: float = 0.0  # spread of sales around the fitted curve, as a share of them


def controls(day: np.ndarray) -> np.ndarray:
    """A level, a trend, and one wave a year where there is a year to see it in."""
    span = max(1.0, day[-1] - day[0])
    columns = [np.ones(len(day)), (day - day[0]) / span - 0.5]
    if span >= YEAR:
        columns += [np.sin(2 * np.pi * day / YEAR), np.cos(2 * np.pi * day / YEAR)]
    return np.stack(columns, 1)


def effect(day: np.ndarray, price: np.ndarray, units: np.ndarray, sure: float) -> Effect:
    if len(day) < LEAST or (units > 0).sum() < LEAST // 2:
        return Effect("too short")
    rest, log = controls(day), np.log(price / price[-1])
    left = log - rest @ np.linalg.lstsq(rest, log, rcond=None)[0]
    varied = (np.abs(np.diff(price)) > 1e-9).sum() >= MOVES and left.std() >= VARIED
    x = np.column_stack([rest, left]) if varied else rest
    n, k = x.shape
    curve, tie = np.log((units + units.mean()) / 2), 0.0
    for again in range(ROUNDS):
        for _ in range(100):
            mean = np.exp(np.clip(curve, -30, 30))
            root = np.sqrt(mean)
            a, y = _untie(x * root[:, None], tie), _untie(root * curve + (units - mean) / root, tie)
            b = np.linalg.lstsq(a, y, rcond=None)[0]
            step = x @ b - curve
            far = float(np.abs(step).max())
            curve = curve + step * min(1.0, 3 / max(far, 1e-12))
            if far < 1e-10:
                break
        mean = np.exp(np.clip(curve, -30, 30))
        off = (units - mean) / np.sqrt(mean)
        if again < ROUNDS - 1 and off.any():
            # Fitting makes neighbours look less alike than they are, so a little is added back.
            alike = off[1:] @ off[:-1] / (off @ off)
            tie = float(np.clip(alike + (1 + 3 * alike) * k / (2 * n), 0, 0.95))
    noise = float(np.sqrt(((units - mean) ** 2).sum() / (n - k)) / units.mean())
    if not varied or far > 1e-6:
        return Effect("unclear" if varied else "hardly varied", noise=noise)
    left_over, inverse = y - a @ b, np.linalg.inv(a.T @ a)
    # Two ways to work out the error, one for even and one for uneven noise. The larger one counts.
    error = np.sqrt(max((left_over**2).sum() * inverse[-1, -1], (((a @ inverse)[:, -1] * left_over) ** 2).sum() * n) / (n - k))
    wide, value = float(stats.t.ppf((1 + sure) / 2, n - k) * error), float(b[-1])
    return Effect("known" if value + wide < 0 else "unclear", value, value - wide, value + wide, noise)


def _untie(v: np.ndarray, tie: float) -> np.ndarray:
    """Takes out of each period what it shares with the one before."""
    return np.concatenate([v[:1] * np.sqrt(1 - tie**2), v[1:] - tie * v[:-1]])


def level(price: np.ndarray, units: np.ndarray, at: float, value: float, recent: int) -> float:
    """Units a period at the price `at`, from the last periods, each brought to that price."""
    return float((units[-recent:] * (at / price[-recent:]) ** value).mean())
