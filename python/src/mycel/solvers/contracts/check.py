"""Judges the calendar from the files. It imports nothing from the solver, and counts months by walking the calendar."""

from __future__ import annotations

import csv
import datetime as dt
from decimal import Decimal
from typing import Any

from mycel.core import Check, Problem

_DAY = dt.timedelta(1)


def _rows(path: str | None) -> list[dict[str, str]]:
    if not path:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _money(raw: str) -> Decimal:
    raw = raw.replace(",", "").strip("$£€ ")
    return -Decimal(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else Decimal(raw)


def _later(day: dt.date, months: int) -> dt.date:
    first = day.replace(day=1)
    for _ in range(months):
        first = (first + 31 * _DAY).replace(day=1)
    # The last day that is still in that month and not past the day of the month asked for.
    return max(d for d in (first + n * _DAY for n in range(31)) if d.month == first.month and d.day <= day.day)


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def _held(name: str, told: list[dict[str, Any]], true: dict[Any, dict[str, Any]], key: Any) -> list[str]:
    """What differs between the rows of an answer and the true ones."""
    got = {key(r): r for r in told}
    wrong = [f"{k if isinstance(k, str) else ' and '.join(k)} is {'left out of' if k in true else 'wrongly in'} {name}" for k in sorted(set(got) ^ set(true), key=str)]
    if len(got) != len(told):
        wrong.append(f"{name} lists one twice")
    for k in set(got) & set(true):
        for column, value in true[k].items():
            have = got[k].get(column)
            same = abs(float(have) - float(value)) < 0.006 if isinstance(value, Decimal) and have is not None else have == value
            if not same:
                wrong.append(f"{column} of {k} should be {value}")
    return wrong


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    on = dt.date.fromisoformat(solution["on"])
    checks = [_check("day", [] if (params["today"] == str(on) if params["today"] else abs((dt.date.today() - on).days) <= 1) else [f"{on} is not the day asked for"], f"seen from {on}", "constraint")]
    ahead = on + params["days_ahead"] * _DAY
    rows = _rows(problem.datasets["contracts"])
    lists: dict[str, dict[Any, dict[str, Any]]] = {k: {} for k in ("notice", "missed", "ending", "paid_after", "doubled", "no_document")}
    ended, running = {}, []
    for c in rows:
        name, first, step = c["contract"], dt.date.fromisoformat(c["end"][:10]), int(float(c.get("renews_months") or 0))
        value = _money(c["value"]) if c.get("value") else None
        # How many terms have gone by, from the months between the two dates.
        terms = 0
        if step and first < on:
            terms = max(0, ((on.year - first.year) * 12 + on.month - first.month) // step - 1)
            while _later(first, terms * step) < on:
                terms += 1
        end = _later(first, terms * step)
        if end < on:
            ended[name] = end
            continue
        if not c.get("start") or dt.date.fromisoformat(c["start"][:10]) <= on:
            running.append(c)
        if step:
            notice = int(float(c["notice_days"]))
            by, until = end - notice * _DAY, _later(first, (terms + 1) * step)
            row = {"party": c["party"], "notice_by": str(by), "renews_on": str(end), "renews_until": str(until), "cost": value * step / 12 if value is not None else None}
            if by < on:
                lists["missed"][name] = {**row, "next_notice_by": str(until - notice * _DAY)}
            elif by <= ahead:
                lists["notice"][name] = {**row, "days_left": (by - on).days}
        elif end <= ahead:
            lists["ending"][name] = {"party": c["party"], "ends": str(end), "days_left": (end - on).days, "value": value}
    one = lambda r: r["contract"]  # noqa: E731
    wrong = [w for k in ("notice", "missed", "ending") for w in _held(k, solution[k], lists[k], one)]
    checks.append(_check("dates", wrong, f"the running term of {len(rows)} contracts found again"))

    party = {c["contract"]: c["party"] for c in rows}
    sums: dict[str, list[tuple[dt.date, Decimal]]] = {}
    for p in _rows(problem.datasets.get("payments")):
        name = p.get("contract")
        if not name:
            theirs = [n for n, who in party.items() if who.casefold() == p["party"].casefold()]
            if not theirs or any(n not in ended for n in theirs):
                continue
            name = sorted(theirs, key=lambda n: (ended[n], n))[-1]
        day = dt.date.fromisoformat(p["date"][:10])
        if name in ended and (day - ended[name]).days > params["grace_days"]:
            sums.setdefault(name, []).append((day, _money(p["amount"])))
    for name, paid in sums.items():
        if (total := sum(a for _, a in paid)) > 0:
            lists["paid_after"][name] = {"party": party[name], "ended": str(ended[name]), "payments": len(paid), "amount": total, "last": str(max(paid)[0])}
    checks.append(_check("payments", _held("paid_after", solution["paid_after"], lists["paid_after"], one), f"what was paid after an end added up again, ended contracts: {len(ended)}", "evidence"))

    for i, a in enumerate(running):
        for b in running[i + 1 :]:
            if a.get("covers") and a["covers"].casefold() == b.get("covers", "").casefold() and a["party"].casefold() != b["party"].casefold():
                lists["doubled"][tuple(sorted((a["contract"], b["contract"])))] = {"cheaper": min(_money(a["value"]), _money(b["value"])) if a.get("value") and b.get("value") else None}
    wrong = _held("doubled", solution["doubled"], lists["doubled"], lambda r: tuple(sorted((r["contract"], r["other"]))))
    covers = {c["contract"]: c.get("covers", "").casefold() for c in rows}
    wrong += [f"{r['contract']} or {r['other']} is described wrongly" for r in solution["doubled"] if r["contract"] in party and r["other"] in party and (party[r["contract"]], party[r["other"]], covers[r["contract"]]) != (r["party"], r["other_party"], r["covers"].casefold())]
    checks.append(_check("doubled", wrong, f"{len(running)} running contracts held against each other"))
    if rows and "document" in rows[0]:
        lists["no_document"] = {c["contract"]: {"party": c["party"]} for c in running if not c["document"]}
    checks.append(_check("documents", _held("no_document", solution["no_document"], lists["no_document"], one), f"{len(running)} running contracts looked through for a signed copy", "evidence"))
    return checks
