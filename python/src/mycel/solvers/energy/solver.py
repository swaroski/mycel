from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, finance, forecasting, tables

from . import model
from .check import check

MAX_READINGS, MAX_MEASURES = 200_000, 16
DAYS = {"": range(7), "all": range(7), "weekdays": range(5), "weekends": range(5, 7)}
YEAR = 365


class Params(Strict):
    grams_co2_per_kwh: float | None = Field(None, ge=0, le=2000, description="What a kWh emits, from your supplier or grid operator, to add emissions")
    forecast_days: int = Field(14, ge=0, le=60, description="How many days ahead to forecast the use")
    interest_percent: float = Field(0.0, ge=0, le=50, description="What borrowing the money for a measure costs a year, or what it would earn elsewhere")


def moment(raw: str) -> dt.datetime:
    try:
        at = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{raw!r} is not a time like 2025-03-31 14:00") from None
    return at.replace(tzinfo=None)


def clock(raw: str) -> int:
    return 24 * 60 if raw in ("24:00", "24") else tables.clock(raw)


def days(raw: str) -> range:
    if raw.lower() not in DAYS:
        raise ValueError(f"{raw!r} is not all, weekdays or weekends")
    return DAYS[raw.lower()]


def share(raw: str) -> float:
    value = tables.positive(raw.rstrip("% "))
    if not 0 < value <= 100:
        raise ValueError(f"{raw!r} is not a percentage between 0 and 100")
    return value / 100


@dataclass
class Window:
    days: range
    first: int
    end: int

    @staticmethod
    def of(row: Any) -> Window:
        return Window(row["days"] or DAYS[""], row["from"] or 0, 24 * 60 if row["to"] is None else row["to"])

    def holds(self, slot: tuple[int, int]) -> bool:
        day, minute = slot
        # 22:00 to 06:00 runs over midnight and belongs to the day each hour falls on.
        inside = self.first <= minute < self.end if self.first < self.end else minute >= self.first or minute < self.end
        return day in self.days and inside


@dataclass
class Measure:
    name: str
    share: float
    cost: float
    years: float
    window: Window
    per_year: float  # the cost spread over its life, with interest


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params = params
        rows = tables.read(problem.datasets["readings"], {"timestamp": moment, "kwh": tables.positive}, {"temperature": tables.number})
        if len(rows) > MAX_READINGS:
            raise TooLarge(f"There are {len(rows):,} readings, and this solver takes {MAX_READINGS:,}.")
        rows.sort(key=lambda r: r["timestamp"])
        steps = Counter(b["timestamp"] - a["timestamp"] for a, b in zip(rows, rows[1:]))
        self.step = steps.most_common(1)[0][0] if steps else dt.timedelta(0)
        if not dt.timedelta(minutes=1) <= self.step <= model.HOUR:
            raise NeedsInput("The readings must be an hour or less apart, and each at its own time.")
        if any(gap < self.step for gap in steps if gap) or steps[dt.timedelta(0)] > 0.001 * len(rows) + 60:
            raise NeedsInput(f"Most readings are {self.step} apart, and some are closer together or repeated. Give one meter with even steps.")
        self.readings = [(r["timestamp"], r["kwh"]) for r in rows]
        self.kwh = sum(k for _, k in self.readings)
        # The readings themselves may have gaps, so a year is counted in readings and not in days.
        self.covered = len(rows) * self.step / dt.timedelta(1)
        self.span = (rows[-1]["timestamp"] - rows[0]["timestamp"] + self.step) / dt.timedelta(1)
        if self.covered < 14 or self.kwh <= 0:
            raise NeedsInput("Give at least two weeks of readings that show some use.")
        self.scale = YEAR / self.covered
        self.slots: dict[tuple[int, int], float] = defaultdict(float)
        for at, k in self.readings:
            self.slots[at.weekday(), at.hour * 60 + at.minute] += k

        merged: dict[dt.datetime, list] = {}
        self.odd_weather = 0
        for r in rows:
            t = r["temperature"]
            if t is not None and not -60 <= t <= 60:
                self.odd_weather, t = self.odd_weather + 1, None
            h = merged.setdefault(r["timestamp"].replace(minute=0, second=0, microsecond=0), [0.0, []])
            h[0] += r["kwh"]
            if t is not None:
                h[1].append(t)
        self.hours = [model.Hour(at, k, sum(t) / len(t) if t else None) for at, (k, t) in merged.items()]
        self._tariffs(problem)
        self._measures(problem)

    def _tariffs(self, problem: Problem) -> None:
        self.tariffs: dict[str, dict[tuple[int, int], float]] = {}
        self.standing: dict[str, float] = {}
        rows = tables.read(problem.datasets["tariffs"], {"tariff": tables.text, "price": tables.positive}, {"from": clock, "to": clock, "days": days, "standing_per_day": tables.positive})
        for name in dict.fromkeys(r["tariff"] for r in rows):
            mine = [r for r in rows if r["tariff"] == name]
            prices = {}
            for slot in self.slots:
                fits = [r["price"] for r in mine if Window.of(r).holds(slot)]
                if len(fits) != 1:
                    day = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[slot[0]]
                    raise NeedsInput(f"Tariff {name} has {len(fits) or 'no'} prices for {day} {slot[1] // 60:02d}:{slot[1] % 60:02d}. Every hour needs exactly one.")
                prices[slot] = fits[0]
            fees = {r["standing_per_day"] for r in mine if r["standing_per_day"] is not None}
            if len(fees) > 1:
                raise NeedsInput(f"Tariff {name} has more than one standing_per_day.")
            self.tariffs[name], self.standing[name] = prices, fees.pop() if fees else 0.0
        self.now = next(iter(self.tariffs))

    def _measures(self, problem: Problem) -> None:
        self.measures: list[Measure] = []
        if "measures" in problem.datasets:
            rows = tables.read(problem.datasets["measures"], {"measure": tables.text, "saves_percent": share, "cost": tables.positive, "years": tables.positive}, {"from": clock, "to": clock, "days": days})
            if len(rows) > MAX_MEASURES:
                raise TooLarge(f"There are {len(rows)} measures. Every combination is compared, so this solver takes {MAX_MEASURES}.")
            if len({r["measure"] for r in rows}) != len(rows) or any(r["years"] == 0 for r in rows):
                raise NeedsInput("Every measure needs its own name and a life of more than 0 years.")
            self.measures = [Measure(r["measure"], r["saves_percent"], r["cost"], r["years"], Window.of(r), finance.yearly_cost(r["cost"], r["years"], self.params.interest_percent / 100)) for r in rows]
        limits = constraints.at_most(problem)
        self.budget, self.payback = limits.get("budget"), limits.get("payback_years")

    def yearly(self, tariff: str, chosen: tuple[int, ...] = ()) -> float:
        """What a year costs, with overlapping measures acting on what the others leave."""
        total = 0.0
        for slot, k in self.slots.items():
            for i in chosen:
                if self.measures[i].window.holds(slot):
                    k *= 1 - self.measures[i].share
            total += k * self.tariffs[tariff][slot]
        return total * self.scale + self.standing[tariff] * YEAR


class EnergySaver(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, tariff: str, chosen: tuple[int, ...]) -> Candidate:
        now, cost = data.yearly(data.now), data.yearly(tariff, chosen)
        upfront = sum(data.measures[i].cost for i in chosen)
        per_year = sum(data.measures[i].per_year for i in chosen)
        left = sum(k * _left(data, slot, chosen) for slot, k in data.slots.items()) * data.scale
        rows = []
        for i, m in enumerate(data.measures):
            alone = data.yearly(tariff) - data.yearly(tariff, (i,))
            rows.append({"measure": m.name, "chosen": i in chosen, "cost": m.cost, "saves_alone_per_year": round(alone, 2), "payback_years": None if (back := finance.payback_years(m.cost, alone)) is None else round(back, 2)})
        solution: dict[str, Any] = {
            "tariff": tariff, "measures": [data.measures[i].name for i in chosen],
            "tariffs": [{"tariff": t, "yearly_cost": round(data.yearly(t), 2)} for t in data.tariffs], "options": rows,
            "totals": {"yearly_cost_now": round(now, 2), "yearly_cost": round(cost, 2), "yearly_saving": round(now - cost, 2), "upfront_cost": round(upfront, 2), "yearly_kwh_now": round(data.kwh * data.scale, 1), "yearly_kwh": round(left, 1)},
        }
        t = solution["totals"]
        metrics = {k: t[k] for k in ("yearly_cost", "yearly_saving", "upfront_cost", "yearly_kwh")} | {"net_yearly_saving": round(now - cost - per_year, 2)}
        if data.params.grams_co2_per_kwh is not None:
            metrics["yearly_kg_co2"] = round(left * data.params.grams_co2_per_kwh / 1000, 1)
        return Candidate(name=name, solution=solution, metrics=metrics, score=cost + per_year)

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "carry on as now", data.now, ())

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        out = []
        for name, free in (("tariff and measures", False), ("change tariff only", True)):
            best = min((self._best(data, t, free) for t in data.tariffs), key=lambda b: b[0])
            out.append(self._candidate(data, name, best[1], best[2]))
        if out[0].solution["measures"] == []:
            out.pop(0)
        self._look(data, out)
        return out

    def _best(self, data: Data, tariff: str, free: bool) -> tuple[float, str, tuple[int, ...]]:
        """Tries every combination. Hours in which the same measures work are taken together."""
        groups: dict[tuple[bool, ...], float] = defaultdict(float)
        for slot, k in data.slots.items():
            groups[tuple(m.window.holds(slot) for m in data.measures)] += k * data.tariffs[tariff][slot] * data.scale
        fixed = data.standing[tariff] * YEAR
        usable = []
        for i, m in enumerate(data.measures):
            alone = sum(money * m.share for works, money in groups.items() if works[i])
            # Overlap only lowers what a measure saves, so one that does not pay alone never does.
            if not free and alone > m.per_year and (data.payback is None or m.cost <= data.payback * alone):
                usable.append(i)
        best = (sum(groups.values()) + fixed, tariff, ())

        def walk(k: int, chosen: tuple[int, ...], left: dict, spent: float, per_year: float) -> None:
            nonlocal best
            if k == len(usable):
                total = sum(left.values()) + fixed + per_year
                if total < best[0] - 1e-9:
                    best = (total, tariff, chosen)
                return
            i = usable[k]
            m = data.measures[i]
            if data.budget is None or spent + m.cost <= data.budget + 1e-9:
                walk(k + 1, (*chosen, i), {w: v * (1 - m.share) if w[i] else v for w, v in left.items()}, spent + m.cost, per_year + m.per_year)
            walk(k + 1, chosen, left, spent, per_year)

        walk(0, (), dict(groups), 0.0, 0.0)
        return best

    def _look(self, data: Data, out: list[Candidate]) -> None:
        """What the readings say about the building, whatever is decided."""
        with_weather = sum(h.celsius is not None for h in data.hours) >= 0.8 * len(data.hours)
        errors = {w: model.error(data.hours, w) for w in ([True, False] if with_weather else [False])}
        known = {w: e for w, e in errors.items() if e is not None}
        weather = min(known, key=known.__getitem__) if known else False
        normal = model.Normal(data.hours, weather)
        events = model.unusual(data.hours, normal) if known else []
        price = data.tariffs[data.now]
        average = sum(k * price[s] for s, k in data.slots.items()) / data.kwh
        lowest = sorted(h.kwh for h in data.hours)[len(data.hours) // 20]
        stretches = [{"from": e.first.isoformat(" ", "minutes"), "to": e.last.isoformat(" ", "minutes"), "kwh": round(e.kwh, 2), "normally": round(e.expected, 2), "extra_cost": round((e.kwh - e.expected) * average, 2)} for e in events]
        week = [{"day": d, "hour": h, "kwh": round(sum(v) / len(v), 3)} for d in range(7) for h in range(24) if (v := [x.kwh for x in data.hours if x.slot == d * 24 + h])]
        ahead = self._forecast(data) if data.params.forecast_days else None
        for c in out:
            c.solution |= {"unusual": stretches, "typical_week": week, "forecast": ahead}
            c.metrics |= {
                "pattern_error": round(known[weather], 4) if known else None, "weather_helps": weather, "unusual_stretches": len(events),
                "unusual_kwh": round(sum(e.kwh - e.expected for e in events), 1), "always_on_share": round(min(1.0, lowest * len(data.hours) / data.kwh), 4),
            }

    def _forecast(self, data: Data) -> dict[str, Any] | None:
        """The use of the next days, and what it costs on the present tariff."""
        ahead = forecasting.hourly({h.at: h.kwh for h in data.hours}, data.params.forecast_days)
        if not ahead:
            return None
        prices = defaultdict(list)
        for (day, minute), p in data.tariffs[data.now].items():
            prices[day, minute // 60].append(p)
        average = sum(k * data.tariffs[data.now][s] for s, k in data.slots.items()) / data.kwh
        cost = [k * (sum(p) / len(p) if (p := prices.get((at.weekday(), at.hour))) else average) for at, k in ahead.values]
        rows = []
        for n in range(0, len(ahead.values), 24):
            kwh = sum(k for _, k in ahead.values[n : n + 24])
            rows.append({"from": ahead.values[n][0].isoformat(" ", "minutes"), "kwh": round(kwh, 2), "low": round(kwh * ahead.low, 2), "high": round(kwh * ahead.high, 2), "cost": round(sum(cost[n : n + 24]) + data.standing[data.now], 2)})
        off, used = sum(abs(p - r) for _, p, r in ahead.tested), sum(r for _, _, r in ahead.tested)
        return {
            "method": ahead.method, "kwh": round(sum(r["kwh"] for r in rows), 2), "cost": round(sum(r["cost"] for r in rows), 2), "error": round(off / used, 4) if used else None,
            "days": rows, "tested": [{"from": at.isoformat(" ", "minutes"), "forecast": round(p, 2), "used": round(r, 2)} for at, p, r in ahead.tested],
        }

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s, t = best.metrics, best.solution, best.solution["totals"]
        findings = [Finding(status="verified", text=f"The meter shows {data.kwh:,.0f} kWh over {data.covered:,.0f} days of readings.")]
        if data.covered < 350:
            findings.append(Finding(status="uncertain", text=f"Yearly figures are scaled up from {data.covered:,.0f} days, so they miss what other seasons do."))
        if data.span - data.covered >= 1:
            findings.append(Finding(status="uncertain", text=f"{data.span - data.covered:,.0f} days of readings are missing between the first and the last. They are assumed to be like the rest."))
        if data.odd_weather:
            findings.append(Finding(status="verified", text=f"{data.odd_weather:,} temperatures cannot be real and were left out."))
        if s["tariff"] != data.now:
            findings.append(Finding(status="verified", text=f"The same use costs {data.yearly(s['tariff']):,.2f} a year on {s['tariff']}, and {data.yearly(data.now):,.2f} on {data.now}."))
        else:
            findings.append(Finding(status="verified", text=f"No other tariff is cheaper than {data.now} for this use."))
        if data.measures:
            findings.append(Finding(status="assumption", text="Each measure saves the percentage given for it. Those percentages were not checked."))
            if not s["measures"]:
                findings.append(Finding(status="verified", text="No measure earns back its cost within its life and the limits."))
        findings.append(Finding(status="estimate", text=f"The use that never stops is {m['always_on_share']:.0%} of the total, about {m['always_on_share'] * data.yearly(data.now):,.0f} a year."))
        if m["pattern_error"] is None:
            findings.append(Finding(status="uncertain", text="Eight weeks of readings are needed to tell unusual hours from normal ones."))
        else:
            findings.append(Finding(status="estimate", text=f"What is normal for an hour was predicted with an error of {m['pattern_error']:.0%} of average use on weeks left out" + (", using the temperature." if m["weather_helps"] else ".")))
            if s["unusual"]:
                e = s["unusual"][0]
                findings.append(Finding(status="uncertain", text=f"In {m['unusual_stretches']} stretches the building used more than normal, {m['unusual_kwh']:,.0f} kWh in all. The largest began on {e['from']} and used {e['kwh']:,.0f} kWh where {e['normally']:,.0f} is normal."))
        if f := s["forecast"]:
            findings.append(Finding(status="estimate", text=f"The next {len(f['days'])} days should use {f['kwh']:,.0f} kWh and cost {f['cost']:,.2f} on {data.now}. The same rule was {f['error']:.0%} off a day over the last {len(f['tested'])} days, which it had not seen." if f["error"] is not None else f"The next {len(f['days'])} days should use {f['kwh']:,.0f} kWh."))
        elif data.params.forecast_days:
            findings.append(Finding(status="uncertain", text=f"There are too few readings to forecast {data.params.forecast_days} days and to test the forecast."))
        what = " and ".join([f"move to {s['tariff']}"] * (s["tariff"] != data.now) + [f"do {', '.join(s['measures'])}"] * bool(s["measures"]))
        if not what:
            return f"Nothing on offer beats the present {t['yearly_cost_now']:,.2f} a year.", findings
        after = f" for {t['upfront_cost']:,.2f} up front" if t["upfront_cost"] else ""
        return f"{what[0].upper()}{what[1:]}: a year then costs {t['yearly_cost']:,.2f}, down from {t['yearly_cost_now']:,.2f},{after or ' with nothing to pay up front'}.", findings


def _left(data: Data, slot: tuple[int, int], chosen: tuple[int, ...]) -> float:
    left = 1.0
    for i in chosen:
        if data.measures[i].window.holds(slot):
            left *= 1 - data.measures[i].share
    return left
