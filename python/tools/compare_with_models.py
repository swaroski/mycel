"""Gives the same invented ledgers to a language model and to document-audit.

    OPENROUTER_API_KEY=... python tools/compare_with_models.py OUT.json INVOICES MODEL [MODEL ...]

The model gets every file in one prompt, the rules in words and no tools. It
costs money. Only generated data is sent.
"""

import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mycel import Problem, Solver
from mycel.bench import _module, table

bench = _module("document-audit")
SEEDS = range(201, 206)
FILES = ("invoices", "payments", "lines", "receipts", "contracts")
ASK = """You are auditing supplier invoices as of 2025-12-31. Compare the files below and list every error. Report only these types, with the subject given for each:
- unpaid_invoice: past its due date with no payment at all (invoice_id)
- partly_paid_invoice: past its due date and paid less than its total (invoice_id)
- duplicate_payment: a payment that pays an invoice already paid in full (payment_id of the later one)
- duplicate_invoice: the same invoice entered twice, perhaps with its number written differently (invoice_id as written in the later row)
- payment_without_invoice: a payment that belongs to no invoice (payment_id)
- price_above_contract: a line whose unit price is above the contract (invoice_id)
- billed_not_received: more billed than received (invoice_id)
- line_error: a line amount that is not quantity times unit price (invoice_id)
- total_error: an invoice total that is not the sum of its lines (invoice_id)
One payment can settle several invoices, an invoice can be paid in two parts, and references can be missing, mistyped or written differently. Those are not errors in themselves.
Work it through, then end with one JSON array on its own, such as [{"type": "unpaid_invoice", "subject": "INV-01234"}]."""


def ask(model: str, prompt: str) -> tuple[str, dict, str]:
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 64000, "usage": {"include": True}}
    request = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(), {"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=540) as reply:
        answer = json.load(reply)
    return answer["choices"][0]["message"]["content"] or "", answer["usage"], answer["choices"][0]["finish_reason"]


def one(job: tuple[str, int, int]) -> dict:
    who, seed, size = job
    with tempfile.TemporaryDirectory() as folder:
        truth = bench.ledger(Path(folder), seed, size=size)
        began, usage, ended, answered = time.perf_counter(), {}, "", True
        if who == "document-audit":
            problem = Problem(datasets={n: f"{folder}/{n}.csv" for n in FILES}, parameters={"as_of": "2025-12-31"})
            found = Solver.load(who).solve(problem).solution["findings"]
        else:
            text, usage, ended = ask(who, ASK + "".join(f"\n\n{n}.csv\n{Path(folder, n + '.csv').read_text()}" for n in FILES))
            arrays = re.findall(r"\[\s*(?:\{[^\[\]]*\}\s*,?\s*)*\]", text)
            answered = bool(arrays)
            found = [f for f in json.loads(arrays[-1]) if f.get("type") and f.get("subject")] if arrays else []
        seconds = time.perf_counter() - began
    # A model that ran out of room gave no answer, which is different from a wrong one.
    precision, recall = (round(n, 3) for n in bench.score(found, truth)) if answered else (None, None)
    return {"by": who, "ledger": seed, "planted": len(truth), "reported": len(found), "precision": precision, "recall": recall, "answered": answered, "ended": ended, "seconds": round(seconds, 1), "tokens": usage.get("total_tokens", 0), "cost_usd": round(usage.get("cost") or 0, 4)}


if __name__ == "__main__":
    out, size, *models = sys.argv[1:]
    everyone = ["document-audit", *models]
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = list(pool.map(one, [(who, seed, int(size)) for who in everyone for seed in SEEDS]))
    print(table(rows))

    def mean(who: str, key: str) -> float | None:
        values = [r[key] for r in rows if r["by"] == who and r[key] is not None]
        return round(sum(values) / len(values), 4) if values else None

    total = [{"by": who, **{k: mean(who, k) for k in ("precision", "recall", "seconds", "tokens", "cost_usd")}, "answered": sum(r["answered"] for r in rows if r["by"] == who)} for who in everyone]
    print("\n" + table(total))
    Path(out).write_text(json.dumps({"ledgers": list(SEEDS), "invoices_each": int(size), "mean": total, "cases": rows}, indent=2) + "\n", "utf-8")
