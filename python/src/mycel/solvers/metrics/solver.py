from __future__ import annotations

import datetime as dt
from statistics import median
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import anomalies, tables

from .check import check

MAX_ROWS, MAX_DAYS, RECENT, SURE = 500_000, 1100, 28, 2.58


def _way(raw: str) -> str:
    if raw.strip().lower() not in ("up", "down"):
        raise ValueError("is up or down")
    return raw.strip().lower()


class Params(Strict):
    change_percent: float = Field(15, ge=1, le=1000, description="How far a day has to be from what is usual, in percent of the usual value")
    days_ahead: int = Field(30, ge=1, le=180, description="How far ahead a limit that will be broken is reported")


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params = params
        rows = tables.read(problem.datasets["readings"], {"date": tables.date, "metric": tables.text, "value": tables.number}, {"group": tables.text})
        if len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(rows):,} rows, and this solver takes {MAX_ROWS:,}.")
        seen: dict[tuple[str, str], dict[dt.date, float]] = {}
        for r in rows:
            days = seen.setdefault((r["metric"], r["group"] or ""), {})
            if r["date"] in days:
                raise NeedsInput(f"readings line {r.line}: {r['metric']} has two values on {r['date']}. Add them up, or keep them apart with group.")
            days[r["date"]] = r["value"]
        self.goals = {}
        if path := problem.datasets.get("goals"):
            self.goals = {r["metric"]: r for r in tables.read(path, {"metric": tables.text}, {"good": _way, "low": tables.number, "high": tables.number, "worth": tables.number})}
            if unknown := set(self.goals) - {m for m, _ in seen}:
                raise NeedsInput(f"goals names {', '.join(sorted(unknown))}, which readings does not have.")
        self.series: dict[tuple[str, str], tuple[dt.date, list[float]]] = {}
        self.gaps = []
        self.short = []
        for key, days in sorted(seen.items()):
            start, last = min(days), max(days)
            length = (last - start).days + 1
            if length > MAX_DAYS:
                raise TooLarge(f"{key[0]} covers {length:,} days, and this solver takes {MAX_DAYS:,}.")
            if length <= anomalies.USUAL:
                self.short.append(" ".join(key).strip())
                continue
            if len(days) < 0.6 * length:
                raise NeedsInput(f"{key[0]} has values on {len(days)} of {length} days. This solver takes one value a day.")
            line: list[float] = []
            for i in range(length):
                day = start + dt.timedelta(i)
                if day not in days:
                    # Stands in for the missing day, so that it is no change in itself.
                    days[day] = line[i - 7] if i >= 7 else line[-1]
                    if self.gaps and self.gaps[-1]["metric"] == key[0] and self.gaps[-1]["group"] == key[1] and self.gaps[-1]["last"] == str(day - dt.timedelta(1)):
                        self.gaps[-1].update(last=str(day), days=self.gaps[-1]["days"] + 1)
                    else:
                        self.gaps.append({"metric": key[0], "group": key[1], "first": str(day), "last": str(day), "days": 1})
                line.append(days[day])
            self.series[key] = start, line
        if not self.series:
            raise NeedsInput(f"No figure covers more than {anomalies.USUAL} days, which it takes to know what is usual.")


def trend(values: list[float]) -> tuple[float, float]:
    """The middle slope of all pairs of days, and how sure its direction is, as a
    normal score (Theil and Sen, Mann and Kendall)."""
    n, up = len(values), 0
    slopes = []
    for i in range(n):
        for j in range(i + 1, n):
            slopes.append((values[j] - values[i]) / (j - i))
            up += (values[j] > values[i]) - (values[j] < values[i])
    spread = (n * (n - 1) * (2 * n + 5) / 18) ** 0.5
    return median(slopes), (up - (up > 0) + (up < 0)) / spread


class MetricWatch(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _sudden(self, data: Data, sure: float) -> list[tuple[tuple[str, str], anomalies.Rise]]:
        out = []
        for key, (_, line) in data.series.items():
            least = max(data.params.change_percent / 100 * abs(median(line)), 1e-9)
            # Where a trend bends, a day can be far from the trend and near to what was usual.
            out += [(key, r) for r in anomalies.shifts(line, least, sure) if abs(self._off(line, r)) > least / 2]
        return out

    def _off(self, line: list[float], r: anomalies.Rise) -> float:
        return sum(line[d] - anomalies.expected(line, r.compared, d) for d in range(r.first, r.last + 1)) / (r.last - r.first + 1)

    def _weekly(self, data: Data) -> list[tuple[tuple[str, str], anomalies.Rise]]:
        out = []
        for key, (_, line) in data.series.items():
            n = len(line)
            before, after = sum(line[n - 14 : n - 7]) / 7, sum(line[n - 7 :]) / 7
            if abs(after - before) > data.params.change_percent / 100 * max(abs(before), 1e-9):
                out.append((key, anomalies.Rise(n - 7, n - 1, list(range(n - 14, n - 7)), False)))
        return out

    def _candidate(self, data: Data, name: str, found: list[tuple[tuple[str, str], anomalies.Rise]]) -> Candidate:
        changes, limits = [], []
        for key, r in found:
            (metric, group), (start, line) = key, data.series[key]
            days, goal = range(r.first, r.last + 1), data.goals.get(metric)
            usual = sum(anomalies.expected(line, r.compared, d) for d in days) / len(days)
            now = sum(line[d] for d in days) / len(days)
            good = goal["good"] if goal else None
            effect = "unknown" if not good else "better" if (now > usual) == (good == "up") else "worse"
            worth = goal["worth"] if goal else None
            extra = (now - usual) * len(days)
            changes.append({
                "metric": metric, "group": group, "direction": "rose" if now > usual else "fell", "effect": effect, "from": str(start + dt.timedelta(r.first)), "to": str(start + dt.timedelta(r.last)), "over": r.over,
                "before": round(usual, 4), "after": round(now, 4), "change": round(now / usual - 1, 4) if usual else None, "change_size": round(abs(now / usual - 1), 4) if usual else 1.0, "extra": round(extra, 4),
                "money": round(abs(extra) * worth, 2) if worth and effect == "worse" else None, "compared_with": [str(start + dt.timedelta(d)) for d in r.compared],
            })
        for (metric, group), (start, line) in data.series.items():
            goal, last = data.goals.get(metric), start + dt.timedelta(len(line) - 1)
            recent = line[-RECENT:]
            for side, limit in (("low", goal["low"]), ("high", goal["high"])) if goal else ():
                if limit is None:
                    continue
                sign = 1 if side == "high" else -1
                row = {"metric": metric, "group": group, "side": side, "limit": limit, "value": line[-1]}
                if sign * (line[-1] - limit) > 0:
                    limits.append({**row, "state": "broken", "day": str(last), "slope": None})
                    continue
                slope, sure = trend(recent)
                # From the middle of the last weeks, so that one odd last day does not decide.
                level = median(v - slope * i for i, v in enumerate(recent)) + slope * (len(recent) - 1)
                if sign * slope > 0 and abs(sure) > SURE and sign * (limit - level) / (sign * slope) <= data.params.days_ahead:
                    ahead = max(1, -int(-(limit - level) // slope)) if limit != level else 1
                    limits.append({**row, "state": "near", "day": str(last + dt.timedelta(ahead)), "slope": round(slope, 6)})
        order = {"worse": 0, "unknown": 1, "better": 2}
        changes.sort(key=lambda c: (c["over"], order[c["effect"]], -(c["money"] or 0), -c["change_size"], c["metric"], c["group"], c["from"]))
        broken = sum(x["state"] == "broken" for x in limits)
        shown = list(dict.fromkeys((c["metric"], c["group"]) for c in changes))[:6]
        chart = [{"metric": m, "group": g, "start": str(data.series[m, g][0]), "values": data.series[m, g][1]} for m, g in shown]
        metrics = {"changes": len(changes), "worse": sum(c["effect"] == "worse" and not c["over"] for c in changes), "limits_broken": broken, "limits_near": len(limits) - broken, "figures": len(data.series)}
        return Candidate(name=name, solution={"changes": changes, "limits": limits, "gaps": data.gaps, "too_short": data.short, "chart": chart}, metrics=metrics)

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "the last week against the one before", self._weekly(data))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        # Where the check knows of a change that this left out, it looks again and asks for less proof.
        return [self._candidate(data, "days together against the weeks before them", self._sudden(data, 5 - 1.5 * attempt))] if attempt < 2 else []

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, findings = best.solution, []
        called = lambda r: f"{r['metric']} {r['group']}".strip()  # noqa: E731
        for c in s["changes"][:8]:
            until = f"since {c['from']}" if not c["over"] else f"from {c['from']} to {c['to']}"
            money = f" That is worth {c['money']:,.2f} so far." if c["money"] else ""
            findings.append(Finding(status="verified", text=f"{called(c)} {c['direction']} from {c['before']:,.4g} to {c['after']:,.4g} a day {until}.{money}"))
        for x in s["limits"]:
            broken = x["state"] == "broken"
            findings.append(Finding(status="verified" if broken else "estimate", text=f"{called(x)} is at {x['value']:,.4g}, {'past' if broken else 'and would pass'} its limit of {x['limit']:,.4g}{'' if broken else ' about ' + x['day'] + ' if the last weeks go on'}."))
        if s["gaps"]:
            findings.append(Finding(status="verified", text=f"{sum(g['days'] for g in s['gaps'])} days have no value. The value of a week before stands in for them."))
        if s["too_short"]:
            findings.append(Finding(status="uncertain", text=f"Too short to judge: {', '.join(s['too_short'][:10])}."))
        findings.append(Finding(status="uncertain", text="This shows when a figure changed. What caused it is for somebody to find out."))
        lasting = [c for c in s["changes"] if not c["over"]]
        m = best.metrics
        head = f"{len(lasting)} of {m['figures']} figures changed suddenly and have stayed there" if lasting else f"None of the {m['figures']} figures changed suddenly and stayed there"
        return f"{head}. {m['limits_broken']} {'limit is' if m['limits_broken'] == 1 else 'limits are'} broken and {m['limits_near']} will be soon if nothing changes.", findings
