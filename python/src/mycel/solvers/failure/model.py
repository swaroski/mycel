"""Lifetimes as a Weibull distribution, with lives that have not ended in a failure counted for what they show: that the
part lasted at least that long."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq
from scipy.special import gammainc
from scipy.stats import chi2

LEAST = 3  # failures
STEEPEST = 50.0


@dataclass
class Wear:
    state: str  # wears out, no wear shown, fails early or too few failures
    shape: float = 0.0
    scale: float = 0.0
    low: tuple[float, float] = (0.0, 0.0)  # shape and scale at the lower end of what the history allows
    high: tuple[float, float] = (0.0, 0.0)

    def lasts(self, age: float) -> float:
        return math.exp(-((age / self.scale) ** self.shape))


def fit(ages: np.ndarray, failed: np.ndarray, sure: float) -> Wear:
    """Maximum likelihood. The interval of the shape comes from the likelihood itself, which suits few failures."""
    n = int(failed.sum())
    if n < LEAST or len(set(ages[failed])) < 2:
        return Wear("too few failures")
    top = float(ages.max())
    log = np.log(ages / top)
    ended = float(log[failed].sum())

    def scale(k: float) -> float:
        return math.exp(min(700.0, math.log(float(np.exp(k * log).sum()) / n) / k))

    def likely(k: float) -> float:
        return n * math.log(k) - n * math.log(float(np.exp(k * log).sum()) / n) + (k - 1) * ended

    def slope(k: float) -> float:
        w = np.exp(k * log)
        return float((w * log).sum() / w.sum()) - 1 / k - ended / n

    shape = STEEPEST if slope(STEEPEST) <= 0 else brentq(slope, 1e-3, STEEPEST, xtol=1e-12)
    line = likely(shape) - chi2.ppf(sure, 1) / 2
    low = brentq(lambda k: likely(k) - line, 1e-4, shape, xtol=1e-10)
    high = brentq(lambda k: likely(k) - line, shape, STEEPEST, xtol=1e-10) if likely(STEEPEST) < line else STEEPEST
    state = "wears out" if low > 1 else "fails early" if high < 1 else "no wear shown"
    return Wear(state, shape, scale(shape) * top, (low, scale(low) * top), (high, scale(high) * top))


def average(shape: float, scale: float) -> float:
    return scale * math.gamma(1 + 1 / shape)


def yearly(shape: float, scale: float, planned: float, failure: float, age: float | None) -> float:
    """Cost a year of replacing at `age`, or at the failure if that comes first. Without an age, only at the failure."""
    if age is None:
        return 365.25 * failure / average(shape, scale)
    x = (age / scale) ** shape
    lasts = math.exp(-x)
    return 365.25 * (planned * lasts + failure * (1 - lasts)) / (average(shape, scale) * float(gammainc(1 / shape, x)))


def best_age(wear: Wear, planned: float, failure: float) -> int | None:
    """The whole number of days at which replacing costs least, or None if waiting for the failure does."""
    k, scale = wear.shape, wear.scale
    if wear.state != "wears out" or planned >= failure:
        return None

    def past(x: float) -> float:
        # Below 0 while one more day in service is still worth its risk.
        done = average(k, 1.0) * float(gammainc(1 / k, x**k))
        return k * x ** (k - 1) * done + math.exp(-(x**k)) - failure / (failure - planned)

    if past(20.0) <= 0:
        return None
    day = brentq(past, 1e-9, 20.0) * scale
    cost = lambda age: yearly(k, scale, planned, failure, age)  # noqa: E731
    age = min((max(1, math.floor(day)), math.floor(day) + 1), key=cost)
    return age if cost(age) < cost(None) * (1 - 1e-6) else None


def off_curve(ages: np.ndarray, failed: np.ndarray, wear: Wear) -> float:
    """The largest distance between the share still working as counted (Kaplan and Meier) and as fitted."""
    left, far = 1.0, 0.0
    for age in np.unique(ages[failed]):
        after = left * (1 - ((ages == age) & failed).sum() / (ages >= age).sum())
        far, left = max(far, abs((left + after) / 2 - wear.lasts(age))), after
    return float(far)
