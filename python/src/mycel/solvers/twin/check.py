"""Follows the fitted model again and judges it. It reads the files and the
formulas by itself, uses another method to go through time, and shares no code
with solver.py."""

from __future__ import annotations

import csv
import math
import re
from statistics import NormalDist
from typing import Any

import numpy as np

from mycel.core import Check, Problem

TOKEN = re.compile(r"\s*(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|[A-Za-z_]\w*|\*\*|<=|>=|[-+*/^()<>,])")
CALLS = {"sqrt": np.sqrt, "exp": np.exp, "log": np.log, "log10": np.log10, "sin": np.sin, "cos": np.cos, "tan": np.tan, "sinh": np.sinh, "cosh": np.cosh, "tanh": np.tanh, "abs": np.abs, "sign": np.sign, "floor": np.floor, "ceil": np.ceil, "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan, "atan2": np.arctan2}


class Formula:
    """Works a formula out from left to right, one level of precedence per method."""

    def __init__(self, text: str):
        self.parts, at = [], 0
        while at < len(text.rstrip()):
            m = TOKEN.match(text, at)
            if not m:
                raise ValueError(f"cannot read {text!r}")
            self.parts.append(m[1])
            at = m.end()

    def __call__(self, known: dict[str, Any]) -> Any:
        self.at, self.known = 0, known
        value = self.compare()
        if self.at != len(self.parts):
            raise ValueError("something is left over")
        return value

    def next(self, *wanted: str) -> str | None:
        if self.at < len(self.parts) and (not wanted or self.parts[self.at] in wanted):
            self.at += 1
            return self.parts[self.at - 1]
        return None

    def compare(self) -> Any:
        a = self.sum()
        if op := self.next("<", "<=", ">", ">="):
            b = self.sum()
            return 1.0 * {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
        return a

    def sum(self) -> Any:
        a = self.product()
        while op := self.next("+", "-"):
            b = self.product()
            a = a + b if op == "+" else a - b
        return a

    def product(self) -> Any:
        a = self.signed()
        while op := self.next("*", "/"):
            b = self.signed()
            a = a * b if op == "*" else np.divide(a, b)
        return a

    def signed(self) -> Any:
        if op := self.next("-", "+"):
            return -self.signed() if op == "-" else self.signed()
        a = self.single()
        return np.power(a, self.signed()) if self.next("^", "**") else a

    def single(self) -> Any:
        part = self.next()
        if part == "(":
            value = self.compare()
            if not self.next(")"):
                raise ValueError("a bracket is not closed")
            return value
        if part is None or not (part[0].isalnum() or part[0] in "._"):
            raise ValueError("a value is missing")
        if part[0].isdigit() or part[0] == ".":
            return np.float64(part)
        if part in self.known:
            return self.known[part]
        if part in ("pi", "e"):
            return np.float64(getattr(math, part))
        if not self.next("("):
            raise ValueError(f"{part} is unknown")
        values = [self.compare()]
        while self.next(","):
            values.append(self.compare())
        if not self.next(")"):
            raise ValueError("a bracket is not closed")
        if part == "when":
            return np.where(np.asarray(values[0]) != 0, values[1], values[2])
        if part in ("min", "max"):
            pick = np.minimum if part == "min" else np.maximum
            out = values[0]
            for v in values[1:]:
                out = pick(out, v)
            return out
        return CALLS[part](*values)


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None) -> float | None:
    return float(raw.replace(",", "")) if raw else None


class Again:
    """The problem read a second time."""

    def __init__(self, files: dict[str, str]):
        self.constants = {r["constant"]: (_number(r.get("value")), _number(r.get("low")), _number(r.get("high"))) for r in _rows(files["constants"])}
        self.free = [n for n, (_, low, _) in self.constants.items() if low is not None]
        self.low = np.array([self.constants[n][1] for n in self.free])
        self.wide = np.array([self.constants[n][2] for n in self.free]) - self.low
        equations = _rows(files["equations"])
        self.quantities = [r["quantity"] for r in equations]
        self.start, self.rate = [Formula(r["start"]) for r in equations], [Formula(r["rate"]) for r in equations]
        rows = _rows(files["readings"])
        self.times = np.array([_number(r["time"]) for r in rows])
        self.read = np.array([[math.nan if (v := _number(r.get(q))) is None else v for q in self.quantities] for r in rows])
        self.seen = [j for j in range(len(self.quantities)) if (~np.isnan(self.read[:, j])).sum() > 1]
        self.inputs = {}
        if "inputs" in files:
            rows = _rows(files["inputs"])
            at = np.array([_number(r["time"]) for r in rows])
            self.inputs = {n: (at, np.array([_number(r[n]) for r in rows])) for n in rows[0] if n != "time"}
        self.alarms = [(r["quantity"], side, limit) for r in (_rows(files["alarms"]) if "alarms" in files else []) for side in ("low", "high") if (limit := _number(r.get(side))) is not None]

    def follow(self, sets: np.ndarray, times: np.ndarray) -> np.ndarray:
        """Set x time x quantity. All sets go through time together, so that
        differences between them are smooth."""
        from scipy.integrate import solve_ivp

        known = {n: v for n, (v, low, _) in self.constants.items() if low is None} | {n: sets[:, i] for i, n in enumerate(self.free)}
        shape = (len(self.quantities), len(sets))

        def rate(at: float, flat: np.ndarray) -> np.ndarray:
            y = flat.reshape(shape)
            here = {**known, "time": at, **dict(zip(self.quantities, y)), **{n: np.interp(at, *v) for n, v in self.inputs.items()}}
            return np.concatenate([np.broadcast_to(f(here), shape[1]) for f in self.rate])

        first = np.concatenate([np.broadcast_to(f(known), shape[1]).astype(float) for f in self.start])
        size = max(1e-300, float(np.nanmax(np.abs(self.read))))
        with np.errstate(all="ignore"):
            r = solve_ivp(rate, (times[0], times[-1]), first, "DOP853", times, rtol=1e-8, atol=1e-9 * size, max_step=2 * float(np.diff(times).max()))
        if r.status != 0:
            raise ValueError(r.message)
        return np.moveaxis(r.y.reshape(*shape, -1), (0, 1, 2), (2, 0, 1))

    def judged(self, at: np.ndarray, upto: int, times: np.ndarray) -> dict[str, Any]:
        """What the first `upto` readings say about a set of constants."""
        p, step = len(at), 1e-4 * self.wide
        runs = self.follow(np.vstack([at, at + np.diag(step), at - np.diag(step)]), times)
        said, slope = runs[0], np.moveaxis((runs[1:p + 1] - runs[p + 1:]) / 2e-4, 0, -1)  # per width of the bounds
        read = self.read[:upto][:, self.seen]
        have, off = ~np.isnan(read), said[:upto][:, self.seen] - read
        n = int(have.sum())
        noise = np.sqrt(np.nansum(off**2, axis=0) / have.sum(axis=0) * n / (n - p))
        noise = np.maximum(noise, 1e-9 * np.maximum(1e-9, np.nanmax(np.abs(read), axis=0)))
        j, rest = (slope[:upto][:, self.seen] / noise[:, None])[have], (off / noise)[have]
        spread = np.linalg.inv(j.T @ j + 12 * np.eye(p))
        # How much better a step towards the best fit would make it. A constant at its bound stays there.
        place, pull = (at - self.low) / self.wide, j.T @ rest
        free = ~(((place < 1e-4) & (pull > 0)) | ((place > 1 - 1e-4) & (pull < 0)))
        gain = float(pull[free] @ np.linalg.inv((j.T @ j + 12 * np.eye(p))[np.ix_(free, free)]) @ pull[free])
        reach = np.einsum("...i,ij,...j->...", slope, spread, slope)
        reach[:, self.seen] += noise**2
        return {"said": said, "noise": noise, "gain": gain, "sd": np.sqrt(np.diag(spread)) * self.wide, "reach": np.sqrt(reach)}


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    a = Again(problem.datasets)
    n, cut = len(a.times), max(3, len(a.times) * 3 // 4)
    z = NormalDist().inv_cdf((1 + params["confidence"]) / 2)
    said = {c["constant"]: c for c in solution["constants"]}
    checks = []

    def add(name: str, kind: str, wrong: list[str], fine: str) -> None:
        checks.append(Check(name=name, kind=kind, passed=not wrong, detail=wrong[0] if wrong else fine))

    wrong = [f"{name} is missing" for name in a.constants if name not in said]
    wrong += [f"{name} is given twice or is not in the file" for name in said if name not in a.constants or len(said) != len(solution["constants"])]
    if not wrong:
        wrong = [f"{name} is {said[name]['value']:g} and the file says {v:g}" for name, (v, low, _) in a.constants.items() if low is None and (said[name]["fitted"] or said[name]["value"] != v)]
        wrong += [f"{name} lies outside of its bounds" for name, (_, low, high) in a.constants.items() if low is not None and not low <= said[name]["value"] <= high]
    if wrong:
        add("constants", "independent", wrong, "")
        return checks
    at = np.array([said[name]["value"] for name in a.free])

    forecast = solution["forecast"]
    later = sorted({r["time"] for r in forecast})
    every = np.array([*a.times, *later])
    if len(forecast) != len(later) * len(a.quantities) or (later and later[0] <= a.times[-1]):
        add("forecast", "independent", ["The forecast has to give every quantity once at each time after the last reading."], "")
        return checks
    now, early = a.judged(at, n, every), a.judged(np.array(solution["test"]["constants"]), cut, a.times)
    size = np.array([np.nanstd(a.read[:, j]) if j in a.seen else np.ptp(now["said"][:, j]) for j in range(len(a.quantities))]) + 1e-9
    where = {float(t): i for i, t in enumerate(every)}
    column = {q: j for j, q in enumerate(a.quantities)}

    wrong, count = [], int((~np.isnan(a.read[:, a.seen])).sum())
    if len(solution["track"]) != count:
        wrong.append(f"{len(solution['track'])} readings are shown and the file has {count}")
    for r in solution["track"]:
        i, j = where.get(r["time"], -1), column.get(r["quantity"], 0)
        if not (0 <= i < n and r["read"] == a.read[i, j] and abs(r["said"] - now["said"][i, j]) <= 1e-3 * size[j]):
            wrong.append(f"{r['quantity']} at {r['time']:g}: the model gives {now['said'][i, j]:.6g} and the solution says {r['said']:.6g} for a reading of {r['read']:.6g}")
    for r in forecast:
        i, j = where[r["time"]], column[r["quantity"]]
        if abs(r["value"] - now["said"][i, j]) > 1e-3 * size[j]:
            wrong.append(f"{r['quantity']} at {r['time']:g} will be {now['said'][i, j]:.6g}, and the solution says {r['value']:.6g}")
    add("follows_the_equations", "independent", wrong, f"Another method gives the same course at all {len(every)} times")

    worst = max(now["gain"], early["gain"])
    add("best_fit", "optimality", [] if worst <= 0.02 else [f"Other constants fit clearly better: a step towards them gains {worst:.3g} in squared misses"], "No small change of the constants fits better, for all readings and for the first three quarters")

    # Sets far from the best one are only believed if they fit as well.
    wrong, reached = [], {name: [] for name in a.free}
    far = np.array([r["constants"] for r in solution["also_fits"]]).reshape(-1, len(at))
    if ((far < a.low) | (far > a.low + a.wide)).any():
        wrong.append("A set that is said to fit as well lies outside of the bounds")
    elif len(far):
        off = (a.follow(np.vstack([at, far]), a.times)[:, :, a.seen] - a.read[:, a.seen]) / now["noise"]
        cost = np.nansum(off**2, axis=(1, 2))
        for r, much in zip(solution["also_fits"], cost[1:] - cost[0]):
            k = a.free.index(r["constant"])
            if much > 2.05:
                wrong.append(f"A set said to fit as well, with {r['constant']} at {r['constants'][k]:.5g}, misses by {much:.3g} more")
            reached[r["constant"]].append(r["constants"][k])
    for name, sd, value, low, wide in zip(a.free, now["sd"], at, a.low, a.wide):
        c = said[name]
        for side, mine in (("low", min([max(low, value - z * sd), *reached[name]])), ("high", max([min(low + wide, value + z * sd), *reached[name]]))):
            if abs(c[side] - mine) > 0.02 * z * sd:
                wrong.append(f"{name} goes {'down' if side == 'low' else 'up'} to {mine:.5g}, and the solution says {c[side]:.5g}")
        edge = min(value - low, low + wide - value) / wide
        if abs(edge - 1e-4) > 1e-6 and abs(8 * sd / wide - 1) > 0.02 and c["settled"] != (8 * sd < wide and edge >= 1e-4 and not reached[name]):
            wrong.append(f"{name} is {'not ' if c['settled'] else ''}settled by these readings")
    for r in forecast:
        i, j = where[r["time"]], column[r["quantity"]]
        reach = z * now["reach"][i, j]
        if max(abs(r["value"] - r["low"] - reach), abs(r["high"] - r["value"] - reach)) > 0.02 * reach + 1e-3 * size[j]:
            wrong.append(f"{r['quantity']} at {r['time']:g} has a range of {reach:.4g} on each side, and the solution says {r['high'] - r['value']:.4g}")
    for s, noise in zip(solution["scatter"], now["noise"], strict=True):
        if abs(s["typical_miss"] - noise) > 0.01 * noise + 1e-3 * size[column[s["quantity"]]]:
            wrong.append(f"{s['quantity']} scatters by {noise:.4g} around the model, and the solution says {s['typical_miss']:.4g}")
    add("ranges", "independent", wrong, "Worked out again from the same readings, each range is the same")

    def miss(values: np.ndarray, rows: slice) -> float:
        off = [(values[rows, j] - a.read[rows, j]) / np.nanstd(a.read[:, j]) for j in a.seen]
        return float(np.sqrt(np.nanmean(np.concatenate(off) ** 2)))

    test, last = solution["test"], a.read[cut:]
    stays = np.array([[a.read[:cut, j][~np.isnan(a.read[:cut, j])][-1] if j in a.seen else math.nan for j in range(len(a.quantities))]] * n)
    hit = [abs(early["said"][cut + i, j] - last[i, j]) <= z * early["reach"][cut + i, j] for i in range(len(last)) for j in a.seen if not math.isnan(last[i, j])]
    mine = {"error": miss(early["said"], slice(cut, n)), "error_before": miss(early["said"], slice(0, cut)), "no_change_error": miss(stays, slice(cut, n)), "inside_range": sum(hit) / len(hit)}
    slack = {"error": 0.003, "error_before": 0.003, "no_change_error": 1e-6, "inside_range": max(0.02, 1.5 / len(hit))}
    wrong = [f"{k.replace('_', ' ')} is {v:.4g}, and the solution says {test[k]:.4g}" for k, v in mine.items() if abs(v - test[k]) > slack[k]]
    if test["from_time"] != a.times[cut]:
        wrong.append(f"The test starts at time {a.times[cut]:g}")
    if solution["drift"] != (test["error"] > 2 * test["error_before"] and test["inside_range"] < params["confidence"] - 0.2):
        wrong.append("Whether it drifted does not follow from the test")
    add("test_on_the_last_quarter", "backtest", wrong, f"The first three quarters predict the rest with a miss of {mine['error']:.3g}, against {mine['no_change_error']:.3g} for no change")

    alarms = {}
    for q, side, limit in a.alarms:
        beyond = [r["time"] for r in forecast if r["quantity"] == q and (r["value"] < limit if side == "low" else r["value"] > limit)]
        if beyond:
            alarms[q, side] = (limit, min(beyond))
    given = {(r["quantity"], r["limit"]): (r["at"], r["time"]) for r in solution["alarms"]}
    add("alarms", "independent", [] if given == alarms and len(given) == len(solution["alarms"]) else [f"The forecast passes {len(alarms)} limits, and the solution names {len(given)} or gives other times"], f"{len(alarms)} of {len(a.alarms)} limits are passed")
    return checks
