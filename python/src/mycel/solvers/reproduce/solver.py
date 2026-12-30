from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from . import model
from .check import check

CLAIMS, ROWS, WORK = 500, 200_000, 10_000_000  # at most, the last as claims times rows
NUMBER = re.compile(r"(<=|>=|<|>|=)?\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*%?", re.I)


class Params(Strict):
    alpha: float = Field(0.05, gt=0, lt=1, description="Below this p value the paper calls a result significant")


def printed(raw: str) -> tuple[str, Decimal]:
    """A number as printed, with < or > before it if there is one."""
    found = NUMBER.fullmatch(raw.replace("\u2212", "-").replace(",", "").strip())
    if not found:
        raise ValueError(f"{raw!r} is not a number as printed, such as 5.20 or <0.001")
    return (found[1] or "=")[0], Decimal(found[2])


def statistic(raw: str) -> str:
    if (name := " ".join(raw.lower().split())) not in model.KNOWN:
        raise ValueError(f"{raw!r} is not one of {', '.join(model.KNOWN)}")
    return name


def numbers(raw: str) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for part in filter(None, (p.strip() for p in raw.split(";"))):
        name, _, value = (p.strip() for p in part.lower().partition("="))
        if name not in model.GIVEN or name in out:
            raise ValueError(f"{part!r} is not one of {', '.join(sorted(model.GIVEN))} with a number, each once, such as t=2.10; df=28")
        out[name] = printed(value)[1]
        if name in model.WHOLE and (out[name] != int(out[name]) or out[name] < 1) or name.startswith("df") and out[name] <= 0 or name.startswith("sd") and out[name] < 0 or name == "tails" and out[name] > 2 or name in ("n1", "n2") and out[name] < 2 or name == "r" and abs(out[name]) > 1:
            raise ValueError(f"{part!r} cannot be")
    if "r" in out and out.get("n", 3) < 3:
        raise ValueError("r needs an n of 3 or more")
    return out


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, text = params, tables.text
        self.claims = tables.read(problem.datasets["claims"], {"claim": text, "statistic": statistic, "reported": printed}, {"column": text, "with": text, "equals": text, "by": text, "groups": text, "given": numbers})
        self.rows = [r.raw for r in tables.read(problem.datasets["data"], {})] if "data" in problem.datasets else []
        if not self.claims:
            raise NeedsInput("claims has no rows.")
        if len(self.claims) > CLAIMS or len(self.rows) > ROWS or len(self.claims) * len(self.rows) > WORK:
            raise TooLarge(f"There are {len(self.claims)} claims and {len(self.rows)} rows of data, and this solver takes {CLAIMS} and {ROWS:,}, and {WORK:,} when the two are multiplied. Split the claims.")

    def ways(self, r: Any) -> tuple[list[model.Way], int | None]:
        """Each way to compute the claim, and the number of rows used."""
        if not r["column"]:
            if not r["given"]:
                raise model.Cannot("neither a column of the data nor other numbers are given")
            return model.from_numbers(r["statistic"], r["given"], r["reported"][1]), None
        names = {c: r[c].lower() for c in ("column", "with", "by") if r[c]}
        if not self.rows:
            raise model.Cannot("the data are not there")
        if missing := [n for n in names.values() if n not in self.rows[0]]:
            raise model.Cannot(f"the data have no column {', '.join(missing)}")
        name, column = r["statistic"], names["column"]
        rows, groups = self.rows, [""]
        if "by" in names:
            groups = [g.strip() for g in r["groups"].split(";") if g.strip()] if r["groups"] else sorted({row[names["by"]] for row in rows} - {""})
            if lost := [g for g in groups if not any(row[names["by"]] == g for row in rows)]:
                raise model.Cannot(f"no row has {lost[0]} in {names['by']}")
        parts = [[row for row in rows if "by" not in names or row[names["by"]] == g] for g in dict.fromkeys(groups)]
        kind = name.removeprefix("p of ")
        if kind in ("f", "chi2") and "by" not in names:
            raise model.Cannot("`by` has to name the column with the groups")
        if "with" in names and kind not in ("r", "difference", "d", "t"):
            raise model.Cannot("`with` is for r and for a paired difference, d or t")
        if kind in model.ONE_GROUP or kind == "r" or "with" in names:
            parts = [[row for part in parts for row in part]]
        if name == "p" or kind == "r" and "with" not in names:
            raise model.Cannot("say what the p belongs to, such as p of t" if name == "p" else "r needs a second column in `with`")
        full = [[row for row in part if row[column] and ("with" not in names or row[names["with"]])] for part in parts]
        used = sum(map(len, full))
        if kind == "chi2":
            values = sorted({row[column] for part in full for row in part})
            return model.from_data(name, [[sum(row[column] == v for row in part) for v in values] for part in full], None, 0), used
        if name == "percent" and not r["equals"]:
            raise model.Cannot("percent needs the value to look for in `equals`")
        if name in ("count", "percent"):
            return model.from_data(name, [[float(not r["equals"] or row[column] == r["equals"]) for row in full[0]]], None, len(parts[0]) - used), used
        try:
            second = [tables.number(row[names["with"]]) for row in full[0]] if "with" in names else None
            return model.from_data(name, [[tables.number(row[column]) for row in part] for part in full], second, 0), used
        except ValueError as e:
            raise model.Cannot(f"a column holds words: {e}") from None


def agrees(sign: str, reported: Decimal, low: float, high: float) -> bool:
    told, slack = float(reported), model.half(reported) * (1 + 1e-6) + 1e-12 * abs(float(reported))
    if sign != "=":
        return low < told if sign == "<" else high > told
    return low <= told + slack and high >= told - slack


class ResearchReproducer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "the usual formula", False)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "usual formula and known variants", True)]

    def _candidate(self, data: Data, name: str, variants: bool) -> Candidate:
        out = []
        for r in data.claims:
            sign, reported = r["reported"]
            row = {"claim": r["claim"], "statistic": r["statistic"], "reported": r.raw["reported"], "verdict": "cannot check", "value": None, "low": None, "high": None, "way": "", "rows": None, "turned": False, "note": ""}
            try:
                ways, row["rows"] = data.ways(r)
            except model.Cannot as e:
                out.append(row | {"note": f"{e}."})
                continue
            if not variants:
                ways = [(ways[0][0], ways[0][2], ways[0][2], ways[0][2])]
            best = next((w for w in ways if agrees(sign, reported, w[1], w[3])), None)
            verdict = "differs" if best is None else "matches" if best is ways[0] else "matches another way"
            way, low, value, high = best or ways[0]
            # A paper that calls a result significant when it is not, or the reverse, is worse than a wrong digit.
            if verdict == "differs" and r["statistic"].startswith("p") and r["statistic"] != "percent":
                told, alpha = float(reported), data.params.alpha
                claimed = None if sign == "<" and told > alpha or sign == ">" and told < alpha else told < alpha or sign == "<"
                row["turned"] = claimed is not None and (low >= alpha if claimed else high < alpha)
            out.append(row | {"verdict": verdict, "value": value, "low": low, "high": high, "way": way})
        count = lambda v: sum(r["verdict"] == v for r in out)  # noqa: E731
        metrics = {"claims": len(out), "match": count("matches"), "other_way": count("matches another way"), "differ": count("differs"), "not_checked": count("cannot check"), "turned": sum(r["turned"] for r in out)}
        return Candidate(name=name, solution={"claims": out, "totals": dict(metrics)}, metrics=metrics, score=metrics["differ"])

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        rows, m, findings = best.solution["claims"], best.metrics, []

        def number(r: dict[str, Any], v: float) -> str:
            places = max(0, -int(printed(r["reported"])[1].as_tuple().exponent)) + 1
            return f"{v:.{places}f}" if abs(v) >= 0.5 * 10.0**-places or v == 0 else f"{v:.1e}"

        def found(r: dict[str, Any]) -> str:
            low, high = number(r, r["low"]), number(r, r["high"])
            return low if low == high else f"{low} to {high}"

        wrong = sorted((r for r in rows if r["verdict"] == "differs"), key=lambda r: not r["turned"])
        for r in wrong[:8]:
            whole = r["rows"] is None and r["statistic"] in ("mean", "sd", "percent")
            text = f"{r['claim']}: {r['statistic']} is reported as {r['reported']}. " + (f"Whole numbers cannot give that. The nearest possible is {found(r)}." if whole else f"{'The data give' if r['rows'] is not None else 'The other numbers give'} {found(r)}.")
            findings.append(Finding(status="verified", text=text + (f" That is on the other side of {data.params.alpha:g}, so the conclusion changes." if r["turned"] else "")))
        if len(wrong) > 8:
            findings.append(Finding(status="verified", text=f"{len(wrong) - 8} more claims differ. They are in the table."))
        for r in [r for r in rows if r["verdict"] == "matches another way"][:6]:
            findings.append(Finding(status="uncertain", text=f"{r['claim']}: {r['reported']} matches only this way: {r['way']}. See whether the paper says so."))
        for r in [r for r in rows if r["verdict"] == "cannot check"][:4]:
            findings.append(Finding(status="uncertain", text=f"{r['claim']} cannot be checked: {r['note']}"))
        if wrong:
            findings.append(Finding(status="assumption", text="The paper used all rows and the usual formulas. Excluded rows, weights or another test would explain a difference, so ask the authors first."))
        parts = [f"{m['match']} of {m['claims']} claims match"]
        for key, words in (("other_way", "only with another formula"), ("differ", "differ"), ("not_checked", "cannot be checked")):
            if m[key]:
                parts.append(f"{m[key]} {words}" if key != "differ" or m[key] > 1 else "1 differs")
        return ", ".join(parts) + "." + ((" One difference changes" if m["turned"] == 1 else f" {m['turned']} differences change") + " a conclusion." if m["turned"] else ""), findings
