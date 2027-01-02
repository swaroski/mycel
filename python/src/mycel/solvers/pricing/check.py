"""Judges prices from the files. It imports nothing from the solver and fits the curve by weighted least squares."""

from __future__ import annotations

import csv
import datetime as dt
import math
from typing import Any

import numpy as np
from scipy.special import stdtrit

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, empty: float = 0.0) -> float:
    raw = (raw or "").replace(",", "").strip("$£€ ")
    return float(raw) if raw else empty


def _fit(day: np.ndarray, price: np.ndarray, units: np.ndarray, sure: float) -> tuple[str, float, float, float, float]:
    """What the history says: the state, the elasticity with its interval, and the noise."""
    n = len(day)
    if n < 20 or np.count_nonzero(units) < 10:
        return "too short", 0, 0, 0, 0
    rest = [np.ones(n), day - day.mean()]
    if day[-1] - day[0] >= 365.25:
        turn = 2 * math.pi * (day - day[0]) / 365.25
        rest += [np.sin(turn), np.cos(turn)]
    basis = np.linalg.qr(np.stack(rest, 1))[0]
    log = np.log(price) - np.log(price).mean()
    alone = log - basis @ (basis.T @ log)
    varied = sum(abs(a - b) > 1e-9 for a, b in zip(price, price[1:])) >= 3 and math.sqrt((alone**2).mean() - alone.mean() ** 2) >= 0.02
    x = np.column_stack([alone, basis]) if varied else basis
    eta, tie, k = np.log((units + units.mean()) / 2), 0.0, x.shape[1]

    def white(v: np.ndarray) -> np.ndarray:
        return np.vstack([math.sqrt(1 - tie * tie) * v[0], v[1:] - tie * v[:-1]])

    for turn in range(3):
        for _ in range(100):
            mean = np.exp(np.clip(eta, -30, 30))
            slope, gap = white(x * np.sqrt(mean)[:, None]), white(((units - mean) / np.sqrt(mean) + np.sqrt(mean) * eta)[:, None])[:, 0]
            b = np.linalg.solve(slope.T @ slope, slope.T @ gap)
            moved = float(np.abs(x @ b - eta).max())
            eta = eta + (x @ b - eta) * min(1.0, 3 / max(moved, 1e-12))
            if moved < 1e-10:
                break
        mean = np.exp(np.clip(eta, -30, 30))
        rest = (units - mean) / np.sqrt(mean)
        if turn < 2 and rest.any():
            like = float((rest[1:] * rest[:-1]).sum() / (rest**2).sum())
            tie = min(0.95, max(0.0, like + k * (1 + 3 * like) / 2 / n))
    noise = math.sqrt(float(((units - mean) ** 2).sum()) / (n - k)) / float(units.mean())
    if not varied or moved > 1e-6:
        return "unclear" if varied else "hardly varied", 0, 0, 0, noise
    rest, cover = gap - slope @ b, np.linalg.inv(slope.T @ slope)
    even, uneven = float(rest @ rest) * cover[0, 0], n * float((((slope @ cover[0]) * rest) ** 2).sum())
    wide = float(stdtrit(n - k, (1 + sure) / 2)) * math.sqrt(max(even, uneven) / (n - k))
    return "known" if b[0] + wide < 0 else "unclear", float(b[0]), float(b[0]) - wide, float(b[0]) + wide, noise


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    limits = {c.name: c.value for c in problem.limits()}
    margin, change, most, step, periods = limits.get("margin", 0.0), limits.get("change", math.inf), limits.get("changes", math.inf), params["price_step"], params["periods"]
    past: dict[str, list] = {}
    history, items = _rows(problem.datasets["history"]), _rows(problem.datasets["items"])
    if any(r.get("group") for r in history):
        both = {(r["item"], r["group"]) for r in history}
        items = [{**r, "item": f"{r['item']}, {g}"} for r in items for g in sorted(g for i, g in both if i == r["item"])]
        history = [{**r, "item": f"{r['item']}, {r['group']}"} for r in history]
    for r in history:
        past.setdefault(r["item"], []).append((dt.date.fromisoformat(r["date"][:10]).toordinal(), _number(r["price"]), _number(r["units"])))
    same = lambda a, b, by=2e-3: (a is None) == (b is None) and (a is None or abs(a - b) <= by + 1e-5 * abs(b))  # noqa: E731
    if [r["item"] for r in items] != [r["item"] for r in solution["prices"]] or [r["item"] for r in items] != [r["item"] for r in solution["effects"]]:
        return [_check("complete", ["the answer does not name every item once, in the order of the file"], "", "constraint")]

    outside, effects, money, totals, better, moved = [], [], [], {"profit": 0.0, "profit_now": 0.0, "worst_case_gain": 0.0}, [], 0
    test, still_total, gains, forced = {"figures": 0, "sold": 0.0, "with_price": 0.0, "without_price": 0.0}, 0.0, [], 0
    for item, r, e in zip(items, solution["prices"], solution["effects"]):
        name, cost, stock = item["item"], _number(item["cost"]), _number(item.get("stock"), math.inf)
        day, price, units = (np.array(c, float) for c in zip(*sorted(past[name])))
        now, p = float(price[-1]), r["price"]
        low, high = max(_number(item.get("min_price")), now * (1 - change), cost / (1 - margin)), min(_number(item.get("max_price"), math.inf), now * (1 + change))
        fits = lambda q: low - 1e-6 <= q <= high + 1e-6  # noqa: B023, E731
        if not fits(p) or (p != now and abs(p / step - round(p / step)) > 1e-4) or r["price_now"] != now:
            outside.append(f"{name} at {p:g} is outside {low:.4g} to {high:.4g}, or no multiple of {step:g}")
        moved += p != now
        state, b, down, up, noise = _fit(day, price, units, params["sure"])
        known, told = state == "known", state == "known" or state == "unclear" and down < up
        wait = None if state in ("known", "too short") else (noise / 0.05) ** 2
        right = (state, len(day), float(price.min()), float(price.max()), *((b, down, up) if told else (None,) * 3))
        said = (e["effect"], e["periods"], e["lowest_price"], e["highest_price"], e["elasticity"], e["low"], e["high"])
        if said[0] != state or not all(same(x, y) for x, y in zip(said[1:], right[1:])) or (e["periods_to_test"] is None) != (wait is None) or wait is not None and not wait - 1e-3 <= e["periods_to_test"] < wait + 1.001:
            effects.append(f"{name} should read {state}, {b:.4f} ({down:.4f} to {up:.4f})")

        def profit(q: float, v: float) -> float:
            each = [u * math.exp(v * math.log(q / s)) for u, s in zip(units[-8:], price[-8:])]  # noqa: B023
            return (q - cost) * min(stock, periods * math.fsum(each) / len(each))  # noqa: B023

        v = b if known else 0.0
        mine = (profit(p if known else now, v), profit(now, v), *(f(profit(p, w) - profit(now, w) for w in (down, up)) if known else None for f in (min, max)))
        sold = mine[0] / (p - cost) if (known or p == now) and p != cost else None if p != cost else r["units"]
        if not all(same(x, y) for x, y in zip((r["profit"], r["profit_now"], r["gain_low"], r["gain_high"], r["units"]), (*mine, sold))):
            money.append(f"{name} earns {mine[0]:,.4f}, against {mine[1]:,.4f} today")
        for key, x in zip(totals, (mine[0], mine[1], mine[2] or 0.0)):
            totals[key] += x

        count = math.floor(min(high, max(price.max(), low + step, now)) / step + 1e-9) - math.ceil(low / step - 1e-9)
        first, jump = max(1, math.ceil(low / step - 1e-9)), max(1, count // 400 + 1)
        choices = [q for k in range(count // jump + 1) if fits(q := (first + k * jump) * step)] + [now] * fits(now)
        hold = min(choices, key=lambda q: (abs(q - now), q))
        forced += abs(hold - now) > 1e-9
        kept = profit(hold if known else now, v)
        still_total += kept
        if known:
            tried = [q for q in choices if price.min() - 1e-6 <= q <= price.max() + 1e-6]
            if tried and not price.min() - 1e-6 <= p <= price.max() + 1e-6:
                outside.append(f"{name} at {p:g} was never tried")
            seen = tried or [hold]
            gains.append((max(profit(q, b) for q in seen) - kept, abs(hold - now) > 1e-9))
        cut = 3 * len(day) // 4
        state, b, *_ = _fit(day[:cut], price[:cut], units[:cut], params["sure"])
        if state == "known":
            base = [(u, s) for u, s in zip(units[:cut][-8:], price[:cut][-8:])]
            test["figures"] += len(day) - cut
            test["sold"] += float(units[cut:].sum())
            test["with_price"] += sum(abs(u - sum(w * (q / s) ** b for w, s in base) / 8) for q, u in zip(price[cut:], units[cut:]))
            test["without_price"] += sum(abs(u - sum(w for w, _ in base) / 8) for u in units[cut:])
    if moved > most:
        outside.append(f"{moved} prices change, and the limit is {most:g}")
    money += [f"{k} is {v:,.2f} in all" for k, v in totals.items() if not same(solution["totals"][k], v, 0.02)]
    counts = {"prices_changed": moved, "effects_known": sum(e["effect"] == "known" for e in solution["effects"])}
    money += [f"{k} is {v}" for k, v in counts.items() if solution["totals"][k] != v]
    checks = [
        _check("limits", outside, f"{len(items)} prices within the margin, the largest change and their own bounds, {moved} of them new", "constraint"),
        _check("effects", effects, f"the effect of the price on {len(items)} items fitted again"),
        _check("profit", money, f"units and profit of {len(items)} items worked out again, {totals['profit']:,.2f} in all"),
        _check("test", [f"{k} is {v:,.2f}" for k, v in test.items() if not same(solution["test"][k], v, 0.01)], f"{test['figures']} later sales figures foretold again from what came before them", "backtest"),
    ]
    if "most_profit" in solution:
        room = max(0, min(most, len(items)) - forced)
        best = still_total + sum(max(0.0, g) for g, free in gains if free) + sum(sorted((max(0.0, g) for g, free in gains if not free), reverse=True)[: int(room)])
        better = [] if same(solution["most_profit"], best, 0.02) and same(totals["profit"], best, 0.02) else [f"prices that earn {best:,.2f} are possible"]
        checks.append(_check("most profit", better, "every allowed price of every item tried again, and none earns more", "optimality"))
    return checks
