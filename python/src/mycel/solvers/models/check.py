"""Judges a choice of models from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from fractions import Fraction
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _exact(raw: str | None) -> Fraction:
    return Fraction((raw or "0").replace(",", "").strip("$£€ ") or 0)


def _chance(scores: list[Fraction], floor: Fraction) -> float:
    """How likely an option just at the floor is to score this well or better."""
    n, total = len(scores), sum(scores)
    if floor <= 0:
        return 0.0
    if total <= floor * n or floor >= 1:
        return 1.0
    if all(s in (0, 1) for s in scores):
        # Adds up the chance of each number of right answers in whole numbers.
        a, b = floor.numerator, floor.denominator
        ways = sum(math.comb(n, k) * a**k * (b - a) ** (n - k) for k in range(int(total), n + 1))
        return float(Fraction(ways, b**n))
    m, f = float(total / n), float(floor)
    return (f / m) ** (n * m) * (((1 - f) / (1 - m)) ** (n * (1 - m)) if m < 1 else 1.0)


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, confidence: float, check_cost: float, solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b: a is b if a is None or b is None else math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)  # noqa: E731
    limits = {c.name: c.value for c in problem.limits()}
    price = {r["model"]: r for r in _rows(problem.datasets["prices"])}
    tasks = {r["kind"]: r for r in _rows(problem.datasets["tasks"])}
    floors = {k: _exact(r["quality"]) if r.get("quality") else Fraction(str(limits["quality"])) for k, r in tasks.items()}
    # kind and model -> item -> quality, cost, seconds, accepted
    seen: dict[tuple[str, str], dict[str, tuple]] = {}
    for r in _rows(problem.datasets["results"]):
        p = price[r["model"]]
        cost = (_exact(r["tokens_in"]) * _exact(p["input"]) + _exact(r["tokens_out"]) * _exact(p["output"])) / 10**6 + _exact(p.get("per_call"))
        name = r["model"] + (f" ({r['setting']})" if r.get("setting") else "")
        seen.setdefault((r["kind"], name), {})[r["item"]] = (_exact(r["quality"]), cost, _exact(r["seconds"]) if r.get("seconds") else None, r["accepted"].lower() in ("yes", "true", "1") if r.get("accepted") else None)

    real: dict[tuple[str, str, str], dict[str, Any]] = {}
    for kind in tasks:
        mine = {m: items for (k, m), items in seen.items() if k == kind}
        typical = {m: sum(v[1] for v in items.values()) / len(items) for m, items in mine.items()}
        for a, one in mine.items():
            behind = [b for b in mine if typical[a] < typical[b] * (1 - Fraction(1, 10**12)) and one.keys() & mine[b].keys()] if all(v[3] is not None for v in one.values()) else []
            for b in ["", *behind]:
                # What each item went through: the first model, and the second if the first was not accepted.
                paths = [[v] if not b or v[3] else [v, mine[b][i]] for i, v in one.items() if not b or i in mine[b]]
                n = len(paths)
                times = [v[2] for v in (one.values() if not b else [x[i] for x in (one, mine[b]) for i in one.keys() & mine[b].keys()])]
                scores = [p[-1][0] for p in paths]
                real[kind, a, b] = {
                    "items": n, "quality": float(sum(scores) / n), "chance": _chance(scores, floors[kind]), "sent_on": float(Fraction(sum(len(p) > 1 for p in paths), n)),
                    "cost_per_call": float(sum(v[1] for p in paths for v in p) / n) + (check_cost if b else 0.0), "seconds": float(sum(v[2] for p in paths for v in p) / n) if None not in times else None,
                }
    for kind in tasks:  # the correction for comparing several options (Holm)
        most, mine = 0.0, sorted((r for k, r in real.items() if k[0] == kind), key=lambda r: r["chance"])
        for i, r in enumerate(mine):
            most = max(most, min(1.0, r["chance"] * (len(mine) - i)))
            r["doubt"] = most
            r["allowed"] = most <= 1 - confidence + 1e-9 and (r["seconds"] is not None and r["seconds"] <= limits["seconds"] + 1e-9 if "seconds" in limits else True)

    checks: list[Check] = []
    if "options" in solution:
        said = {(o["kind"], o["first"], o["then"]): o for o in solution["options"]}
        broken = [f"{k} is {'missing' if k in real else 'not in the files'}" for k in real.keys() ^ said.keys()] + (["an option is listed twice"] if len(said) != len(solution["options"]) else [])
        checks.append(_check("complete", broken, f"all {len(real)} models and pairs were compared"))
        if broken:
            return checks
        broken = [f"{' '.join(k)}: {f} is {real[k][f]}, not {o[f]}" for k, o in said.items() for f in ("items", "quality", "sent_on", "cost_per_call", "seconds") if not near(real[k][f], o[f])]
        checks.append(_check("measured", broken, f"quality, cost and time of {len(real)} options computed again from the results"))
        broken = [f"{' '.join(k)}: the doubt is {real[k]['doubt']:.6g}, not {o['doubt']:.6g}" for k, o in said.items() if not math.isclose(real[k]["doubt"], o["doubt"], rel_tol=1e-6, abs_tol=1e-9) or real[k]["allowed"] != o["allowed"]]
        checks.append(_check("luck", broken, "the chance that luck explains each result was computed again, and corrected for the number of options"))

    choices = {c["kind"]: c for c in solution["choices"]}
    broken = [f"{k} has no choice" for k in tasks if k not in choices] + (["a kind is listed twice or is not in tasks"] if len(solution["choices"]) != len(tasks) else [])
    limit, dear, total = [], [], 0.0
    for kind, c in choices.items():
        r, calls = real.get((kind, c["first"], c["then"])), float(_exact(tasks.get(kind, {}).get("calls")))
        if r is None:
            limit.append(f"{kind}: nobody measured {c['first']} {c['then']}")
            continue
        total += calls * r["cost_per_call"]
        broken += [f"{kind}: {f} is {want}, not {c[f]}" for f, want in (("calls", calls), ("cost", calls * r["cost_per_call"]), ("floor", float(floors[kind])), *((f, r[f]) for f in ("quality", "sent_on", "cost_per_call", "seconds"))) if not near(want, c[f])]
        if not math.isclose(c["doubt"], r["doubt"], rel_tol=1e-6, abs_tol=1e-9):
            broken.append(f"{kind}: the doubt is {r['doubt']:.6g}")
        if not r["allowed"]:
            limit.append(f"{kind}: {c['first']} {c['then']} is not shown to keep the limits")
        dear += [f"{kind}: {k[1]} {k[2]} is cheaper and also keeps the limits" for k, o in real.items() if k[0] == kind and o["allowed"] and o["cost_per_call"] < r["cost_per_call"] - 1e-12]
    t = solution["totals"]
    if not near(total, t["cost"]) or not near(float(sum(_exact(r["calls"]) for r in tasks.values())), t["calls"]):
        broken.append(f"the cost is {total:,.4f}, not {t['cost']:,.4f}")
    checks.append(_check("limits", limit, f"every choice is above its floor with {confidence:.0%} confidence, and within the time allowed", "constraint"))
    checks.append(_check("bill", broken, f"the cost of {len(choices)} choices added up again"))
    return checks + ([_check("cheapest", dear, "every cheaper option breaks a limit", "optimality")] if "options" in solution else [])
