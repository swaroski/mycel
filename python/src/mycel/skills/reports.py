from __future__ import annotations

import html
from typing import Any

from mycel.core import Result

from . import skill

STYLE = """body{font:15px/1.5 system-ui,sans-serif;max-width:62rem;margin:2.5rem auto;padding:0 1rem;color:#16121f}h1{font-size:1.6rem;line-height:1.25}h2{font-size:1.1rem;margin-top:2.2rem}
table{border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid #cfc9da;padding:.3rem .8rem .3rem 0;text-align:left;vertical-align:top}.scroll{overflow-x:auto}
.bar{background:linear-gradient(#ddd0ff,#ddd0ff) no-repeat 0 85%/var(--w) 5px;padding-bottom:9px}small{color:#5b5468}@media print{body{margin:0}}"""
SHOWN = 50


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:,.6g}"
    return html.escape(str(value))


def _table(rows: list[dict[str, Any]]) -> str:
    names = list(dict.fromkeys(k for r in rows for k in r))
    # A bar under the first column of amounts makes the large ones easy to find.
    amounts = [n for n in names if all(isinstance(r.get(n), float) and r[n] >= 0 for r in rows) and max(r[n] for r in rows) > 0]
    bar = amounts[0] if amounts and len(rows) > 1 else None
    top = max(r[bar] for r in rows) if bar else 1
    body = "".join("<tr>" + "".join(f'<td class="bar" style="--w:{100 * r[n] / top:.1f}%">{_cell(r[n])}</td>' if n == bar else f"<td>{_cell(r.get(n))}</td>" for n in names) + "</tr>" for r in rows[:SHOWN])
    more = f"<p><small>{SHOWN} of {len(rows):,} rows. The others are in result.json.</small></p>" if len(rows) > SHOWN else ""
    head = "".join(f"<th scope=col>{_cell(n.replace('_', ' '))}</th>" for n in names)
    return f'<div class="scroll"><table><tr>{head}</tr>{body}</table></div>{more}'


@skill("reports.page", "1.0.0")
def page(result: Result) -> str:
    """A result as one HTML page to read, print or send: the answer, what it
    rests on, every check, and its tables. It loads nothing from elsewhere."""
    words = {True: "passed", False: "failed", None: "not checked"}
    parts = [f"<h1>{_cell(result.summary)}</h1>", f"<p>{_cell(result.solver)}: {_cell(result.record.get('problem', {}).get('objective', ''))}</p>"]
    if result.findings:
        parts.append("<h2>Findings</h2>" + _table([{"finding": f.text, "status": f.status} for f in result.findings]))
    parts.append("<h2>Checks</h2>" + (_table([{"check": c.name, "outcome": words[c.passed], "detail": c.detail} for c in result.verification]) if result.verification else "<p>No check was run.</p>"))
    if result.metrics:
        parts.append("<h2>Figures</h2>" + _table([{"figure": k.replace("_", " "), "value": v} for k, v in result.metrics.items()]))
    for name, value in result.solution.items():
        if isinstance(value, dict) and value and not any(isinstance(v, (dict, list)) for v in value.values()):
            value = [{"figure": k.replace("_", " "), "value": v} for k, v in value.items()]
        if isinstance(value, list) and value and all(isinstance(r, dict) for r in value):
            parts.append("<h2>" + _cell(name.replace("_", " ").capitalize()) + "</h2>" + _table([{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in value]))
    seal = result.record.get("solution_sha256", "")
    parts.append(f"<p><small>SHA-256 of the solution: {_cell(seal)}</small></p>")
    policy = "default-src 'none'; style-src 'unsafe-inline'"
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{policy}"><meta name="viewport" content="width=device-width"><title>{_cell(result.summary)[:120]}</title><style>{STYLE}</style>{"".join(parts)}</html>\n'
