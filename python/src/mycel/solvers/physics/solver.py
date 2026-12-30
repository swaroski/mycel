from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import formulas, tables

from .check import check

STATES, QUANTITIES, MOMENTS, EVERY = 40, 60, 2000, 20
SHIFT = 1e-6  # share of the time by which a value may come early or late, so that sudden jumps can be compared
RULES = {"same": "stay the same", "falls": "never rise", "rises": "never fall"}


class Params(Strict):
    until: float = Field(gt=0, description="How long to follow the system, in the unit of time of the rates")
    accuracy: float = Field(1e-4, ge=1e-7, le=0.01, description="The error that is still fine, as a share of the largest value of each state")


class Late(Exception):
    pass


def rule(raw: str) -> str:
    if raw.lower() not in RULES:
        raise ValueError(f"{raw!r} is not same, falls or rises")
    return raw.lower()


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, files, ask = params, problem.datasets, []
        self.states = tables.read(files["states"], {"state": tables.text, "start": tables.number, "rate": tables.text}, {"unit": tables.text})
        fixed = tables.read(files["constants"], {"constant": tables.text, "value": tables.number}) if "constants" in files else []
        self.lines = tables.read(files["quantities"], {"quantity": tables.text, "formula": tables.text}, {"rule": rule, "least": tables.number, "most": tables.number, "unit": tables.text}) if "quantities" in files else []
        if len(self.states) > STATES or len(self.lines) > QUANTITIES:
            raise TooLarge(f"There are {len(self.states)} states and {len(self.lines)} quantities, and this solver takes {STATES} and {QUANTITIES}.")
        self.names, known = [r["state"] for r in self.states], {"t"}
        for file, r, name in [*(("states", r, r["state"]) for r in self.states), *(("constants", r, r["constant"]) for r in fixed), *(("quantities", r, r["quantity"]) for r in self.lines)]:
            if not formulas.allowed(name) or name in known:
                ask.append(f"Line {r.line} of {file}: {name!r} is used already, or is not a name of letters, digits and _ that a formula can hold. The time is t.")
            known.add(name)
        self.constants, self.quantities, self.rates = {r["constant"]: np.float64(r["value"]) for r in fixed}, [], []
        known = {"t", *self.names, *self.constants}
        for r in self.lines:
            self.quantities.append((r["quantity"], *self._read(r["formula"], known, f"Line {r.line} of quantities: the formula for {r['quantity']}", ask)))
            known.add(r["quantity"])
        for r in self.states:
            self.rates.append(self._read(r["rate"], known, f"Line {r.line} of states: the rate of {r['state']}", ask))
        if ask:
            raise NeedsInput(ask[:6])
        # Only the quantities that a rate needs are worked out at each step.
        needed = {n for _, used in self.rates for n in used}
        for name, _, used in reversed(self.quantities):
            needed |= used if name in needed else set()
        self.inner = [(name, run) for name, run, _ in self.quantities if name in needed]
        self.start, self.ends = np.array([r["start"] for r in self.states]), math.inf
        for r, v in zip(self.states, self.slope(0.0, self.start)):
            if not math.isfinite(v):
                raise NeedsInput(f"Line {r.line} of states: the rate of {r['state']} has no value at the start, such as a division by 0 or the root of a negative number.")

    @staticmethod
    def _read(text: str, known: set[str], what: str, ask: list[str]) -> tuple[Any, set[str]]:
        try:
            return formulas.read(text, known)
        except ValueError as e:
            ask.append(f"{what} {e}.")
            return None, set()

    def slope(self, t: float, y: np.ndarray) -> np.ndarray:
        if time.monotonic() > self.ends:
            raise Late
        at: dict[str, Any] = {**self.constants, "t": np.float64(t), **dict(zip(self.names, y))}
        with np.errstate(all="ignore"):
            for name, run in self.inner:
                at[name] = run(at)
            return np.array([run(at) for run, _ in self.rates], dtype=float)

    def everything(self, t: np.ndarray, y: np.ndarray) -> dict[str, np.ndarray]:
        """All states and quantities at many moments."""
        at: dict[str, Any] = {**self.constants, "t": t, **dict(zip(self.names, y))}
        with np.errstate(all="ignore"):
            for name, run, _ in self.quantities:
                at[name] = np.broadcast_to(run(at), t.shape)
        return {n: np.asarray(at[n], dtype=float) for n in [*self.names, *(q for q, _, _ in self.quantities)]}


class PhysicsSimulator(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def baseline(self, data: Data) -> Candidate:
        """Euler's method, with its error measured by halving the step."""
        ends, runs = data.params.until, []
        for steps in (1000, 2000):
            y, rows, h = data.start.copy(), [data.start], ends / steps
            for i in range(steps):
                with np.errstate(all="ignore"):
                    y = y + h * data.slope(i * h, y)
                rows.append(y)
            runs.append(np.array(rows[:: steps // 1000]).T)
        moments = np.linspace(0, ends, 1001)
        with np.errstate(all="ignore"):
            error = np.abs(runs[0] - runs[1])
            off = float((error.max(axis=1) / np.maximum(np.abs(runs[1]).max(axis=1), 1e-300)).max())
        off = off if math.isfinite(off) else 1e30
        fine = np.array([np.interp(np.linspace(0, ends, MOMENTS + 1), moments, v) for v in runs[0]])
        with np.errstate(all="ignore"):
            return self._candidate(data, "a thousand small steps", ends, fine, None, off)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from scipy.integrate import solve_ivp

        ends, exact, begin = data.params.until, data.params.accuracy * 1e-6, time.monotonic()
        exact, most = max(exact, 1e-12), math.inf

        def follow(method: str, share: float, tight: float, small: Any) -> Any:
            data.ends = time.monotonic() + min(seconds * share, most)
            try:
                with np.errstate(all="ignore"):
                    return solve_ivp(data.slope, (0, ends), data.start, method=method, rtol=tight, atol=small, dense_output=True)
            except Late:
                return None
            finally:
                data.ends = math.inf

        first = follow("Radau", 0.2, 1e-4, 1e-7 * np.maximum(1e-3, np.abs(data.start)))
        if first is not None and (first.status != 0 or not np.isfinite(first.y).all()):
            self._stopped(first)
        size = np.abs(first.y).max(axis=1) if first is not None else np.abs(data.start)
        size = np.where(size > 0, size, 1.0)
        # An explicit method crawls through a stiff system. It then gets the time of a few easy runs.
        most = max(2.0, 30 * (time.monotonic() - begin))
        main, stiff = follow("DOP853", 0.25, exact, exact * 1e-3 * size), False
        if main is None or main.status != 0:
            most, stiff = math.inf, True
            main = follow("Radau", 0.3, exact, exact * 1e-3 * size)
        most = math.inf
        other = main and follow("BDF" if stiff else "RK45", 0.25, exact * 10, exact * 1e-2 * size)
        if main is None or other is None:
            raise TooLarge(f"The system changes too often to be followed until {ends:g} in this time. Shorten `until`, allow more time, or accept a larger `accuracy`.")
        for run in (main, other):
            if run.status != 0:
                self._stopped(run)

        def both(last: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
            """The moments, the values and those of the second method. Where the two differ, within the shift."""
            moments = np.linspace(0, last, MOMENTS + 1)
            y, near = main.sol(moments), [other.sol(np.clip(moments + d * SHIFT * last, 0, ends)) for d in (-1, 0, 1)]
            y[:, 0] = data.start
            far = np.abs(y - near[1]) > data.params.accuracy * np.abs(y).max(axis=1, keepdims=True)
            z = np.where(far, np.clip(y, np.min(near, axis=0), np.max(near, axis=0)), near[1])
            z[:, 0] = data.start
            return moments, y, z

        moments, y, z = both(ends)
        size = np.maximum.accumulate(np.abs(y), axis=1)[:, -1:]
        apart = np.abs(y - z) / np.where(size > 0, size, 1.0)
        wrong = np.flatnonzero((apart > data.params.accuracy).any(axis=0))
        last = ends
        if len(wrong):
            # What comes after the two part cannot be known. They drift apart before that, so the answer
            # stops where they still agree a thousand times better than needed.
            last = float(moments[np.flatnonzero((apart > data.params.accuracy * 1e-3).any(axis=0))[0]])
            if last < 0.01 * ends:
                raise Infeasible([f"Two methods disagree by more than {data.params.accuracy:g} from {moments[wrong[0]]:.4g} on, so nothing useful can be said about most of the time asked for. Shorten `until`."])
        moments, y, z = both(last)
        size = np.abs(y).max(axis=1)
        off = np.abs(y - z).max(axis=1)
        c = self._candidate(data, "two methods compared", last, y, (z, main.sol), float((off / np.where(size > 0, size, 1.0)).max()))
        kept = [r["kept"] for r in c.solution["rules"]]
        c.metrics["rules_kept"] = f"{sum(kept)} of {len(kept)}"
        if not all(kept):
            bad = [r for r in c.solution["rules"] if not r["kept"]]
            raise Infeasible([f"{r['quantity']} should {RULES[r['rule']]}, and the equations move it by {r['largest_change']:.4g}, from {r['start']:.6g} at the start. The error of the calculation is far smaller, so look for a wrong sign or a missing term." for r in bad], solution=c.solution)
        return [c]

    @staticmethod
    def _stopped(run: Any) -> None:
        good = run.y[:, np.isfinite(run.y).all(axis=0)]
        raise Infeasible([f"The equations cannot be followed beyond t = {run.t[-1]:.6g}. The values there reach {np.abs(good[:, -1]).max():.3g}. Either something grows without end, which real systems do not, or a formula has no value there."])

    def _candidate(self, data: Data, name: str, last: float, y: np.ndarray, others: Any, error: float) -> Candidate:
        from scipy.optimize import brentq

        moments = np.linspace(0, last, MOMENTS + 1)
        all_ = data.everything(moments, y)
        for q in all_:
            if others and not np.isfinite(all_[q]).all():
                at = moments[int(np.flatnonzero(~np.isfinite(all_[q]))[0])]
                raise NeedsInput(f"The formula for {q} has no value at t = {at:.4g}, such as a division by 0 or the root of a negative number.")
        second = data.everything(moments, others[0]) if others else all_
        # Without rounding, what comes twice as the lowest is told at its first moment.
        ranges = [{"name": n, "start": float(v[0]), "end": float(v[-1]), "lowest": float(v.min()), "lowest_at": float(moments[v.argmin()]), "highest": float(v.max()), "highest_at": float(moments[v.argmax()])} for n, v in all_.items()]
        rules, passed = [], []
        for r in data.lines:
            v, noise = all_[r["quantity"]], float(np.abs(all_[r["quantity"]] - second[r["quantity"]]).max())
            fine = max(data.params.accuracy * float(np.abs(v).max()), 10 * noise)
            if r["rule"]:
                change = float(np.abs(v - v[0]).max()) if r["rule"] == "same" else float((v - np.minimum.accumulate(v)).max()) if r["rule"] == "falls" else float((np.maximum.accumulate(v) - v).max())
                rules.append({"quantity": r["quantity"], "rule": r["rule"], "start": float(v[0]), "largest_change": change, "allowed": fine, "kept": change <= fine})
            for side in ("least", "most"):
                if r[side] is None:
                    continue
                beyond = np.flatnonzero(v < r[side] if side == "least" else v > r[side])
                when = None
                if len(beyond):
                    i = int(beyond[0])
                    gap = lambda t: float(data.everything(np.array([t]), others[1](np.array([t])))[r["quantity"]][0]) - r[side]  # noqa: B023, E731
                    when = float(moments[i])
                    if i and others and gap(moments[i - 1]) * gap(moments[i]) < 0:
                        when = float(brentq(gap, moments[i - 1], moments[i], xtol=1e-13 * last))
                passed.append({"quantity": r["quantity"], "side": side, "value": r[side], "passed_at": when})
        curve = [{"t": float(moments[i]), **{n: float(v[i]) for n, v in all_.items()}} for i in range(0, MOMENTS + 1, EVERY)]
        off = [{"state": n, "error": float(np.abs(a - b).max())} for n, a, b in zip(data.names, y, others[0])] if others else []
        solution = {"curve": curve, "ranges": ranges, "rules": rules, "passed": passed, "errors": off, "totals": {"until": last, "asked": data.params.until}}
        metrics = {"largest_error": float(f"{error:.3g}"), "trusted_until": float(f"{last:.6g}")}
        return Candidate(name=name, solution=solution, metrics=metrics, score=error)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, findings = best.solution, best.metrics, []
        unit = {r[k]: f" {r['unit']}" if r["unit"] else "" for rows, k in ((data.states, "state"), (data.lines, "quantity")) for r in rows}
        # What is smaller than the error of the calculation is shown as 0.
        noise = {r["name"]: 1e-6 * max(abs(r["lowest"]), abs(r["highest"])) for r in s["ranges"]}
        show = lambda r, key, digits: f"{r[key] if abs(r[key]) > noise[r['name']] else 0:.{digits}g}"  # noqa: E731
        for p in s["passed"]:
            word = "below" if p["side"] == "least" else "above"
            findings.append(Finding(status="estimate", text=f"{p['quantity']} goes {word} {p['value']:g}{unit[p['quantity']]} at t = {p['passed_at']:.5g}." if p["passed_at"] is not None else f"{p['quantity']} never goes {word} {p['value']:g}{unit[p['quantity']]}."))
        for r in s["rules"]:
            findings.append(Finding(status="verified", text=f"{r['quantity']} should {RULES[r['rule']]}, and it does. It moves by {r['largest_change']:.2g} at most the wrong way." if r["rule"] != "same" else f"{r['quantity']} should stay the same, and it does, but for {r['largest_change']:.2g} in {abs(r['start']):.4g}."))
        if not s["rules"]:
            findings.append(Finding(status="uncertain", text="Nothing was named that must be conserved, so a wrong sign in the equations would not show. Add a quantity with the rule same."))
        findings.append(Finding(status="estimate", text=f"Two different methods agree to {m['largest_error']:.1g} of the largest value of each state." + (f" A thousand simple steps would be off by {baseline.metrics['largest_error']:.1g}." if baseline.score < 1e29 else " A thousand simple steps would fail.")))
        if s["totals"]["until"] < data.params.until:
            findings.append(Finding(status="uncertain", text=f"The answer ends at t = {s['totals']['until']:.4g}, before the {data.params.until:g} asked for. After that the smallest error decides what happens, so nobody can say."))
        for r in [r for r in s["ranges"] if r["name"] in data.names][:4]:
            findings.append(Finding(status="estimate", text=f"{r['name']} runs between {show(r, 'lowest', 4)} (t = {r['lowest_at']:.4g}) and {show(r, 'highest', 4)}{unit[r['name']]} (t = {r['highest_at']:.4g})."))
        findings.append(Finding(status="assumption", text="The equations, constants and starting values are right."))
        last = ", ".join(f"{r['name']} {show(r, 'end', 5)}{unit[r['name']]}" for r in s["ranges"][:6] if r["name"] in data.names)
        return f"At t = {s['totals']['until']:.5g}: {last}.", findings
