from __future__ import annotations

import datetime as dt
import math
from typing import Any

import numpy as np
from pydantic import Field
from scipy import stats

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MAX_ROWS, MAX_FEATURES = 200_000, 200


class Params(Strict):
    outcome: str = Field("outcome", description="The column with what the treatment may have changed")
    leave_out: list[str] = Field(default_factory=list, max_length=100, description="Columns of `records` to ignore, such as names, and everything the treatment could have changed")
    placebo: str = Field("", description="A column of `records` from before the treatment, best an earlier value of the outcome. The method should find no effect on it")
    confidence: float = Field(0.95, ge=0.8, le=0.999, description="How sure the range is")


def _flag(raw: str) -> int:
    known = {"0": 0, "0.0": 0, "no": 0, "false": 0, "1": 1, "1.0": 1, "yes": 1, "true": 1}
    if raw.strip().lower() not in known:
        raise ValueError(f"{raw!r} is not 1 or 0")
    return known[raw.strip().lower()]


def _period(raw: str) -> float:
    try:
        return tables.number(raw)
    except ValueError:
        return float(dt.date.fromisoformat(raw).toordinal())


def features(columns: dict[str, list[str]]) -> tuple[np.ndarray, list[str]]:
    """What has to match. Numbers with their squares and, where many are 0, whether
    they are. Words as one column for each."""
    out, names = [], []
    for name, raw in columns.items():
        try:
            values = np.array([tables.number(v) for v in raw])
        except ValueError:
            kinds = sorted(set(raw))
            if len(kinds) > 50:
                raise NeedsInput(f"{name} has {len(kinds)} different words, too many to match on. Put it in `leave_out` or group it.") from None
            for k in kinds[1:]:
                out.append(np.array([float(v == k) for v in raw]))
                names.append(f"{name} is {k}")
            continue
        different = len(np.unique(values))
        if different > 1:
            out.append(values)
            names.append(name)
        if different > 2:
            out.append(((values - values.mean()) / values.std()) ** 2)
            names.append(f"spread of {name}")
            if 0.05 < float((values == 0).mean()) < 0.95:
                out.append((values == 0).astype(float))
                names.append(f"{name} is 0")
    if len(out) > MAX_FEATURES:
        raise TooLarge(f"The columns come to {len(out)} things to match, and this solver takes {MAX_FEATURES}. Leave some out.")
    return np.array(out).T if out else np.zeros((len(next(iter(columns.values()), [])), 0)), names


def balance(treated: np.ndarray, others: np.ndarray) -> np.ndarray | None:
    """Weights for the others, as even as can be, with which every column has the
    average of the treated (entropy balancing, Hainmueller 2012). None when no
    weights do."""
    scale = others.std(0)
    scale[scale == 0] = 1
    z, at = (others - treated.mean(0)) / scale, np.zeros(others.shape[1])

    def height(x: np.ndarray) -> float:
        a = z @ x
        return float(a.max() + math.log(np.exp(a - a.max()).sum()))

    for _ in range(300):
        a = z @ at
        w = np.exp(a - a.max())
        w /= w.sum()
        slope = z.T @ w
        if np.abs(slope).max(initial=0) < 1e-10:
            return w
        bend = (z * w[:, None]).T @ z - np.outer(slope, slope)
        step = -np.linalg.lstsq(bend + 1e-12 * np.eye(len(at)), slope, rcond=None)[0]
        size, now = 1.0, height(at)
        while height(at + size * step) > now + 1e-4 * size * (slope @ step) and size > 1e-9:
            size /= 2
        at = at + size * step
        if not np.isfinite(at).all() or np.abs(at).max() > 1e6:
            return None
    return w if np.abs(slope).max() < 1e-7 else None


def weighed(x: np.ndarray, y: np.ndarray, t: np.ndarray, sure: float) -> tuple[dict[str, Any], np.ndarray] | None:
    """The effect on the treated and its range. The error also counts how well the
    columns predict the outcome among the others."""
    one, two = t == 1, t == 0
    w = balance(x[one], x[two])
    if w is None:
        return None
    middle, scale = x.mean(0), x.std(0)
    scale[scale == 0] = 1
    a = np.c_[np.ones(len(x)), (x - middle) / scale]
    root = np.sqrt(w)
    fit = np.linalg.lstsq(a[two] * root[:, None], y[two] * root, rcond=None)[0]
    rest = y - a @ fit
    effect = float(y[one].mean() - w @ y[two])
    error = math.sqrt(float(((rest[one] - rest[one].mean()) ** 2).sum()) / one.sum() ** 2 + float((w**2 * rest[two] ** 2).sum()))
    reach = float(stats.norm.ppf((1 + sure) / 2)) * error
    return {"effect": effect, "low": effect - reach, "high": effect + reach, "error": error}, w


def changed(one: np.ndarray, two: np.ndarray, sure: float) -> dict[str, Any]:
    """The average of `one` minus that of `two`, for groups that spread differently (Welch)."""
    a, b = one.var(ddof=1) / len(one), two.var(ddof=1) / len(two)
    effect, error = float(one.mean() - two.mean()), math.sqrt(a + b)
    free = (a + b) ** 2 / (a**2 / (len(one) - 1) + b**2 / (len(two) - 1)) if error else 1.0
    reach = float(stats.t.ppf((1 + sure) / 2, free)) * error
    return {"effect": effect, "low": effect - reach, "high": effect + reach, "error": error}


class Records:
    def __init__(self, path: str, p: Params):
        # The outcome and the placebo are named as in the file, and tables.read lowers every name.
        self.outcome, self.placebo, leave = p.outcome.strip().lower(), p.placebo.strip().lower(), {c.strip().lower() for c in p.leave_out}
        rows = tables.read(path, {"treated": _flag, self.outcome: tables.number})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} rows, and this solver takes {MAX_ROWS:,}.")
        names = [c for c in rows[0].raw if c not in ("treated", self.outcome) and c not in leave]
        if unknown := [c for c in [*leave, *([self.placebo] if self.placebo else [])] if c not in rows[0].raw]:
            raise NeedsInput(f"There is no column called {', '.join(sorted(unknown))}. The columns are {', '.join(rows[0].raw)}.")
        if not names:
            raise NeedsInput("Add columns with what was known before the treatment. Without them nothing can be made up for.")
        if gaps := [f"line {r.line}, {c}" for r in rows for c in names if not r.raw[c]][:5]:
            raise NeedsInput(f"Some cells are empty: {'; '.join(gaps)}. Fill them in, take those rows out, or put the column in `leave_out`.")
        self.t, self.y = np.array([r["treated"] for r in rows]), np.array([r[self.outcome] for r in rows])
        self.columns = {c: [r.raw[c] for r in rows] for c in names}
        if min(n := (int(self.t.sum()), int((1 - self.t).sum()))) < 10:
            raise NeedsInput(f"There are {n[0]} treated and {n[1]} other rows. Each side needs at least 10.")
        if self.placebo:
            if self.placebo not in self.columns:
                raise NeedsInput(f"{self.placebo} is left out, so it cannot be the placebo.")
            try:
                self.before = np.array([tables.number(v) for v in self.columns[self.placebo]])
            except ValueError:
                raise NeedsInput(f"The placebo {self.placebo} has to be a number in every row.") from None


class Panel:
    def __init__(self, path: str, p: Params):
        self.outcome = p.outcome.strip().lower()
        rows = tables.read(path, {"unit": tables.text, "period": _period, "treated": _flag, self.outcome: tables.number})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} rows, and this solver takes {MAX_ROWS:,}.")
        cells = {(r["unit"], r["period"]): r for r in rows}
        self.periods, units = sorted({r["period"] for r in rows}), sorted({r["unit"] for r in rows})
        if len(cells) != len(rows) or len(rows) != len(units) * len(self.periods):
            raise NeedsInput("Every unit needs exactly one row in every period.")
        starts = {min(q for q in self.periods if cells[u, q]["treated"]) for u in units if any(cells[u, q]["treated"] for q in self.periods)}
        if len(starts) != 1:
            raise NeedsInput("The change has to begin in some units, and at the same time in all of them." if starts else "No row is treated.")
        self.start = starts.pop()
        self.first = self.periods.index(self.start)
        on = [u for u in units if cells[u, self.start]["treated"]]
        if any(not cells[u, q]["treated"] for u in on for q in self.periods[self.first :]):
            raise NeedsInput("A unit that was treated has to stay treated until the last period.")
        self.on, self.off = on, [u for u in units if u not in set(on)]
        if min(len(self.on), len(self.off)) < 3 or not self.first:
            raise NeedsInput("It needs at least 3 treated units, 3 others and one period from before the change.")
        self.y = {side: np.array([[cells[u, q][self.outcome] for q in self.periods] for u in us]) for side, us in (("on", self.on), ("off", self.off))}

    def compare(self, before: slice, after: slice, sure: float) -> dict[str, Any]:
        moved = {k: v[:, after].mean(1) - v[:, before].mean(1) for k, v in self.y.items()}
        return changed(moved["on"], moved["off"], sure)


class EffectFinder(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> tuple[Records | Panel, Params]:
        if len(problem.datasets) != 1:
            raise NeedsInput("Give either `records` or `panel`.")
        kind = Records if "records" in problem.datasets else Panel
        return kind(next(iter(problem.datasets.values())), params), params

    def baseline(self, data: tuple[Records | Panel, Params]) -> Candidate:
        d, _ = data
        plain = d.y[d.t == 1].mean() - d.y[d.t == 0].mean() if isinstance(d, Records) else d.y["on"][:, d.first :].mean() - d.y["off"][:, d.first :].mean()
        return Candidate(name="plain comparison", solution={}, metrics={"effect": float(plain)})

    def propose(self, data: tuple[Records | Panel, Params], attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        d, p = data
        plain = self.baseline(data).metrics["effect"]
        if isinstance(d, Panel):
            return [self._panel(d, p, plain)]
        x, names = features(d.columns)
        found = weighed(x, d.y, d.t, p.confidence)
        if found is None:
            raise NeedsInput("No weighing of the untreated matches the treated, because the two groups hardly overlap. Compare with people who could have been treated too, or leave out a column that sets them apart: " + ", ".join(self._apart(d, x, names)) + ".")
        main, w = found
        effects = [{"what": "effect", **main}]
        if d.placebo:
            x2, _ = features({c: v for c, v in d.columns.items() if c != d.placebo})
            if known := weighed(x2, d.before, d.t, p.confidence):
                effects.append({"what": f"placebo {d.placebo}", **known[0]})
        # How much the answer leans on each column: the same without it.
        for c in d.columns if 1 < len(d.columns) <= 20 else []:
            x3, _ = features({k: v for k, v in d.columns.items() if k != c})
            if other := weighed(x3, d.y, d.t, p.confidence):
                effects.append({"what": f"without {c}", **other[0]})
        two = d.t == 0
        sides = [{"column": n, "treated": float(x[~two, j].mean()), "others": float(x[two, j].mean()), "others_weighed": float(w @ x[two, j])} for j, n in enumerate(names)]
        counted, t = float(1 / (w @ w)), abs(main["effect"]) / main["error"] if main["error"] else 0.0
        f = t / math.sqrt(max(1.0, counted + int(d.t.sum()) - len(names) - 1))
        return [Candidate(name="balanced comparison", solution={
            "effects": effects, "balance": sides, "weights": [float(v) for v in w], "others_that_count": counted,
            # Cinelli and Hazlett (2020): the share of what is left of both that a hidden cause would have to explain.
            "hidden_cause_needed": 0.5 * (math.sqrt(f**4 + 4 * f**2) - f**2), "plain_difference": plain,
        }, metrics={"effect": main["effect"], "low": main["low"], "high": main["high"], "treated": int(d.t.sum()), "compared": int(two.sum()), "plain_difference": plain})]

    def _apart(self, d: Records, x: np.ndarray, names: list[str]) -> list[str]:
        far = np.abs(x[d.t == 1].mean(0) - x[d.t == 0].mean(0)) / np.where(x.std(0) == 0, 1, x.std(0))
        return [names[j] for j in np.argsort(-far)[:3]]

    def _panel(self, d: Panel, p: Params, plain: float) -> Candidate:
        main = d.compare(slice(0, d.first), slice(d.first, None), p.confidence)
        effects = [{"what": "effect", **main}]
        if d.first > 1:  # as if it had begun halfway through the time before
            effects.append({"what": "placebo earlier start", **d.compare(slice(0, d.first // 2), slice(d.first // 2, d.first), p.confidence)})
        over = [{"period": q, "treated": float(d.y["on"][:, j].mean()), "others": float(d.y["off"][:, j].mean())} for j, q in enumerate(d.periods)]
        return Candidate(name="change against change", solution={"effects": effects, "over_time": over, "begins": d.start, "plain_difference": plain},
                         metrics={"effect": main["effect"], "low": main["low"], "high": main["high"], "treated": len(d.on), "compared": len(d.off), "plain_difference": plain})

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: tuple[Records | Panel, Params], best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        d, p = data
        s, main = best.solution, best.solution["effects"][0]
        clear = main["low"] > 0 or main["high"] < 0
        summary = f"The treatment {'raised' if main['effect'] > 0 else 'lowered'} {d.outcome} by about {abs(main['effect']):,.4g} for those who got it." if clear else f"No effect on {d.outcome} is shown. It lies between {main['low']:,.4g} and {main['high']:,.4g}."
        findings = [Finding(status="estimate", text=f"The effect is {main['effect']:+,.4g}, with a {p.confidence:.0%} range from {main['low']:,.4g} to {main['high']:,.4g}. The plain difference is {s['plain_difference']:+,.4g}.")]
        for e in s["effects"][1:]:
            if e["what"].startswith("placebo"):
                bad = e["low"] > 0 or e["high"] < 0
                findings.append(Finding(status="uncertain" if bad else "estimate", text=f"The method finds {e['effect']:+,.4g} for {e['what'][8:]}, {'where the treatment cannot have done anything. Something hidden sets the groups apart, so do not rely on the effect alone.' if bad else 'which chance explains, as it should.'}"))
        leans = sorted((e for e in s["effects"] if e["what"].startswith("without")), key=lambda e: -abs(e["effect"] - main["effect"]))
        if leans:
            findings.append(Finding(status="estimate", text=f"It leans most on {leans[0]['what'][8:]}. Without that column it would be {leans[0]['effect']:+,.4g}."))
        if isinstance(d, Records):
            if clear:
                findings.append(Finding(status="estimate", text=f"Something hidden would explain it away if it accounted for {s['hidden_cause_needed']:.0%} of what is left unexplained, in both who was treated and the outcome."))
            if s["others_that_count"] < 50:
                findings.append(Finding(status="uncertain", text=f"Only about {s['others_that_count']:.0f} of the {best.metrics['compared']:,} others are like the treated, so the answer rests on few."))
            findings.append(Finding(status="assumption", text="Everything that decided who was treated and also moves the outcome is among the columns, and none of the columns was changed by the treatment."))
        else:
            findings.append(Finding(status="assumption", text="Without the change, the treated units would have moved like the others."))
        return summary, findings
