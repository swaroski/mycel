"""Judges temperatures and changes from the files. It imports nothing from the solver, and follows
the heat through time step by step."""

from __future__ import annotations

import csv
import itertools
import math
from typing import Any

import numpy as np

from mycel.core import Check, Problem
from mycel.skills.constraints import broken as over

MOST = 20_000  # cheaper combinations tried again, 60 of them in a run over time


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, other: float = 0.0) -> float:
    raw = (raw or "").replace(",", "").strip("$£€ ")
    return other if not raw else -float(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else float(raw)


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


class _Device:
    def __init__(self, files: dict[str, str], seconds: float):
        self.parts, self.seconds = _rows(files["parts"]), seconds
        self.names = [r["part"] for r in self.parts]
        self.links = {frozenset((r["from"], r["to"])): _number(r["resistance"]) for r in _rows(files["links"])}
        self.changes: dict[str, tuple[float, dict]] = {}
        for r in _rows(files["changes"]) if "changes" in files else []:
            cost, links = self.changes.get(r["change"], (0.0, {}))
            self.changes[r["change"]] = cost + _number(r["cost"]), links | {frozenset((r["from"], r["to"])): _number(r["resistance"])}
        self.load = [(_number(r["minute"]) * 60, r["part"], _number(r["heat"])) for r in _rows(files["load"])] if "load" in files else []
        self.most = {r["part"]: _number(r.get("most"), math.inf) for r in self.parts}
        self.held = {r["part"]: _number(r["fixed"]) for r in self.parts if r.get("fixed")}

    def after(self, chosen: tuple[str, ...]) -> dict[frozenset, float]:
        out = dict(self.links)
        for c in chosen:
            out |= self.changes[c][1]
        return out

    def heat(self, moment: float) -> np.ndarray:
        watts = {r["part"]: _number(r.get("heat")) for r in self.parts}
        for _, part, w in sorted((x for x in self.load if x[0] <= moment), key=lambda x: x[0]):
            watts[part] = w
        return np.array([watts[n] for n in self.names])

    def temperatures(self, links: dict[frozenset, float], exact: bool = True) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Moments, temperatures of all parts at each, and the average of each part."""
        n, at = len(self.names), {p: i for i, p in enumerate(self.names)}
        pull = np.zeros((n, n))
        for link, r in links.items():
            a, b = (at[p] for p in link)
            pull[a, b] = pull[b, a] = 1 / r
        held = np.array([p in self.held for p in self.names])
        fixed = np.array([self.held.get(p, 0.0) for p in self.names])
        size = np.array([0.0 if p in self.held else _number(r.get("capacity")) for p, r in zip(self.names, self.parts)])
        # One row for each part: what flows in from the others, less what flows out.
        inflow = pull - np.diag(pull.sum(axis=1))
        if not self.seconds:
            rows = np.where(held[:, None], np.eye(n), inflow)
            t = np.linalg.solve(rows, np.where(held, fixed, -self.heat(0)))
            return np.zeros(1), t[None], t
        # Three-stage Radau steps: the unknown temperatures of all three stages solve one system.
        root = math.sqrt(6)
        stage = np.array([[(88 - 7 * root) / 360, (296 - 169 * root) / 1800, (-2 + 3 * root) / 225], [(296 + 169 * root) / 1800, (88 + 7 * root) / 360, (-2 - 3 * root) / 225], [(16 - root) / 36, (16 + root) / 36, 1 / 9]])
        now = np.where(held, fixed, [_number(r.get("start")) for r in self.parts])
        slow = size > 0
        cuts = sorted({0.0, self.seconds, *(t for t, _, _ in self.load if t < self.seconds)})
        moments, out, total = [], [], np.zeros(n)
        for a, b in zip(cuts, cuts[1:]):
            heat, grid = self.heat(a), np.linspace(0, self.seconds, 401)
            grid = np.r_[a, grid[(grid > a) & (grid < b)], b]
            idle = np.where(held[:, None], np.eye(n), inflow)

            def settle(t: np.ndarray) -> np.ndarray:
                """The parts without capacity take the temperature at which as much flows in as out."""
                rows = np.where(slow[:, None], np.eye(n), idle)
                return np.linalg.solve(rows, np.where(slow, t, np.where(held, fixed, -heat)))

            now = settle(now)
            moments.append(a)
            out.append(now)
            solved: dict[float, tuple[np.ndarray, np.ndarray]] = {}
            for k, (u, v) in enumerate(zip(grid, grid[1:])):
                # The first steps are cut into small ones, where the quick changes happen.
                cut = [0.0, *(v - u) * 0.5 ** np.arange(14 if exact else 6, -1, -1)] if k == 0 else [0.0, *(v - u) * np.arange(1, 3) / 2] if exact else [0.0, v - u]
                for h in np.diff(cut):
                    h = float(h)
                    if (key := round(h, 9)) not in solved:
                        big = np.zeros((3 * n, 3 * n))
                        for i, j in itertools.product(range(3), repeat=2):
                            block = np.where(slow[:, None], -h * stage[i, j] * inflow, 0.0)
                            if i == j:
                                block += np.where(slow[:, None], np.diag(size), idle)
                            big[i * n : i * n + n, j * n : j * n + n] = block
                        given = np.concatenate([np.where(slow, h * stage[i].sum() * heat, np.where(held, fixed, -heat)) for i in range(3)])
                        solved[key] = np.linalg.solve(big, np.tile(np.diag(np.where(slow, size, 0.0)), (3, 1))), np.linalg.solve(big, given)
                    stages = (solved[key][0] @ now + solved[key][1]).reshape(3, n)
                    total += h * (stage[2] @ stages)
                    now = stages[2]
                moments.append(v)
                out.append(now)
        return np.array(moments), np.array(out), total / self.seconds

    def fits(self, chosen: tuple[str, ...], margin: float, exact: bool = True) -> tuple[bool, float]:
        top = self.temperatures(self.after(chosen), exact)[1].max(axis=0)
        worst = max(t + margin - self.most[p] for t, p in zip(top, self.names))
        return worst <= 1e-6, worst


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    d, margin = _Device(problem.datasets, params["minutes"] * 60), params["margin"]
    slack = 1e-4 if d.seconds else 1e-7
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-6, abs_tol=slack)  # noqa: E731
    chosen, totals = tuple(c["change"] for c in solution["changes"]), solution["totals"]
    broken = [f"{c} is not in the file" for c in chosen if c not in d.changes] + ["a change is listed twice"] * (len(set(chosen)) < len(chosen))
    if not broken:
        broken = [f"{a} and {b} change the same link" for a, b in itertools.combinations(chosen, 2) if d.changes[a][1].keys() & d.changes[b][1].keys()]
        broken += [f"{c['change']} costs {d.changes[c['change']][0]:g}" for c in solution["changes"] if not near(c["cost"], d.changes[c["change"]][0])]
    if broken:
        return [_check("changes", broken, "", "constraint")]
    cost, links = math.fsum(d.changes[c][0] for c in chosen), d.after(chosen)
    moments, rows, average = d.temperatures(links)
    top, before = rows.max(axis=0), d.temperatures(d.links)[1].max(axis=0)
    worse = d.temperatures({k: r * (1 + params["doubt"]) for k, r in links.items()})[1].max(axis=0)
    broken = over(problem, {"budget": cost}) + [f"{p} reaches {t:.6g} and may reach {d.most[p] - margin:g}" for p, t in zip(d.names, top) if t > d.most[p] - margin + slack]
    checks = [_check("limits", broken, f"every part stays below its limit, for {cost:,.2f}", "constraint")]

    broken = [] if [r["part"] for r in solution["parts"]] == d.names else ["a part is missing"]
    for r, *mine in zip(solution["parts"], before, top, worse) if not broken else ():
        if not all(near(r[k], v) for k, v in zip(("before", "after", "if_worse"), mine)) or (math.inf if r["most"] is None else r["most"]) != d.most[r["part"]]:
            broken.append(f"{r['part']} reaches {mine[0]:.6g} before, {mine[1]:.6g} after and {mine[2]:.6g} at worst")
    if d.seconds:
        curve = solution["curve"]
        if len(curve) != 25:
            broken.append("the curve is not complete")
        for i, r in enumerate(curve):
            k = int(np.flatnonzero(moments <= i * d.seconds / 24 + 1e-9 * d.seconds)[-1])
            if not near(r["minute"] * 60, moments[k]) or list(r["temperatures"]) != d.names or not all(near(a, b) for a, b in zip(r["temperatures"].values(), rows[k])):
                broken.append(f"the curve is wrong at minute {moments[k] / 60:.4g}")
    checks.append(_check("temperatures", broken, f"{len(d.names)} parts worked out again" + (" in steps through time" if d.seconds else ""), "simulation" if d.seconds else "independent"))

    # Heat is neither made nor lost: what each part gets, gives and stores has to add up.
    at, broken = {p: i for i, p in enumerate(d.names)}, []
    told = {frozenset((f["from"], f["to"])): f for f in solution["flows"]}
    if told.keys() != links.keys() or len(told) != len(solution["flows"]):
        broken.append("a link is missing")
    net = dict.fromkeys(d.names, 0.0)
    for link, f in told.items() if not broken else ():
        if not near(f["resistance"], links[link]) or not near(f["heat"] * links[link], average[at[f["from"]]] - average[at[f["to"]]]):
            broken.append(f"the heat from {f['from']} to {f['to']} is {(average[at[f['from']]] - average[at[f['to']]]) / links[link]:.6g}")
        net[f["from"]] -= f["heat"]
        net[f["to"]] += f["heat"]
    cuts = sorted({0.0, d.seconds, *(t for t, _, _ in d.load if t < d.seconds)})
    heat = sum(d.heat(a) * (b - a) for a, b in zip(cuts, cuts[1:])) / d.seconds if d.seconds else d.heat(0)
    kept = [_number(r.get("capacity")) * (rows[-1][i] - _number(r.get("start"))) / d.seconds if d.seconds and r["part"] not in d.held else 0.0 for i, r in enumerate(d.parts)]
    size = max(1.0, float(np.abs(heat).sum()), max((abs(f["heat"]) for f in told.values()), default=0.0))
    broken += [f"{p} gets {heat[i] + net[p]:.6g} W more than it gives" for i, p in enumerate(d.names) if p not in d.held and abs(heat[i] + net[p] - kept[i]) > 1e-5 * size]
    out = sum(net[p] for p in d.held)
    mine = {"cost": cost, "heat_in": float(heat.sum()), "heat_out": out, "heat_stored": sum(kept), "hottest_margin": min(d.most[p] - t for p, t in zip(d.names, top))}
    broken += [f"{k} is {v:.6g}, not {totals[k]:.6g}" for k, v in mine.items() if abs(v - totals[k]) > max(slack, 1e-5 * size)]
    checks.append(_check("balance of heat", broken, f"{heat.sum():.4g} W in, {out:.4g} W out and {sum(kept):.4g} W stored, and it adds up for every part"))

    broken = [] if [a["change"] for a in solution["alone"]] == list(d.changes) else ["a change is missing"]
    for a in solution["alone"] if not broken else ():
        enough, worst = d.fits((a["change"],), margin)
        if not near(a["worst_excess"], worst) or a["enough_alone"] != enough or not near(a["cost"], d.changes[a["change"]][0]) or a["chosen"] != (a["change"] in chosen):
            broken.append(f"{a['change']} alone leaves {worst:.6g} degrees too much")
    checks.append(_check("each change alone", broken, f"{len(d.changes)} changes tried one at a time"))

    # Cheaper combinations, found by adding changes while the cost stays below.
    tried, stack, names, better = 0, [((), 0.0, 0)], sorted(d.changes, key=lambda c: d.changes[c][0]), []
    limit = MOST if not d.seconds else 60
    while stack and tried < limit:
        some, spent, first = stack.pop()
        if spent < cost - 1e-9:
            tried += 1
            if d.fits(some, margin, exact=False)[1] < -slack:
                better.append(f"{', '.join(some) or 'no change'} is enough and costs {spent:g}")
        for i in range(first, len(names)):
            if spent + d.changes[names[i]][0] < cost - 1e-9 and not any(d.changes[names[i]][1].keys() & d.changes[c][1].keys() for c in some):
                stack.append(((*some, names[i]), spent + d.changes[names[i]][0], i + 1))
    checks.append(_check("cheaper ones", better, f"{'all' if not stack else 'the first'} {tried:,} cheaper combinations fail", "optimality"))
    return checks
