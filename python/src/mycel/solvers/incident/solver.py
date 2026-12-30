from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from . import model
from .check import check

MAX_ROWS, SHOWN, POINTS = 1_000_000, 10, 80
GREW = 1.5  # an operation this many times slower than before is said to be slower


class Params(Strict):
    started: str = Field("", description="When the incident began, in the same form as the files. Left out, it is looked for in the measurements")


def moment(raw: str) -> float:
    """Unix seconds. A date without a zone is taken as UTC, the same for every file."""
    try:
        return float(raw)
    except ValueError:
        pass
    try:
        at = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{raw!r} is not a time like 2025-03-31 14:00:05 or Unix seconds") from None
    return (at if at.tzinfo else at.replace(tzinfo=dt.timezone.utc)).timestamp()


def failure(raw: str) -> bool:
    """HTTP and gRPC codes, or words. Nothing at all means that no failure was noted."""
    word = raw.lower().removeprefix("status_code_")
    if word in ("", "ok", "unset", "success"):
        return False
    if word in ("error", "failed", "failure"):
        return True
    try:
        code = int(float(word))
    except (ValueError, OverflowError):
        raise ValueError(f"{raw!r} is not a status like 200, 503, OK or ERROR") from None
    return code != 0 and not 100 <= code < 400


def length(raw: str) -> float:
    value = tables.number(raw)
    if not 0 <= value < 1e12:
        raise ValueError(f"{raw!r} is not a duration in milliseconds")
    return value


def readable(seconds: float) -> str:
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat(" ", "seconds").removesuffix("+00:00")


class Data:
    def __init__(self, problem: Problem, params: Params):
        rows = tables.read(problem.datasets["metrics"], {"time": moment, "service": tables.text, "metric": tables.text, "value": tables.number})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} measurements, and this solver takes {MAX_ROWS:,}. Send a shorter period or one value a minute.")
        series: dict[tuple[str, str], list[tuple[float, float]]] = {}
        for r in rows:
            series.setdefault((r["service"], r["metric"]), []).append((r["time"], r["value"]))
        self.signals = []
        for (service, metric), points in series.items():
            points.sort()
            self.signals.append(model.Signal(service, metric, [t for t, _ in points], [v for _, v in points]))
        self.rows = len(rows)
        self.log: list[tuple[float, str, str]] = []
        if "logs" in problem.datasets:
            self.log = [(r["time"], r["service"], r["message"]) for r in tables.read(problem.datasets["logs"], {"time": moment, "service": tables.text, "message": tables.text})]
        self.calls: list[tuple[str, str]] = []
        if "calls" in problem.datasets:
            self.calls = [(r["caller"], r["callee"]) for r in tables.read(problem.datasets["calls"], {"caller": tables.text, "callee": tables.text})]
            names = {s.service for s in self.signals} | {s for _, s, _ in self.log}
            if not names & {n for pair in self.calls for n in pair}:
                raise NeedsInput("No name in calls is a service in metrics or logs. Use the same names in every file.")
        self.traces: list[dict[str, Any]] = []
        if "traces" in problem.datasets:
            self.traces = [r.values for r in tables.read(problem.datasets["traces"], {"time": moment, "service": tables.text, "operation": tables.text, "span": tables.text}, {"parent": tables.text, "status": failure, "duration": length})]
            if len(self.traces) > MAX_ROWS:
                raise TooLarge(f"There are {len(self.traces):,} spans, and this solver takes {MAX_ROWS:,}. Send a shorter period.")
            if not {s.service for s in self.signals} & {t["service"] for t in self.traces}:
                raise NeedsInput("No service in traces is one in metrics. Use the same names in every file.")
        self.given = bool(params.started)
        try:
            start = moment(params.started) if self.given else model.begin(self.signals)
        except ValueError as e:
            raise NeedsInput(f"started: {e}.") from None
        if start is None:
            raise NeedsInput("No moment divides these measurements into a before and an after. Give `started`, or send a period with quiet time in it.")
        self.start = start
        self.moved = [m for s in self.signals if (m := model.move(s, start))]
        if not self.moved:
            raise NeedsInput(f"No signal has {model.FEWEST} measurements before {readable(start)} and {model.FEWEST} after it.")
        self.lines = model.lines(self.log, start)
        self.failing = self.failures(start)
        timed = [(t["time"], t["service"], t["operation"], t["span"], t["parent"] or "", t["duration"]) for t in self.traces if t["duration"] is not None]
        self.whole_seconds = bool(timed) and all(t[0] == int(t[0]) for t in timed)
        self.steps = model.slowest(timed, start, SHOWN)

    def failures(self, start: float) -> list[model.Failing]:
        spans = [model.Span(t["time"] >= start, t["service"], t["operation"], t["span"], t["parent"] or "", bool(t["status"])) for t in self.traces]
        return model.failing(spans, {s.service for s in self.signals} | {s for _, s, _ in self.log} | {s.service for s in spans})


class IncidentFinder(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, suspects: list[model.Suspect]) -> Candidate:
        rows, where = [], model.places(data.log, data.start)
        for s in suspects[:SHOWN]:
            crash = s.crash and {"text": s.crash.text, "before": s.crash.before, "after": s.crash.after}
            rows.append({
                "service": s.service, "score": round(s.score, 4), "crash": crash, "failing": vars(s.failing) if s.failing else None, "code": [vars(p) for p in where.get(s.service, [])],
                "signals": [{"metric": m.signal.metric, "before": m.before, "after": m.after, "usual_range": m.spread, "times_usual": round(m.times_spread, 2)} for m in s.moves[:4]],
            })
        lead = suspects[0].score - suspects[1].score if len(suspects) > 1 else suspects[0].score
        new = sorted((x for x in data.lines if x.before == 0 and x.after >= 2), key=lambda x: (x.weight == 0, -x.after))
        solution = {
            "started": data.start, "started_at": readable(data.start), "suspects": rows, "services": len(suspects),
            "slow_steps": [vars(s) for s in data.steps], "new_lines": [{"service": x.service, "text": x.text, "count": x.after} for x in new[:SHOWN]], "chart": self._chart(suspects[0], data.start),
        }
        return Candidate(name=name, solution=solution, metrics={"suspects": len(suspects), "lead": round(lead, 3), "start_given": data.given, "measurements": data.rows, "log_lines": len(data.log), "spans": len(data.traces)})

    def _chart(self, s: model.Suspect, start: float) -> dict[str, Any] | None:
        """The first suspect's leading signal, thinned to what a page can show."""
        if not s.moves:
            return None
        signal = s.moves[0].signal
        first, width = signal.times[0], (signal.times[-1] - signal.times[0]) / POINTS or 1.0
        boxes: dict[int, list[float]] = {}
        for t, v in zip(signal.times, signal.values):
            boxes.setdefault(min(POINTS - 1, int((t - first) / width)), []).append(v)
        return {"service": s.service, "metric": signal.metric, "points": [{"minute": round((first + (i + 0.5) * width - start) / 60, 2), "value": model.median(v)} for i, v in sorted(boxes.items())]}

    def baseline(self, data: Data) -> Candidate:
        """The usual look at a dashboard: whichever single signal is furthest off."""
        peaks: dict[str, model.Suspect] = {}
        for m in data.moved:
            cut = model.bisect_left(m.signal.times, data.start)
            peak = max(abs(v - m.before) for v in m.signal.values[cut:]) / m.spread
            s = peaks.setdefault(m.signal.service, model.Suspect(m.signal.service))
            s.score = max(s.score, peak)
            s.moves.append(m)
        return self._candidate(data, "the signal with the highest peak", sorted(peaks.values(), key=lambda s: (-s.score, s.service)))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "all signals together", model.rank(data.signals, data.lines, data.calls, data.start, data.failing))]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, findings = best.solution, []
        first = s["suspects"][0]
        when = s["started_at"]
        if not data.given:
            findings.append(Finding(status="estimate", text=f"The incident began around {when}. That is the moment that best divides the measurements, and it may be off by a few minutes."))
        for x in first["signals"][:2]:
            if x["times_usual"] >= 1:
                findings.append(Finding(status="verified", text=f"{x['metric']} of {first['service']} went from {x['before']:.4g} to {x['after']:.4g}, which is {x['times_usual']:.3g} times its usual range."))
        if first["crash"]:
            c = first["crash"]
            findings.append(Finding(status="verified", text=f"The log of {first['service']} has {c['after']} crash lines of one kind since then, and {c['before']} before."))
        if first["code"]:
            p = first["code"][0]
            findings.append(Finding(status="verified", text=f"{p['after']} of its stack traces since then end in {p['file']} line {p['line']}{', in ' + p['name'] if p['name'] else ''}. Start reading there. Once a test shows the fault, code-repair can look for a fix or test yours."))
        if f := first["failing"]:
            findings.append(Finding(status="verified", text=f"{f['after']:,} of {f['after_of']:,} calls that {f['caller']} recorded as {f['operation']} failed since then, and {f['before']:,} of {f['before_of']:,} did before."))
            if f["answers"] != f["caller"]:
                findings.append(Finding(status="assumption", text=f"{f['answers']} answers those calls. The traces do not rule out that {f['caller']} asks wrongly."))
        if s["slow_steps"]:
            slow = s["slow_steps"][0]
            findings.append(Finding(status="verified", text=f"{slow['operation']} of {slow['service']} takes the most time of its own since then: {slow['own_ms_after']:,.4g} ms a call, and {slow['share']:.0%} of the time of all steps."))
            grew = [x for x in s["slow_steps"] if x["own_ms_before"] and x["own_ms_after"] > GREW * x["own_ms_before"]]
            if grew:
                worst = max(grew, key=lambda x: (x["own_ms_after"] - x["own_ms_before"]) * x["calls_after"])
                findings.append(Finding(status="verified", text=f"{worst['operation']} of {worst['service']} became slower: {worst['own_ms_before']:,.4g} ms of its own a call before, and {worst['own_ms_after']:,.4g} ms since."))
            if data.whole_seconds:
                findings.append(Finding(status="assumption", text="The times of the traces are whole seconds, so calls that ran side by side are taken as made one after the other."))
        if len(s["suspects"]) > 1:
            second = s["suspects"][1]
            close = best.metrics["lead"] < 0.1 * max(first["score"], 1e-9)
            findings.append(Finding(status="uncertain", text=f"{second['service']} is next. " + ("It is so close that both deserve a look." if close else "Its signals changed less.")))
        findings.append(Finding(status="uncertain", text=f"The cause is probably in {first['service']}. This follows from what changed, so confirm it before you act."))
        if data.calls:
            findings.append(Finding(status="assumption", text="The list of calls is complete and right."))
        if not first["signals"] or first["signals"][0]["times_usual"] < 1 and not first["crash"] and not first["failing"]:
            return f"Nothing stands out after {when}. {first['service']} changed most, and stayed within its usual range.", findings
        return f"Look at {first['service']} first: it changed most when the incident began, at {when}.", findings
