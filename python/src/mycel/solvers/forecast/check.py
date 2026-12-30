"""Judges forecasts from the sales file. It imports nothing from the solver and smooths with a filter from scipy in place of a loop."""

from __future__ import annotations

import csv
import datetime as dt
from typing import Any

import numpy as np
from scipy.signal import lfilter

from mycel.core import Check, Problem

YEAR, WHOLE = {"day": 7, "week": 52, "month": 12}, {"day": 0, "week": 2, "month": 3}
SPEEDS = (0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
BASIC = ["recent average", "smoothed level", "smoothed level with half the trend"]
NAMES = ["same period a year before", *BASIC, *(b + ", season of all items" for b in BASIC)]


def _number(raw: str) -> float:
    raw = raw.replace(",", "").strip("$£€ ")
    return -float(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else float(raw)


def _period(day: dt.date, kind: str) -> int:
    return {"month": 12 * day.year + day.month - 1, "week": (day - dt.date(1, 1, 1)).days // 7, "day": (day - dt.date(1, 1, 1)).days + 1}[kind]


def _first_day(n: int, kind: str) -> str:
    return f"{n // 12:04d}-{n % 12 + 1:02d}-01" if kind == "month" else (dt.date(1, 1, 1) + dt.timedelta(n * 7 if kind == "week" else n - 1)).isoformat()


def _sales(path: str, kind: str, until: Any) -> tuple[list[str], np.ndarray, int]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    sales = [(dt.date.fromisoformat(r["date"][:10]), r["item"], _number(r["quantity"])) for r in rows if any(r.values())]
    sales = [s for s in sales if until is None or s[0] <= dt.date.fromisoformat(str(until))]
    days = {d for d, _, _ in sales}
    first, last = min(days), max(days)
    a, z = _period(first, kind), _period(last, kind)
    if len(days) > z - a + 1:
        a += sum(_period(first - dt.timedelta(k), kind) == a for k in range(1, 31)) > WHOLE[kind]
        z -= sum(_period(last + dt.timedelta(k), kind) == z for k in range(1, 31)) > WHOLE[kind]
    names = sorted({n for _, n, _ in sales})
    table = {n: np.zeros(z - a + 1) for n in names}
    for d, n, q in sales:
        if a <= _period(d, kind) <= z:
            table[n][_period(d, kind) - a] += q
    return names, np.array([table[n].clip(0) for n in names]), a


def _season(x: np.ndarray, year: int, least: int) -> np.ndarray:
    """The season of one item, from its first sale on. Position 0 is the first period of x."""
    flat = np.ones(year)
    if len(x) < least:
        return flat
    window = np.ones(year) if year % 2 else np.r_[0.5, np.ones(year - 1), 0.5]
    around, half = np.convolve(x, window / year, "valid"), year // 2
    shares: list[list[float]] = [[] for _ in range(year)]
    for k, mean in enumerate(around):
        if mean > 1e-12 * x.max():
            shares[(k + half) % year].append(x[k + half] / mean)
    d = x - x.mean()
    if not all(shares) or not d.any():
        return flat
    pairs = len(d) - year
    if d[year:].dot(d[:-year]) / pairs <= 1.645 * d.dot(d) / len(d) / pairs**0.5:
        return flat
    out = np.array([sum(s) / len(s) for s in shares])
    return out / out.mean() if out.sum() > 0 else flat


def _forecast(x: np.ndarray, season: np.ndarray, h: int) -> list[np.ndarray]:
    """Average, level, and level with half the trend, for one item from its first sale on."""
    n, year = len(x), len(season)
    usual = np.resize(season, n + h)
    y = [x[0] / usual[0] if usual[0] > 0.1 else x[0]]
    for q, u in zip(x[1:], usual[1:n]):
        y.append(q / u if u > 0.1 else y[-1])
    y = np.array(y)
    start, found = y[:4].mean(), []
    for a in SPEEDS:
        level = lfilter([a], [1, a - 1], y, zi=[(1 - a) * start])[0]
        found.append((float(((y - np.r_[start, level[:-1]]) ** 2).sum()), a, level[-1]))
    least = min(f[0] for f in found)
    _, a, level = next(f for f in found if f[0] <= least * (1 + 1e-9) + 1e-12)
    t = np.arange(n) - (n - 1) / 2
    slope = t.dot(y) / t.dot(t) if n > 1 else 0.0
    trend = level + slope / 2 * (np.arange(h) + (1 - (1 - a) ** n) / a)
    return [y[-year:].mean() * usual[n:], level * usual[n:], trend.clip(0) * usual[n:]]


class _Again:
    def __init__(self, sold: np.ndarray, first: list[int], year: int, h: int, sure: float):
        self.sold, self.first, self.year, self.h, self.sure, self.kept = sold, first, year, h, sure, {}
        self.step = max(1, h // 3)

    def at(self, cut: int) -> np.ndarray:
        if cut not in self.kept:
            start = min(min(self.first), cut - 1)
            shared = _season(self.sold[:, start:cut].sum(0), self.year, 2 * self.year)
            out = []
            for x, f in zip(self.sold, self.first):
                f = min(f, cut - 1)
                x = x[f:cut]
                own = _forecast(x, _season(x, self.year, 2 * self.year), self.h)
                again = np.resize(x[-self.year :], self.h) if len(x) >= self.year else own[0]
                out.append([again, *own, *_forecast(x, np.roll(shared, start - f), self.h)])
            self.kept[cut] = np.array(out)
        return self.kept[cut]

    def cuts(self, now: int) -> list[int]:
        return [c for c in range(now - self.h, now - self.h - 6 * self.step, -self.step) if c >= 6]

    def choose(self, now: int, told: list[int] | None) -> tuple[np.ndarray, ...]:
        cuts, h = self.cuts(now), self.h
        errors = [[self.at(c)[i] - self.sold[i, c : c + h] for c in cuts if c - f >= 6] for i, f in enumerate(self.first)]
        rank = np.zeros((len(errors), 7))
        size = np.zeros((len(errors), 7))
        for i, e in enumerate(errors):
            if e:
                size[i] = np.sqrt((np.array(e) ** 2).mean((0, 2)))
                logs = np.log(np.maximum(size[i], 0.01 * size[i].mean()) + 1e-12)
                rank[i] = logs - logs.mean()
        overall = rank.sum(0) / max(1, sum(map(bool, errors)))
        pick = (rank + overall).round(9).argmin(1) if told is None else np.array(told)
        middle = np.array([self.at(now)[i, k] for i, k in enumerate(pick)])
        jumps = [float(np.abs(np.diff(x[f:now])).mean()) if now - f > 1 else 0.0 for x, f in zip(self.sold, self.first)]
        spread = np.array([(j * size[i, pick[i]]) ** 0.5 if errors[i] else j for i, j in enumerate(jumps)])
        z = [np.array(errors[i])[:, pick[i]] / spread[i] for i in range(len(errors)) if errors[i] and spread[i] > 0]
        low, high, tail = np.zeros(h), np.zeros(h), (1 - self.sure) / 2
        if z:
            tail = max(0.0, tail - (1 - tail) * h / (len(z) * ((len(cuts) - 1) * self.step + h)))
            for s in range(h):
                near = next((v for w in range(h) if len(v := np.concatenate([e[:, max(0, s - w) : s + w + 1].ravel() for e in z])) >= 60), np.concatenate([e.ravel() for e in z]))
                low[s], high[s] = np.quantile(near, [tail, 1 - tail])
        return pick, np.exp(overall), middle, np.minimum(middle, middle - np.outer(spread, high)).clip(0), np.maximum(middle, middle - np.outer(spread, low))


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    kind, h, near = params["period"], params["horizon"], lambda a, b: abs(a - b) <= 1e-3 + 1e-6 * abs(b)
    names, sold, begin = _sales(problem.datasets["sales"], kind, params["until"])
    now = sold.shape[1]
    first = [int(np.flatnonzero(x)[0]) if x.any() else now for x in sold]
    old = [i for i in range(len(names)) if now - first[i] >= 4]
    items, sold, first = [names[i] for i in old], sold[old], [first[i] for i in old]
    broken = [f"{n} is missing or not in the file" for n in sorted(set(items) ^ {r["item"] for r in solution["items"]})]
    broken += [f"{n} has another history" for n in sorted(set(names) - set(items) ^ set(solution["too_new"]))]
    periods = [_first_day(begin + now + s, kind) for s in range(h)]
    rows = solution["forecasts"]
    if [(r["item"], r["period"]) for r in rows] != [(i, p) for i in items for p in periods] or [r["item"] for r in solution["items"]] != items or [r["method"] for r in solution["methods"]] != NAMES:
        broken.append("the forecasts do not cover every item and period once")
    checks = [_check("complete", broken, f"{len(items)} items with {h} periods each, from {periods[0]}", "constraint")]
    if broken:
        return checks

    again = _Again(sold, first, YEAR[kind], h, params["sure"])
    picked = [NAMES.index(r["method"]) for r in solution["items"]]
    # Repeating the year before is the simple way, and makes no choice.
    simple = [0] * len(items) if solution["strategy"] == NAMES[0] else None
    pick, record, middle, low, high = again.choose(now, simple)
    checks.append(_check("choice", [f"{n} does best with {NAMES[k]}" for n, k, t in zip(items, pick, picked) if k != t] + [f"{m['method']} has a record of {r:.4f} for {int((pick == k).sum())} items" for k, (m, r) in enumerate(zip(solution["methods"], record)) if not near(m["error_against_average"], r) or m["items"] != (pick == k).sum()], f"the method of {len(items)} items chosen again from forecasts at {len(again.cuts(now))} earlier dates"))
    told = np.array([[r["forecast"], r["low"], r["high"]] for r in rows])
    mine = np.stack([middle, low, high], 2).reshape(-1, 3)
    bad = np.flatnonzero(np.abs(told - mine).max(1) > 1e-3 + 1e-6 * np.abs(mine).max(1))
    checks.append(_check("forecasts", [f"{rows[k]['item']} in {rows[k]['period']} is {mine[k][0]:.4g}, from {mine[k][1]:.4g} to {mine[k][2]:.4g}" for k in bad], f"{len(rows)} forecasts and ranges computed again"))

    broken, off, real, tests = [], np.zeros(len(items)), np.zeros(len(items)), []
    for cut in [now - j * h for j in (1, 2, 3) if len(again.cuts(now - j * h)) > 1]:
        _, _, m, lo, hi = again.choose(cut, simple)
        t = {"decided_before": _first_day(begin + cut, kind), "forecasts": 0, "sold": 0.0, "missed_by": 0.0, "simple_missed_by": 0.0, "inside_range": 0}
        for i, f in enumerate(first):
            if cut - f >= 4:
                y = sold[i, cut : cut + h]
                miss = float(np.abs(m[i] - y).sum())
                off[i], real[i] = off[i] + miss, real[i] + y.sum()
                t["forecasts"] += h
                t["sold"] += float(y.sum())
                t["missed_by"] += miss
                t["simple_missed_by"] += float(np.abs(again.at(cut)[i, 0] - y).sum())
                t["inside_range"] += int(((y >= lo[i] - 1e-6) & (y <= hi[i] + 1e-6)).sum())
        tests.append(t)
    if len(tests) != len(solution["tests"]):
        broken.append(f"there are {len(tests)} tests to make")
    for t, s in zip(tests, solution["tests"]):
        broken += [f"{k} of the test before {t['decided_before']} is {v}" for k, v in t.items() if not (v == s[k] if isinstance(v, str) else near(s[k], v))]
    sums = {k: sum(t[k] for t in tests) for k in tests[0] if k != "decided_before"}
    share = lambda v: v / sums["sold"] if sums["sold"] else None  # noqa: E731
    totals = {"tested_error": share(sums["missed_by"]), "simple_error": share(sums["simple_missed_by"]), "inside_range": sums["inside_range"] / sums["forecasts"], "forecast_total": float(middle.sum()), "items": len(items)}
    same = lambda a, b, by=1e-4: (a is None) == (b is None) and (a is None or abs(a - b) <= by + 1e-6 * abs(b))  # noqa: E731
    broken += [f"{k} is {v}, not {solution['totals'][k]}" for k, v in totals.items() if not same(solution["totals"][k], v, 0.01 if k == "forecast_total" else 1e-4)]
    checks.append(_check("backtest", broken, f"forecasts made at {len(tests)} earlier dates compared again with {sums['forecasts']} figures of what was then sold", "backtest"))
    broken = []
    for i, r in enumerate(solution["items"]):
        right = (now - first[i], float(sold[i, now - h :].sum()), float(middle[i].sum()), off[i] / real[i] if real[i] else None)
        if not all(same(a, b, 1e-3) for a, b in zip((r["history"], r["sold_before"], r["forecast"], r["tested_error"]), right)):
            broken.append(f"{r['item']} should read {right}")
    checks.append(_check("items", broken, f"history, last sales and past error of {len(items)} items worked out again"))
    return checks
