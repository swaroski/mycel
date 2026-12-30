from __future__ import annotations

from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict

from . import model
from .check import check


class Params(Strict):
    ahead: float = Field(0, ge=0, description="How far beyond the last reading to look, in the unit of `time`. 0 looks as far as the inputs go, or a quarter of the time covered so far")
    confidence: float = Field(0.95, ge=0.5, le=0.999, description="How sure the ranges are")


class DigitalTwin(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> tuple[model.Twin, Params, np.ndarray, int]:
        t = model.read(problem)
        last, step = t.times[-1], float(np.median(np.diff(t.times)))
        known = min((float(at[-1]) for at, _ in t.inputs.values()), default=np.inf)
        end = last + params.ahead if params.ahead else known if np.isfinite(known) and known > last else last + (last - t.times[0]) / 4
        if end > known:
            if params.ahead:
                raise NeedsInput(f"The inputs end at {known:g}, and looking {params.ahead:g} ahead needs them up to {end:g}.")
            end = known
        later = last + step * np.arange(1, min(500, int(round((end - last) / step))) + 1)
        later = later[later <= end + 1e-9]
        return t, params, np.concatenate([t.times, later]), len(later)

    def _middle(self, t: model.Twin) -> np.ndarray:
        return (t.low + t.high) / 2

    def _error(self, t: model.Twin, said: np.ndarray, upon: slice) -> float:
        """Of all readings in units of how much each quantity varies, so that different ones can be added up."""
        off = (said[upon] - t.read[upon])[:, t.seen] / (np.nanstd(t.read[:, t.seen], axis=0) + 1e-300)
        return float(np.sqrt(np.nanmean(off**2)))

    def baseline(self, data: tuple[model.Twin, Params, np.ndarray, int]) -> Candidate:
        t, _, _, _ = data
        middle = self._middle(t)[None]
        with np.errstate(all="ignore"):
            said = model.follow(t, middle, t.times, 4)[0]
            return Candidate(name="the middle of each range", solution={}, metrics={"error": self._error(t, said, slice(None))})

    def propose(self, data: tuple[model.Twin, Params, np.ndarray, int], attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        t, p, times, later = data
        n, cut = len(t.times), max(3, len(t.times) * 3 // 4)
        full, parts = model.fit(t, n)
        parts = max(parts, model.fine(t, full.sets[None], times))
        said, reach = model.ranges(t, full, times, parts, p.confidence, True)
        # The test: what the first three quarters would have said about the last.
        early, parts = model.fit(t, cut)
        parts = max(parts, model.fine(t, early.sets[None], t.times))
        then, wide = model.ranges(t, early, t.times, parts, p.confidence, True)
        real = t.read[cut:][:, t.seen]
        have = ~np.isnan(real)
        inside = float((np.abs(then[cut:][:, t.seen] - real) <= wide[cut:][:, t.seen])[have].mean())
        stay = np.array([[t.read[:cut, j][~np.isnan(t.read[:cut, j])][-1] if j in t.seen else np.nan for j in range(len(t.quantities))]] * n)
        before, after = self._error(t, then, slice(0, cut)), self._error(t, then, slice(cut, None))
        settled = np.sqrt(np.diag(full.spread)) * 2 < (t.high - t.low) / 4
        at_edge = np.minimum(full.sets - t.low, t.high - full.sets) < 1e-4 * (t.high - t.low)
        sd = _z(p.confidence) * np.sqrt(np.diag(full.spread))
        also = model.others(t, full, parts)
        constants = []
        for k, name in enumerate(t.constants):
            i = t.unknown.index(k) if k in t.unknown else None
            constants.append({"constant": name, "value": float(t.value[k]), "low": float(t.value[k]), "high": float(t.value[k]), "fitted": False, "settled": True} if i is None else
                             {"constant": name, "value": float(full.sets[i]), "low": float(max(t.low[i], full.sets[i] - sd[i])), "high": float(min(t.high[i], full.sets[i] + sd[i])), "fitted": True, "settled": bool(settled[i] and not at_edge[i])})
        for k, other in also:
            c = constants[t.unknown[k]]
            c.update(settled=False, low=min(c["low"], float(other[k])), high=max(c["high"], float(other[k])))
        forecast = [{"time": float(times[i]), "quantity": q, "value": float(said[i, j]), "low": float(said[i, j] - reach[i, j]), "high": float(said[i, j] + reach[i, j])} for i in range(n, n + later) for j, q in enumerate(t.quantities)]
        alarms = []
        for q, (low, high) in t.alarms.items():
            for side, limit in (("low", low), ("high", high)):
                beyond = [r for r in forecast if r["quantity"] == q and limit is not None and (r["value"] < limit if side == "low" else r["value"] > limit)]
                if beyond:
                    alarms.append({"quantity": q, "limit": side, "at": limit, "time": beyond[0]["time"], "value": beyond[0]["value"]})
        drift = after > 2 * before and inside < p.confidence - 0.2
        test = {"from_time": float(t.times[cut]), "constants": [float(v) for v in early.sets], "error": after, "no_change_error": self._error(t, stay, slice(cut, None)), "error_before": before, "inside_range": inside}
        track = [{"time": float(t.times[i]), "quantity": t.quantities[j], "read": float(t.read[i, j]), "said": float(said[i, j])} for i in range(n) for j in t.seen if not np.isnan(t.read[i, j])]
        error = self._error(t, said[:n], slice(None))
        return [Candidate(name="fitted to the readings", solution={
            "constants": constants, "also_fits": [{"constant": t.constants[t.unknown[k]], "constants": [float(v) for v in other]} for k, other in also], "scatter": [{"quantity": t.quantities[j], "typical_miss": float(v)} for j, v in zip(t.seen, full.noise)], "test": test, "drift": bool(drift), "alarms": alarms, "forecast": forecast, "track": track,
        }, metrics={"error": error, "test_error": after, "no_change_error": test["no_change_error"], "inside_range": inside, "drift": int(drift), "alarms": len(alarms)}, score=error)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: tuple[model.Twin, Params, np.ndarray, int], best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        t, p, _, _ = data
        s, test = best.solution, best.solution["test"]
        fitted = [c for c in s["constants"] if c["fitted"]]
        good = [c for c in fitted if c["settled"]]
        summary = f"The model fits: {'; '.join(c['constant'] + ' is ' + format(c['value'], '.4g') for c in good[:4]) or 'no constant could be settled'}."
        if s["drift"]:
            summary = f"Since time {test['from_time']:g} the real thing no longer behaves like the model did before. {summary}"
        elif s["alarms"]:
            a = s["alarms"][0]
            summary = f"{a['quantity']} is expected to go {'below' if a['limit'] == 'low' else 'above'} {a['at']:g} at time {a['time']:g}. {summary}"
        findings = [Finding(status="verified", text=f"From the first three quarters of the readings, the model said the rest with a typical miss of {test['error']:.2f} times their usual variation. Saying that nothing changes would have missed by {test['no_change_error']:.2f}. {test['inside_range']:.0%} of them lay in the {p.confidence:.0%} range.")]
        if s["drift"]:
            findings.append(Finding(status="uncertain", text=f"The misses grew from {test['error_before']:.2f} to {test['error']:.2f}. Something in the system changed, a sensor is off, or the model lacks a part. The forecast below may be wrong for the same reason."))
        for c in fitted:
            if c["settled"]:
                findings.append(Finding(status="estimate", text=f"{c['constant']} is {c['value']:.4g}, between {c['low']:.4g} and {c['high']:.4g}."))
            else:
                findings.append(Finding(status="uncertain", text=f"These readings do not settle {c['constant']}. Anything between {c['low']:.4g} and {c['high']:.4g} fits about as well, or it lies at the edge of what you allowed."))
        for a in s["alarms"]:
            findings.append(Finding(status="estimate", text=f"{a['quantity']} is expected to pass its {a['limit']} limit of {a['at']:g} at time {a['time']:g}."))
        findings.append(Finding(status="assumption", text="The equations describe the system, and each reading scatters by itself around them."))
        return summary, findings


def _z(sure: float) -> float:
    from statistics import NormalDist

    return NormalDist().inv_cdf((1 + sure) / 2)
