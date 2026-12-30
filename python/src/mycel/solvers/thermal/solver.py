from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from . import model
from .check import check

PARTS, CHANGES, SHOWN = 150, 40, 24
TIMED = 40, 20  # parts and changes in a run over time, which takes longer to check


class Params(Strict):
    minutes: float = Field(0, ge=0, le=5_000_000, description="How long to look at. 0 is the steady state, after everything has settled")
    margin: float = Field(0, ge=0, description="How many degrees to stay below every limit")
    doubt: float = Field(0.1, ge=0, le=1, description="How much larger the resistances may turn out, as a share, for the column if_worse")


def above(raw: str) -> float:
    if (value := tables.number(raw)) <= 0:
        raise ValueError(f"{raw!r} is not above 0")
    return value


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, files, ask = params, problem.datasets, []
        parts = tables.read(files["parts"], {"part": tables.text}, {"heat": tables.number, "most": tables.number, "fixed": tables.number, "capacity": tables.positive, "start": tables.number})
        links = tables.read(files["links"], {"from": tables.text, "to": tables.text, "resistance": above})
        changes = tables.read(files["changes"], {"change": tables.text, "from": tables.text, "to": tables.text, "resistance": above, "cost": tables.positive}) if "changes" in files else []
        load = tables.read(files["load"], {"part": tables.text, "minute": tables.positive, "heat": tables.number}) if "load" in files else []
        self.names = [r["part"] for r in parts]
        at = {n: i for i, n in enumerate(self.names)}
        if len(at) != len(parts):
            ask.append("Every part needs its own name.")
        for file, rows, columns in (("links", links, ("from", "to")), ("changes", changes, ("from", "to")), ("load", load, ("part",))):
            ask += [f"Line {r.line} of {file} names {r[c]}, which is not in parts." for r in rows for c in columns if r[c] not in at]
        ask += [f"Line {r.line}: a link needs two different parts." for r in [*links, *changes] if r["from"] == r["to"]]
        ask += [f"Line {r.line} of parts: {r['part']} has a fixed temperature, so leave its heat and most empty." for r in parts if r["fixed"] is not None and (r["heat"] or r["most"] is not None)]
        if ask:
            raise NeedsInput(ask[:6])
        pair = lambda r: tuple(sorted((at[r["from"]], at[r["to"]])))  # noqa: E731
        self.links: model.Links = {}
        for r in links:
            if pair(r) in self.links:
                ask.append(f"Line {r.line} of links: {r['from']} and {r['to']} are linked already. Join the two into one, with 1 / (1 / R1 + 1 / R2).")
            self.links[pair(r)] = r["resistance"]
        self.changes: list[tuple[str, float, model.Links]] = []
        for name in dict.fromkeys(r["change"] for r in changes):
            rows = [r for r in changes if r["change"] == name]
            if len({pair(r) for r in rows}) < len(rows):
                ask.append(f"{name} changes one link twice.")
            self.changes.append((name, math.fsum(r["cost"] for r in rows), {pair(r): r["resistance"] for r in rows}))
        most = TIMED if params.minutes else (PARTS, CHANGES)
        if len(parts) > most[0] or len(self.changes) > most[1]:
            raise TooLarge(f"There are {len(parts)} parts and {len(self.changes)} changes, and this solver takes {most[0]} and {most[1]}{' over time' if params.minutes else ''}. Join parts that are always equally warm.")
        self.clash = [{j for j, b in enumerate(self.changes) if j != i and a[2].keys() & b[2].keys()} for i, a in enumerate(self.changes)]
        self.most = np.array([math.inf if r["most"] is None else r["most"] for r in parts])
        if np.isinf(self.most).all():
            ask.append("No part has a limit. Fill in `most` for the parts that must not get too hot.")
        column = lambda key, other: np.array([other if r[key] is None else r[key] for r in parts], dtype=float)  # noqa: E731
        fixed, period = column("fixed", math.nan), params.minutes * 60
        if period and (np.isnan(fixed) & (column("capacity", 0) > 0)).sum() == 0:
            ask.append("A run over time needs the capacity of at least one part, in J/K.")
        if period and (missing := [r["part"] for r in parts if r["fixed"] is None and r["capacity"] and r["start"] is None]):
            ask.append(f"Give the temperature at the start for {', '.join(missing[:5])}.")
        if load and not period:
            ask.append("A load over time needs `minutes`, the length of the period.")
        # Heat needs a way out of every part, or into one that stores it.
        reached = {i for i in range(len(parts)) if not math.isnan(fixed[i]) or period and parts[i]["capacity"]}
        while more := {b for p in self.links for a, b in (p, p[::-1]) if a in reached} - reached:
            reached |= more
        if lost := [n for i, n in enumerate(self.names) if i not in reached]:
            ask.append(f"No link leads from {', '.join(lost[:5])} to a part with a fixed temperature, so the heat has no way out.")
        if ask:
            raise NeedsInput(ask[:6])
        self.network = model.Network(column("heat", 0), fixed, column("capacity", 0), column("start", 0), period, [(r["minute"] * 60, at[r["part"]], r["heat"]) for r in load])
        self.budget = constraints.at_most(problem).get("budget", math.inf)

    def with_changes(self, chosen: tuple[int, ...]) -> model.Links:
        return self.links | {k: r for i in chosen for k, r in self.changes[i][2].items()}

    def peaks(self, chosen: tuple[int, ...]) -> np.ndarray:
        return self.network.run(self.with_changes(chosen))[1].max(axis=0)

    def excess(self, chosen: tuple[int, ...]) -> float:
        """How far the worst part is above its limit."""
        return float((self.peaks(chosen) + self.params.margin - self.most).max())


class ThermalOptimizer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, chosen: tuple[int, ...]) -> Candidate:
        net, links, names = data.network, data.with_changes(chosen), data.names
        moments, rows, average = net.run(links)
        after, before = rows.max(axis=0), data.peaks(())
        worse = net.run({k: r * (1 + data.params.doubt) for k, r in links.items()})[1].max(axis=0)
        most = [None if math.isinf(m) else float(m) for m in data.most]
        parts = [{"part": n, "most": m, "before": float(b), "after": float(a), "if_worse": float(w)} for n, m, b, a, w in zip(names, most, before, after, worse)]
        flows = [{"from": names[a], "to": names[b], "resistance": r, "heat": float((average[a] - average[b]) / r)} for (a, b), r in sorted(links.items())]
        cost = math.fsum(data.changes[i][1] for i in chosen)
        alone = []
        for i, (change, price, _) in enumerate(data.changes):
            over = data.excess((i,))
            alone.append({"change": change, "cost": price, "chosen": i in chosen, "worst_excess": over, "enough_alone": over <= 1e-9})
        out = math.fsum(float((average[a] - average[b]) / r) * (1 if math.isnan(net.fixed[a]) else -1) for (a, b), r in links.items() if math.isnan(net.fixed[a]) != math.isnan(net.fixed[b]))
        given = math.fsum(float(h.sum()) * (e - s) for s, e, h in net.pieces()) / net.seconds if net.seconds else float(net.heat.sum())
        margin = float((data.most - after).min())
        totals = {"cost": cost, "heat_in": given, "heat_out": out, "heat_stored": given - out if net.seconds else 0.0, "hottest_margin": margin}
        solution: dict[str, Any] = {"changes": [{"change": data.changes[i][0], "cost": data.changes[i][1]} for i in sorted(chosen)], "parts": parts, "flows": flows, "alone": alone, "totals": totals}
        if net.seconds:
            grid = np.linspace(0, net.seconds, SHOWN + 1)
            at = [int(np.flatnonzero(moments <= t + 1e-9 * net.seconds)[-1]) for t in grid]
            solution["curve"] = [{"minute": float(moments[i] / 60), "temperatures": {n: float(v) for n, v in zip(names, rows[i])}} for i in at]
        metrics = {"cost": round(cost, 2), "hottest_margin": round(margin, 3), "too_hot_before": int((before > data.most + 1e-9).sum())}
        return Candidate(name=name, solution=solution, metrics=metrics, score=cost)

    def baseline(self, data: Data) -> Candidate:
        chosen: tuple[int, ...] = ()
        now = data.excess(chosen)
        while now > 0:
            tries = [(data.excess((*chosen, i)), i) for i in range(len(data.changes)) if i not in chosen and not data.clash[i] & set(chosen)]
            if not tries or min(tries)[0] >= now - 1e-9:
                break
            now, i = min(tries)
            chosen = (*chosen, i)
        return self._candidate(data, "strongest change first", chosen)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        ends, best, least, proven = time.monotonic() + seconds * 0.7, None, (math.inf, 0.0, ()), True
        for cost, chosen in model.by_cost([c for _, c, _ in data.changes], data.clash):
            if best and cost > best[0] + 1e-9:
                break
            if time.monotonic() > ends:
                proven = False
                break
            over = data.excess(chosen)
            if over <= 0 and (best is None or over < best[1]):
                best = (cost, over, chosen)
            least = min(least, (over, cost, chosen))
        if best is None:
            best = self._late(data) if not proven else None
        if best is None or best[0] > data.budget + 1e-9:
            if not proven:
                return []  # nothing shows that there is none
            self._explain(data, best, least)
        c = self._candidate(data, "cheapest combination", best[2])
        c.metrics["proven_cheapest"], c.time_limited = proven, not proven
        return [c]

    def _late(self, data: Data) -> tuple[float, float, tuple[int, ...]] | None:
        """When there are too many combinations: the hand method, without what turns out not to be needed."""
        named = {c["change"] for c in self.baseline(data).solution["changes"]}
        chosen = tuple(i for i, c in enumerate(data.changes) if c[0] in named)
        if data.excess(chosen) > 0:
            return None
        for i in sorted(chosen, key=lambda i: -data.changes[i][1]):
            if data.excess(rest := tuple(j for j in chosen if j != i)) <= 0:
                chosen = rest
        return math.fsum(data.changes[i][1] for i in chosen), data.excess(chosen), chosen

    def _explain(self, data: Data, best: Any, least: tuple) -> None:
        call = lambda chosen: ", ".join(data.changes[i][0] for i in chosen) or "no change"  # noqa: E731
        if best:
            raise Infeasible([f"The cheapest changes that keep every limit cost {best[0]:,.2f}, and the budget is {data.budget:,.2f}: {call(best[2])}."])
        peaks = data.peaks(least[2])
        worst, spare = int((peaks - data.most).argmax()), f" with {data.params.margin:g} degrees to spare" if data.params.margin else ""
        where = f"{data.names[worst]} at {peaks[worst]:.4g} °C and a limit of {data.most[worst]:g} °C"
        first = f"No combination of these changes keeps every limit{spare}. The nearest is {call(least[2])}, with {where}." if data.changes else f"Not every limit is kept{spare}, and no changes were given to choose from. The worst is {where}."
        raise Infeasible([first, f"Add a stronger change, lower the heat, or allow {peaks[worst] + data.params.margin:.4g} °C there."], solution=self._candidate(data, "", least[2]).solution)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, p, findings = best.solution, best.metrics, data.params, []
        when = f"within {p.minutes:g} minutes" if p.minutes else "in the end"
        hot = [r for r in s["parts"] if r["most"] is not None and r["before"] > r["most"] + 1e-9]
        for r in sorted(hot, key=lambda r: r["most"] - r["before"])[:4]:
            findings.append(Finding(status="estimate", text=f"As it is, {r['part']} reaches {r['before']:.4g} °C {when}, {r['before'] - r['most']:.3g} above its limit. After the changes it reaches {r['after']:.4g} °C."))
        if s["changes"]:
            findings.append(Finding(status="verified", text="No cheaper combination of the changes keeps every limit." if m["proven_cheapest"] else "There were too many combinations to try them all, so a cheaper one may exist."))
            if (other := baseline.metrics["cost"]) > m["cost"] and baseline.metrics["hottest_margin"] >= p.margin:
                findings.append(Finding(status="verified", text=f"Taking the strongest change first would cost {other:,.2f}."))
            single = [a["change"] for a in s["alone"] if a["enough_alone"]]
            findings.append(Finding(status="verified", text=f"Enough by itself: {', '.join(single[:4])}." if single else "None of the changes is enough by itself."))
        limited = [r for r in s["parts"] if r["most"] is not None]
        near = min(limited, key=lambda r: r["most"] - r["after"])
        findings.append(Finding(status="estimate", text=f"The tightest is then {near['part']}, {near['most'] - near['after']:.3g} degrees below its limit."))
        if broken := [r["part"] for r in limited if r["if_worse"] > r["most"] + 1e-9]:
            findings.append(Finding(status="uncertain", text=f"If every resistance is {p.doubt:.0%} larger than given, {', '.join(broken[:4])} {'gets' if len(broken) == 1 else 'get'} too hot again. Set a margin if the resistances are rough."))
        elif p.doubt:
            findings.append(Finding(status="estimate", text=f"The limits still hold when every resistance is {p.doubt:.0%} larger than given."))
        findings.append(Finding(status="assumption", text=f"The surroundings stay at {', '.join(f'{t:g} °C ({n})' for n, t in zip(data.names, data.network.fixed) if not math.isnan(t)) or 'their start'}."))
        names = [c["change"] for c in s["changes"]]
        made = " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
        if not s["changes"]:
            return "Nothing has to change. Every part stays below its limit.", findings
        return f"{len(hot) or 'No'} part{'s get' if len(hot) != 1 else ' gets'} too hot. The cheapest cure is {made}, for {m['cost']:,.2f}.", findings
