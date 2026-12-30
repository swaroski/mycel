"""Follows the equations through time for many sets of constants at once, and fits them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from mycel.core import NeedsInput, Problem, TooLarge
from mycel.skills import formulas, tables

MAX_READINGS, MAX_STEPS, STARTS = 2000, 16_000, 64


@dataclass
class Twin:
    quantities: list[str]
    start: list[Any]
    rate: list[Any]
    constants: list[str]
    value: np.ndarray  # of every constant, the middle of its bounds where it is unknown
    unknown: list[int]
    low: np.ndarray  # of the unknown ones
    high: np.ndarray
    times: np.ndarray
    read: np.ndarray  # reading x quantity, nan where there is none
    inputs: dict[str, tuple[np.ndarray, np.ndarray]]
    alarms: dict[str, tuple[float | None, float | None]]
    seen: list[int]  # the quantities that were measured


def _numbers(path: str, what: str, known: set[str] | None, empty: bool) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    rows = tables.read(path, {"time": tables.number})
    names = [c for c in rows[0].raw if c != "time"]
    if known is not None and (strange := [n for n in names if n not in known]):
        raise NeedsInput(f"{what} has a column {strange[0]}, and no quantity in equations is called that.")
    columns = {n: np.full(len(rows), np.nan) for n in names}
    for i, r in enumerate(rows):
        for n in names:
            if r.raw[n]:
                try:
                    columns[n][i] = tables.number(r.raw[n])
                except ValueError as e:
                    raise NeedsInput(f"{what} line {r.line}, {n}: {e}.") from None
            elif not empty:
                raise NeedsInput(f"{what} line {r.line} has no value for {n}.")
    times = np.array([r["time"] for r in rows])
    if (np.diff(times) <= 0).any():
        raise NeedsInput(f"The times in {what} have to rise from row to row. Line {rows[int(np.argmin(np.diff(times))) + 1].line} does not.")
    return times, columns


def read(problem: Problem) -> Twin:
    number = {"value": tables.number, "low": tables.number, "high": tables.number}
    rows = tables.read(problem.datasets["constants"], {"constant": tables.text}, number)
    names, value, low, high, unknown = [], [], [], [], []
    for r in rows:
        name, a, b = r["constant"], r["low"], r["high"]
        if not formulas.allowed(name) or name in names or name == "time":
            raise NeedsInput(f"constants line {r.line}: {name!r} cannot be a name. Use letters, digits and _, each name once.")
        if (a is None) != (b is None) or (a is not None and a >= b):
            raise NeedsInput(f"constants line {r.line}: give both `low` and `high`, with `low` below `high`.")
        if a is None and r["value"] is None:
            raise NeedsInput(f"constants line {r.line}: give a value, or `low` and `high` if it is unknown.")
        if a is not None:
            unknown.append(len(names))
            low.append(a)
            high.append(b)
        names.append(name)
        value.append(r["value"] if a is None else (a + b) / 2)
    if not unknown:
        raise NeedsInput("No constant is unknown. Give `low` and `high` for those that the readings should settle.")

    rows = tables.read(problem.datasets["equations"], {"quantity": tables.text, "start": tables.text, "rate": tables.text})
    quantities = [r["quantity"] for r in rows]
    if wrong := [q for i, q in enumerate(quantities) if not formulas.allowed(q) or q in names or q in quantities[:i] or q == "time"]:
        raise NeedsInput(f"{wrong[0]!r} cannot be the name of a quantity. Use letters, digits and _, each name once and not that of a constant.")
    times, columns = _numbers(problem.datasets["readings"], "readings", set(quantities), True)
    inputs = {}
    if "inputs" in problem.datasets:
        at, given = _numbers(problem.datasets["inputs"], "inputs", None, False)
        if wrong := [n for n in given if not formulas.allowed(n) or n in names or n in quantities]:
            raise NeedsInput(f"inputs: {wrong[0]!r} cannot be a name, or is taken.")
        if at[0] > times[0] or at[-1] < times[-1]:
            raise NeedsInput("The inputs have to cover the time from the first reading to the last.")
        inputs = {n: (at, v) for n, v in given.items()}
    start, rate = [], []
    for r in rows:
        try:
            start.append(formulas.read(r["start"], set(names))[0])
            rate.append(formulas.read(r["rate"], {*names, *quantities, *inputs, "time"})[0])
        except ValueError as e:
            raise NeedsInput(f"equations line {r.line}: the formula {e}.") from None
    alarms = {}
    for r in tables.read(problem.datasets["alarms"], {"quantity": tables.text}, {"low": tables.number, "high": tables.number}) if "alarms" in problem.datasets else []:
        if r["quantity"] not in quantities:
            raise NeedsInput(f"alarms line {r.line}: no quantity is called {r['quantity']}.")
        alarms[r["quantity"]] = (r["low"], r["high"])
    got = np.array([columns.get(q, np.full(len(times), np.nan)) for q in quantities]).T
    count = int((~np.isnan(got)).sum())
    if count < 2 * len(unknown) + 6:
        raise NeedsInput(f"There are {count} readings for {len(unknown)} unknown constants. At least {2 * len(unknown) + 6} are needed.")
    if len(times) > MAX_READINGS:
        raise TooLarge(f"{len(times):,} moments are more than the {MAX_READINGS:,} one run takes. Average them over longer steps.")
    return Twin(quantities, start, rate, names, np.array(value), unknown, np.array(low), np.array(high), times, got, inputs, alarms, [j for j in range(len(quantities)) if (~np.isnan(got[:, j])).sum() > 1])


def follow(t: Twin, sets: np.ndarray, times: np.ndarray, parts: int) -> np.ndarray:
    """Set of unknown constants x time x quantity, by the classic fourth-order
    method with `parts` steps between two times."""
    known = {n: np.full(len(sets), v) for n, v in zip(t.constants, t.value)}
    known |= {t.constants[k]: sets[:, i] for i, k in enumerate(t.unknown)}

    # What acts from outside at the start and the middle of each step, looked up once.
    grid = np.append((times[:-1, None] + np.diff(times)[:, None] * np.arange(2 * parts) / (2 * parts)).ravel(), times[-1])
    outside = {n: np.interp(grid, *v) for n, v in t.inputs.items()} | {"time": grid}
    here = dict(known)

    def rate(k: int, y: np.ndarray) -> np.ndarray:
        for n, v in outside.items():
            here[n] = v[k]
        for j, q in enumerate(t.quantities):
            here[q] = y[j]
        out = np.empty_like(y)
        for j, f in enumerate(t.rate):
            out[j] = f(here)
        return out

    with np.errstate(all="ignore"):
        y = np.array([np.broadcast_to(f(known), len(sets)) for f in t.start], float)
        out = np.empty((len(times), *y.shape))
        out[0] = y
        for i in range(1, len(times)):
            h = (times[i] - times[i - 1]) / parts
            for k in range(parts):
                at = 2 * ((i - 1) * parts + k)
                a = rate(at, y)
                b = rate(at + 1, y + h / 2 * a)
                c = rate(at + 1, y + h / 2 * b)
                y = y + h / 6 * (a + 2 * b + 2 * c + rate(at + 2, y + h * c))
            out[i] = y
    return np.moveaxis(out, (0, 1, 2), (1, 2, 0))


def fine(t: Twin, sets: np.ndarray, times: np.ndarray, enough: float = 1e-5) -> int:
    """How many steps between two times are enough: twice as many change nothing that matters."""
    size = np.nanstd(t.read[:, t.seen]) or 1.0
    parts, now = 1, follow(t, sets, times, 1)
    while parts * len(times) < MAX_STEPS:
        more = follow(t, sets, times, 2 * parts)
        same = np.abs(more - now)
        if np.isfinite(more).all() and same.max() < enough * size:
            return parts
        parts, now = 2 * parts, more
    raise TooLarge("The equations change too fast for the time between the readings. Use a smaller unit of time, or treat the fastest quantity as settled at once.")


@dataclass
class Fit:
    sets: np.ndarray  # the unknown constants
    noise: np.ndarray  # how far readings scatter around the model, for each measured quantity
    spread: np.ndarray  # covariance of the constants


def slopes(t: Twin, at: np.ndarray, times: np.ndarray, parts: int) -> tuple[np.ndarray, np.ndarray]:
    """The values, and how much each moves with each constant: time x quantity x constant."""
    step = 1e-5 * (t.high - t.low)
    both = follow(t, np.vstack([at + np.diag(step), at - np.diag(step), at]), times, parts)
    n = len(step)
    return both[-1], np.stack([(both[k] - both[n + k]) / (2 * step[k]) for k in range(n)], axis=-1)


def fit(t: Twin, upto: int) -> tuple[Fit, int]:
    """The best constants for the first readings, and how many steps between two of them it took."""
    from scipy.optimize import least_squares
    from scipy.stats import qmc

    times, read = t.times[:upto], t.read[:upto][:, t.seen]
    have, wide = ~np.isnan(read), t.high - t.low
    noise = np.array([np.nanstd(read[:, j]) or 1.0 for j in range(read.shape[1])])

    parts = fine(t, (t.low + t.high)[None] / 2, times, 1e-2)  # rough for the search, and exact once the place is known
    last: list[Any] = [None, None]

    def both(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        # The search asks for the values and then for the slopes at the same place.
        if last[0] is None or not np.array_equal(last[0], x):
            last[:] = x.copy(), slopes(t, t.low + x * wide, times, parts)
        return last[1]

    def off(x: np.ndarray) -> np.ndarray:
        said = both(x)[0][:, t.seen]
        return np.nan_to_num(((said - read) / noise)[have], nan=1e6, posinf=1e6, neginf=-1e6).clip(-1e6, 1e6)

    def bend(x: np.ndarray) -> np.ndarray:
        return np.nan_to_num((both(x)[1][:, t.seen] / noise[:, None])[have] * wide)

    tried = np.vstack([np.full(len(wide), 0.5), qmc.Sobol(len(wide), seed=0).random(STARTS)])
    all_of = follow(t, t.low + tried * wide, times, parts)[:, :, t.seen]
    with np.errstate(all="ignore"):
        badness = np.nansum(np.where(have, (all_of - read) / noise, 0) ** 2, axis=(1, 2))
    best, agree = None, False
    for k in np.argsort(np.where(np.isfinite(badness), badness, np.inf), kind="stable")[:4]:
        found = least_squares(off, tried[k].clip(1e-6, 1 - 1e-6), bend, bounds=(0, 1), x_scale=1.0, ftol=1e-4, max_nfev=60)
        if best is not None:
            agree = abs(found.cost - best.cost) < 1e-3 * best.cost + 1e-9
        if best is None or found.cost < best.cost:
            best = found
        if agree:  # two starting points led to the same place
            break
    n, p = int(have.sum()), len(wide)
    parts, last[0] = fine(t, (t.low + best.x * wide)[None], times), None
    for _ in range(6):  # each quantity by its own scatter
        rest = off(best.x) * np.broadcast_to(noise, read.shape)[have]
        whose = np.broadcast_to(np.arange(read.shape[1]), read.shape)[have]
        now = np.array([np.sqrt((rest[whose == j] ** 2).mean() * n / (n - p)) for j in range(read.shape[1])])
        now = np.maximum(now, 1e-9 * np.maximum(1e-9, np.nanmax(np.abs(read), axis=0)))
        still = np.abs(now / noise - 1).max() < 1e-6
        noise = now
        best = least_squares(off, best.x.clip(1e-9, 1 - 1e-9), bend, bounds=(0, 1), x_scale=1.0, xtol=1e-12, ftol=1e-12, gtol=1e-12, max_nfev=60)
        if still:
            break
    at = t.low + best.x * wide
    j = bend(best.x)
    # The bounds are knowledge too: a constant could be anywhere between them, which is a variance of 1/12.
    return Fit(at, noise, np.linalg.inv(j.T @ j + 12 * np.eye(p)) * np.outer(wide, wide)), parts


def others(t: Twin, f: Fit, parts: int) -> list[tuple[int, np.ndarray]]:
    """Sets that fit about as well although one constant is far outside of its
    range. The ranges come from the slopes at the best fit, and where two
    constants can make up for each other along a curve, those say too little."""
    from scipy.optimize import least_squares

    read, wide, sd = t.read[:, t.seen], t.high - t.low, np.sqrt(np.diag(f.spread))
    have, found = ~np.isnan(read), []

    def misses(sets: np.ndarray) -> np.ndarray:
        return np.nan_to_num(((sets - read) / f.noise)[have], nan=1e6, posinf=1e6, neginf=-1e6).clip(-1e6, 1e6)

    best = float((misses(follow(t, f.sets[None], t.times, parts)[0][:, t.seen]) ** 2).sum())
    for k in range(len(wide)):
        for side in (3, -3):
            to = float(np.clip(f.sets[k] + side * sd[k], t.low[k], t.high[k]))
            if abs(to - f.sets[k]) < 2.5 * sd[k]:
                continue  # its range already goes to the bound
            rest = [i for i in range(len(wide)) if i != k]
            start = ((f.sets + f.spread[:, k] / f.spread[k, k] * (to - f.sets[k]) - t.low) / wide).clip(0.05, 0.95)

            def full(x: np.ndarray) -> np.ndarray:
                at = t.low + start * wide
                at[k], at[rest] = to, t.low[rest] + x * wide[rest]
                return at

            if rest:
                r = least_squares(lambda x: misses(follow(t, full(x)[None], t.times, parts)[0][:, t.seen]), start[rest], lambda x: np.nan_to_num((slopes(t, full(x), t.times, parts)[1][:, t.seen] / f.noise[:, None])[have] * wide)[:, rest], bounds=(0, 1), ftol=1e-3, max_nfev=12)
                at, cost = full(r.x), 2 * r.cost
            else:
                at = np.array([to])
                cost = float((misses(follow(t, at[None], t.times, parts)[0][:, t.seen]) ** 2).sum())
            if cost < best + 2:  # it would be 9 if the range told the truth
                found.append((k, at))
    return found


def ranges(t: Twin, f: Fit, times: np.ndarray, parts: int, sure: float, reading: bool) -> tuple[np.ndarray, np.ndarray]:
    """Values, and how far on either side the range goes. With `reading`, the
    range is for a new reading and so also holds its scatter."""
    from scipy.stats import norm

    said, g = slopes(t, f.sets, times, parts)
    wide = np.einsum("...i,ij,...j->...", g, f.spread, g)
    if reading:
        wide[:, t.seen] += f.noise**2
    return said, float(norm.ppf((1 + sure) / 2)) * np.sqrt(np.maximum(wide, 0))
