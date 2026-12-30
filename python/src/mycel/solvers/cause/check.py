"""Judges the effect from the file alone. It shares no code with solver.py."""

from __future__ import annotations

import csv
import datetime as dt
import math
import statistics
from typing import Any

import numpy as np

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def _number(raw: str) -> float | None:
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None


def _on(raw: str) -> bool:
    return raw.lower() in ("1", "1.0", "yes", "true")


def _near(a: float, b: float, scale: float) -> bool:
    return math.isfinite(a) and abs(a - b) <= 1e-6 * max(1e-9, scale)


def _match(rows: list[dict[str, str]], columns: list[str]) -> list[list[float]]:
    """Each thing to match, as a list over all rows."""
    out = []
    for c in columns:
        values = [_number(r[c]) for r in rows]
        if any(v is None for v in values):
            out += [[float(r[c] == k) for r in rows] for k in sorted({r[c] for r in rows})[1:]]
            continue
        kinds = set(values)
        if len(kinds) > 1:
            out.append(values)
        if len(kinds) > 2:
            m, s = statistics.fmean(values), statistics.pstdev(values)
            out.append([((v - m) / s) ** 2 for v in values])
            if 0.05 < sum(v == 0 for v in values) / len(values) < 0.95:
                out.append([float(v == 0) for v in values])
    return out


def _solve(rows: np.ndarray, right: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """Weighted least squares by an orthogonal basis, column after column."""
    basis, fitted = [], np.zeros(len(right))
    for column in rows.T:
        v = column.astype(float).copy()
        size = math.sqrt(float(weight @ (v * v)))
        for _ in range(2):
            for b in basis:
                v -= float(weight @ (b * v)) * b
        left = math.sqrt(float(weight @ (v * v)))
        if left > 1e-7 * max(size, 1e-300):
            basis.append(v / left)
    for b in basis:
        fitted += float(weight @ (b * right)) * b
    return fitted


def _estimate(matched: list[list[float]], y: np.ndarray, t: np.ndarray, sure: float, w: np.ndarray | None = None) -> tuple[float, float, float, np.ndarray]:
    """Effect, range and weights. Without weights it finds them by plain gradient
    steps with curvature, from the condition they have to meet."""
    x = np.array(matched).T if matched else np.zeros((len(y), 0))
    one, two = np.flatnonzero(t), np.flatnonzero(~t)
    # A basis of the columns among the others makes the search well behaved.
    raw = x[two] - x[one].mean(0)
    size = np.where(raw.std(0) == 0, 1, raw.std(0))
    u, sing, vt = np.linalg.svd(raw / size, full_matrices=False)
    z = u[:, sing > 1e-9 * max(1.0, sing.max(initial=0))] * math.sqrt(len(two))
    if w is None:
        from scipy.optimize import minimize
        from scipy.special import logsumexp

        def height(a: np.ndarray) -> tuple[float, np.ndarray]:
            e = z @ a
            p = np.exp(e - logsumexp(e))
            return float(logsumexp(e)), z.T @ p

        found = minimize(height, np.zeros(z.shape[1]), jac=True, method="BFGS", options={"gtol": 1e-9, "maxiter": 5000})
        e = z @ found.x
        w = np.exp(e - logsumexp(e))
    effect = float(y[one].mean() - w @ y[two])
    # What the columns predict: fitted among the others, carried over to the treated.
    a = np.c_[np.ones(len(two)), x[two]]
    fitted = _solve(a, y[two], w)
    spread = np.where(x.std(0) == 0, 1, x.std(0))
    scaled = np.c_[np.ones(len(two)), (x[two] - x.mean(0)) / spread]
    coef = np.linalg.pinv(scaled * np.sqrt(w)[:, None], rcond=1e-10) @ (fitted * np.sqrt(w))
    ahead = np.c_[np.ones(len(one)), (x[one] - x.mean(0)) / spread] @ coef
    rest = y[one] - ahead
    error = math.sqrt(float(((rest - rest.mean()) ** 2).sum()) / len(one) ** 2 + float((w**2 * (y[two] - fitted) ** 2).sum()))
    return effect, error, statistics.NormalDist().inv_cdf((1 + sure) / 2) * error, w


def _claim(name: str, said: dict[str, Any], effect: float, error: float, reach: float, loose: float = 1.0) -> Check:
    scale = loose * max(abs(effect), error, reach)
    good = all(_near(said[k], v, scale) for k, v in (("effect", effect), ("error", error), ("low", effect - reach), ("high", effect + reach)))
    return Check(name=name, kind="independent", passed=good, detail=f"computed again: {effect:.6g}, from {effect - reach:.6g} to {effect + reach:.6g}; the solution says {said['effect']:.6g}, from {said['low']:.6g} to {said['high']:.6g}")


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    return _records(problem, params, solution) if "records" in problem.datasets else _panel(problem, params, solution)


def _records(problem: Problem, params: dict[str, Any], s: dict[str, Any]) -> list[Check]:
    rows, outcome = _rows(problem.datasets["records"]), params["outcome"].strip().lower()
    leave, placebo = {c.strip().lower() for c in params["leave_out"]}, params["placebo"].strip().lower()
    columns = [c for c in rows[0] if c not in ("treated", outcome) and c not in leave]
    t = np.array([_on(r["treated"]) for r in rows])
    y = np.array([_number(r[outcome]) for r in rows], float)
    sure, matched = params["confidence"], _match(rows, columns)
    x, w = np.array(matched).T, np.array(s["weights"], float)
    checks = []
    if len(w) != (~t).sum() or not np.isfinite(w).all() or (w < 0).any():
        return [Check(name="weights", kind="constraint", passed=False, detail="every untreated row needs one weight of 0 or more")]
    aim, got, spread = x[t].mean(0), w @ x[~t], np.where(x.std(0) == 0, 1, x.std(0))
    worst = float((np.abs(got - aim) / spread).max(initial=0))
    checks.append(Check(name="balance", kind="constraint", passed=abs(w.sum() - 1) < 1e-9 and worst < 1e-6, detail=f"the weights add up to {w.sum():.9f}, and the largest difference left between the groups is {worst:.1e} standard deviations"))
    # Weights whose logarithm is a straight line in the columns are the most even ones that balance.
    sees = w > w.max() * 1e-12
    a = np.c_[np.ones(sees.sum()), ((x[~t] - x[~t].mean(0)) / spread)[sees]]
    log = np.log(w[sees])
    off = float(np.abs(log - a @ np.linalg.lstsq(a, log, rcond=None)[0]).max())
    checks.append(Check(name="most_even_weights", kind="optimality", passed=off < 1e-5 * max(1.0, float(np.abs(log).max())), detail=f"the logarithm of the weights is off a straight line in the columns by at most {off:.1e}, so no other weights balance as evenly"))
    effects = {e["what"]: e for e in s["effects"]}
    checks.append(_claim("effect", effects["effect"], *_estimate(matched, y, t, sure, w)[:3]))
    wanted = {"effect"}

    def balances(columns: list[str], w: np.ndarray) -> bool:
        x = np.array(_match(rows, columns)).T
        return bool((np.abs(w @ x[~t] - x[t].mean(0)) / np.where(x.std(0) == 0, 1, x.std(0))).max(initial=0) < 1e-6)

    if placebo and f"placebo {placebo}" in effects:
        before = np.array([_number(r[placebo]) for r in rows], float)
        checks.append(_claim("placebo", effects[f"placebo {placebo}"], *_estimate(_match(rows, [c for c in columns if c != placebo]), before, t, sure)[:3], loose=100))
        wanted.add(f"placebo {placebo}")
    elif placebo and balances(rest := [c for c in columns if c != placebo], _estimate(_match(rows, rest), y, t, sure)[3]):
        checks.append(Check(name="placebo", kind="independent", passed=False, detail=f"the test on {placebo} is missing"))
    wrong = []
    for c in columns if 1 < len(columns) <= 20 else []:
        if said := effects.get(f"without {c}"):
            again = _claim(c, said, *_estimate(_match(rows, [k for k in columns if k != c]), y, t, sure)[:3], loose=100)
            wrong += [] if again.passed else [f"without {c}: {again.detail}"]
            wanted.add(f"without {c}")
        elif balances(rest := [k for k in columns if k != c], _estimate(_match(rows, rest), y, t, sure)[3]):
            wrong.append(f"the estimate without {c} is missing")
    checks.append(Check(name="leaning", kind="independent", passed=not wrong and set(effects) == wanted and len(s["effects"]) == len(wanted), detail="; ".join(wrong[:3]) or f"{len(wanted) - 1} other estimates computed again"))
    plain = statistics.fmean(y[t]) - statistics.fmean(y[~t])
    sides = s["balance"]
    same = len(sides) == len(matched) and all(_near(b["treated"], aim[j], spread[j]) and _near(b["others"], x[~t][:, j].mean(), spread[j]) and _near(b["others_weighed"], got[j], spread[j]) for j, b in enumerate(sides))
    counted = 1 / math.fsum(v * v for v in w)
    main = effects["effect"]
    f2 = (main["effect"] / main["error"]) ** 2 / max(1.0, counted + int(t.sum()) - len(matched) - 1) if main["error"] else 0.0
    # The share r with r^2 / (1 - r) = f^2, found by halving.
    low, high = 0.0, 1.0
    for _ in range(80):
        half = (low + high) / 2
        low, high = (half, high) if half * half < f2 * (1 - half) else (low, half)
    same = same and _near(s["plain_difference"], plain, float(y.std())) and _near(s["others_that_count"], counted, counted) and abs(s["hidden_cause_needed"] - low) < 1e-6
    checks.append(Check(name="numbers_beside", kind="independent", passed=same, detail=f"the averages of both groups, the plain difference {plain:.6g}, {counted:.1f} others that count and the hidden cause needed ({low:.1%}) computed again"))
    return checks


def _panel(problem: Problem, params: dict[str, Any], s: dict[str, Any]) -> list[Check]:
    from scipy.special import stdtrit

    outcome, by_unit, began = params["outcome"].strip().lower(), {}, set()

    def when(raw: str) -> float:
        n = _number(raw)
        return float(dt.date.fromisoformat(raw).toordinal()) if n is None else n

    for r in _rows(problem.datasets["panel"]):
        by_unit.setdefault(r["unit"], {})[when(r["period"])] = _number(r[outcome])
        if _on(r["treated"]):
            began.add((r["unit"], when(r["period"])))
    on, start = {u for u, _ in began}, min(q for _, q in began)
    periods = sorted({q for v in by_unit.values() for q in v})

    def compare(before: list[float], after: list[float]) -> tuple[float, float, float]:
        moves = {True: [], False: []}
        for u, v in by_unit.items():
            moves[u in on].append(statistics.fmean(v[q] for q in after) - statistics.fmean(v[q] for q in before))
        (m1, v1, n1), (m0, v0, n0) = ((statistics.fmean(g), statistics.variance(g), len(g)) for g in (moves[True], moves[False]))
        error = math.sqrt(v1 / n1 + v0 / n0)
        free = error**4 / ((v1 / n1) ** 2 / (n1 - 1) + (v0 / n0) ** 2 / (n0 - 1)) if error else 1.0
        return m1 - m0, error, float(stdtrit(free, (1 + params["confidence"]) / 2)) * error

    old, new = [q for q in periods if q < start], [q for q in periods if q >= start]
    checks = [_claim("effect", s["effects"][0], *compare(old, new))]
    if len(old) > 1:
        half = len(old) // 2
        said = next((e for e in s["effects"] if e["what"] == "placebo earlier start"), None)
        checks.append(_claim("placebo", said, *compare(old[:half], old[half:])) if said else Check(name="placebo", kind="independent", passed=False, detail="the test on an earlier start is missing"))
    checks.append(Check(name="only_what_was_tested", kind="independent", passed=len(s["effects"]) == 1 + (len(old) > 1) and s["begins"] == start, detail=f"the change begins at {start:g}"))
    size = max(abs(v) for u in by_unit.values() for v in u.values()) or 1.0
    average = {(q, side): statistics.fmean(v[q] for u, v in by_unit.items() if (u in on) is side) for q in periods for side in (True, False)}
    same = [o["period"] for o in s["over_time"]] == periods and all(_near(o["treated"], average[o["period"], True], size) and _near(o["others"], average[o["period"], False], size) for o in s["over_time"])
    plain = statistics.fmean(average[q, True] for q in new) - statistics.fmean(average[q, False] for q in new)
    checks.append(Check(name="numbers_beside", kind="independent", passed=same and _near(s["plain_difference"], plain, size), detail=f"the averages of {len(periods)} periods and the plain difference {plain:.6g} computed again"))
    return checks
