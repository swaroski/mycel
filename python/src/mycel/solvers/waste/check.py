"""Judges an order plan from the files. It imports nothing from the solver and keeps stock as a list of deliveries."""

from __future__ import annotations

import csv
import math
from itertools import product
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str | None) -> list[dict[str, str]]:
    if path is None:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _n(raw: str | None, empty: float = 0.0) -> float:
    raw = (raw or "").replace(",", "").strip("$£€% ")
    return float(raw) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _loss(weeks: list[tuple[float, float]], item: dict[str, str]) -> float:
    """What is lost per unit used whatever is ordered: as told, or the least that any week shows."""
    if item.get("loss_percent"):
        return _n(item["loss_percent"]) / 100
    return min([t / u for u, t in weeks if u > 0] or [0.0])


class Shelf:
    """Deliveries with the week they came in, the oldest used first."""

    def __init__(self, keeps: int, pack: float):
        self.keeps, self.pack, self.lots, self.week = keeps, pack, [], 0

    def week_with(self, level: float, need: float) -> tuple[float, bool, float]:
        has, order = math.fsum(q for _, q in self.lots), 0.0
        if level - has > 1e-9 * self.pack:
            order = self.pack * math.ceil((level - has) / self.pack - 1e-9)
        self.lots.append((self.week, order))
        kept = []
        for came, q in self.lots:
            used = min(q, need)
            need -= used
            kept.append((came, q - used))
        self.week += 1
        gone = math.fsum(q for came, q in kept if self.week - came >= self.keeps)
        self.lots = [(came, q) for came, q in kept if self.week - came < self.keeps and q > 0]
        return order, need > 1e-9, gone


def check(problem: Problem, window: int, solution: dict[str, Any]) -> list[Check]:
    files, limits = problem.datasets, {c.name: c.value for c in problem.limits()}
    short, items = limits.get("short_weeks", 0.1), {r["item"]: r for r in _rows(files["items"])}
    past: dict[str, list[dict[str, str]]] = {}
    for r in _rows(files["weeks"]):
        past.setdefault(r["item"], []).append(r)
    past = {n: rows[-window:] for n, rows in past.items()}
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-4, abs_tol=2e-3)  # noqa: E731
    if [o["item"] for o in solution["orders"]] != list(past):
        return [_check("items", ["the list of items is not that of the file"], "", "constraint")]

    def level(weeks: list[tuple[float, float]], item: dict[str, str]) -> tuple[float, float]:
        lost = _loss(weeks, item)
        needs, n = sorted((u * (1 + lost) for u, _ in weeks), reverse=True), len(weeks)
        # At most this many weeks may need more, so that one more week like them falls short rarely enough.
        return needs[max(0, n - math.ceil((n + 1) * (1 - short) - 1e-9))], lost

    promise, figures, tested, money, now = [], [], [], {}, 0.0
    tests = {t["item"]: t for t in solution["tests"]}
    for o in solution["orders"]:
        n, rows, item = o["item"], past[o["item"]], items[o["item"]]
        weeks, count, cost = [(_n(r["used"]), _n(r["thrown"])) for r in rows], len(rows), _n(item["cost"])
        keeps, pack = int(_n(item.get("keeps_weeks"), 1)), _n(item.get("pack"), 1e-6)
        right, lost = level(weeks, item)
        above = sum(u * (1 + lost) > o["order_up_to"] + 1e-3 for u, _ in weeks)
        if (above + 1) / (count + 1) > short + 1e-9:
            promise.append(f"{n} needs more than {o['order_up_to']:g} in {above} of {count} weeks, which is too often")
        shelf = Shelf(keeps, pack)
        # Played with the level before it was rounded for the answer.
        exact = right if near(right, o["order_up_to"]) else max((u * (1 + lost) for u, _ in weeks), default=0.0)
        played = [shelf.week_with(exact, u * (1 + lost)) for u, _ in weeks]
        used = math.fsum(u for u, _ in weeks)
        then = (math.fsum(p[2] for p in played) + used * lost) / count
        money[n] = then * cost
        now += math.fsum(t for _, t in weeks) / count * cost
        true = {
            "order_up_to": exact, "usual_order": math.fsum(p[0] for p in played) / count, "bought_now": math.fsum(_n(r["bought"]) for r in rows) / count, "used": used / count, "thrown_now": math.fsum(t for _, t in weeks) / count, "thrown_then": then,
            "waste_cost_now": math.fsum(t for _, t in weeks) / count * cost, "waste_cost_then": money[n], "short_weeks": sum(p[1] for p in played), "weeks": count, "handling_loss": lost,
        }
        figures += [f"{k} of {n} is {v:,.4f}, not {o[k]:,.4f}" for k, v in true.items() if not near(v, o[k])]
        last = min(13, count - max(8, math.ceil(1 / short - 1e-9) - 1))
        if (last > 0) != (n in tests):
            tested.append(f"the test of {n} is missing")
        elif last > 0 and near(right, o["order_up_to"]):
            shelf, missed, gone = Shelf(keeps, pack), 0, 0.0
            for i in range(count - last, count):
                known, part = level(weeks[:i], item)
                _, miss, old = shelf.week_with(known, weeks[i][0] * (1 + part))
                missed, gone = missed + miss, gone + old + weeks[i][0] * part
            t = tests[n]
            if t["weeks"] != last or t["short_weeks"] != missed or not near(gone / last, t["thrown"]) or not near(math.fsum(w for _, w in weeks[-last:]) / last, t["thrown_really"]):
                tested.append(f"{n} falls short in {missed} of {last} weeks and wastes {gone / last:.4f} a week, not as told")
    least = [o["item"] for o in solution["orders"] if not near(level([(_n(r["used"]), _n(r["thrown"])) for r in past[o["item"]]], items[o["item"]])[0], o["order_up_to"])]
    checks = [
        _check("promise", promise, f"each of {len(past)} items is covered often enough for a limit of {short:.4g}", "constraint"),
        _check("figures", figures, f"{sum(map(len, past.values())):,} weeks played again with the new orders"),
        _check("test", tested, f"{sum(t['weeks'] for t in tests.values()):,} weeks played with levels that did not know them", "backtest"),
    ]
    if solution["lowest"]:
        checks.append(_check("no lower level", [f"a lower level would do for {', '.join(least[:3])}"] if least else [], "with any lower level an item would fall short too often", "optimality"))

    cuts: dict[str, dict[str, float]] = {}
    price: dict[str, float] = {}
    for r in _rows(files.get("measures")):
        cuts.setdefault(r["measure"], {})[r.get("item", "")] = _n(r["cuts_percent"]) / 100
        price[r["measure"]] = price.get(r["measure"], 0.0) + _n(r.get("cost_per_week"))

    def left(chosen: tuple[str, ...]) -> float:
        return math.fsum(v * math.prod(1 - cuts[m].get(n, cuts[m].get("", 0.0)) for m in chosen) for n, v in money.items())

    whole, taken = left(()), tuple(r["measure"] for r in solution["measures"] if r["chosen"])
    if sorted(r["measure"] for r in solution["measures"]) != sorted(cuts):
        return [*checks, _check("measures", ["the list of measures is not that of the file"], "", "constraint")]
    spent, t = math.fsum(price[m] for m in taken), solution["totals"]
    broken = [f"{r['measure']} saves {whole - left((r['measure'],)):,.4f} and costs {price[r['measure']]:,.4f}" for r in solution["measures"] if not near(whole - left((r["measure"],)), r["saves_per_week"]) or not near(price[r["measure"]], r["cost_per_week"])]
    true = {"waste_now": now, "waste_with_orders": whole, "waste_then": left(taken), "measures_cost": spent, "saved_per_week": now - left(taken) - spent}
    broken += [f"{k} is {v:,.4f}, not {t[k]:,.4f}" for k, v in true.items() if not near(v, t[k])]
    checks.append(_check("money", broken, f"waste of {now:,.2f} a week now and {true['waste_then']:,.2f} then, worked out again"))
    if spent > limits.get("budget", math.inf) + 1e-6:
        checks.append(_check("budget", [f"the measures cost {spent:,.2f} a week"], "", "constraint"))
    if not solution["lowest"]:
        return checks
    ours, better, tried = true["waste_then"] + spent, [], 0
    for pick in product((False, True), repeat=len(cuts)):
        other = tuple(m for m, p in zip(cuts, pick) if p)
        cost = math.fsum(price[m] for m in other)
        if cost <= limits.get("budget", math.inf) + 1e-9:
            tried += 1
            if cost < ours and left(other) + cost < ours - 0.005:
                better.append(f"{', '.join(other) or 'no measure'} would do better")
    checks.append(_check("no better measures", better, f"none of {tried:,} combinations of measures within the budget saves more", "optimality"))
    return checks
