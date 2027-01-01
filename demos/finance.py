"""Scenario A, finance: runs against a Mycel server and changes only what it makes there.

    python demos/finance.py http://127.0.0.1:4000 [--record web/src/app]

Checks the invoices of a made-up company, follows what is wrong with them, puts
one payment right, and has the next month's files prove it. Stops with an error
at the first step that does not do what it should. Needs only Python.
"""

import argparse
import json
import os

from client import act, call, problem, solve

ap = argparse.ArgumentParser()
ap.add_argument("server")
ap.add_argument("--record")
args = ap.parse_args()

solve("document-audit")
twice, late, unknown, price = problem("duplicate_payment", "P005"), problem("unpaid_invoice", "INV-0109"), problem("payment_without_invoice", "P008"), problem("price_above_contract", "INV-0106")

act(twice, act="triage", owner="Ana")
act(twice, act="investigate")
act(twice, act="cause", text="The invoice was paid by reference and then again in a payment run", because="P004 and P005 are for the same invoice and the same sum", against="The files do not show who released the second payment")
act(twice, act="cause", text="The supplier sent the invoice twice", because="One other invoice in the register is entered twice", against="INV-0105 is in the register once")
act(twice, act="judge", cause=1, verdict="rejected", why="There is only one entry for INV-0105")
act(twice, act="judge", cause=0, verdict="supported", why="Both payments quote the same invoice in full")
act(twice, act="plan", plan={"title": "Set the 960.00 against the next invoice of the same supplier", "cost": 0, "days": 30, "risk": "medium", "reversible": True, "note": "Quick to arrange, and the money stays with the supplier until then."})
act(twice, act="choose", plan=0)
act(twice, act="approve")
act(twice, act="done", note="The supplier paid 960.00 back on 20 May.")

act(unknown, act="triage", owner="Jon", severity="critical")
act(unknown, act="investigate")
act(late, act="choose", plan=0)
act(price, act="dismiss", why="The higher price was agreed by phone and the contract is being changed.")

paid_back = solve("document-audit", {"payments.csv": lambda t: t.rstrip("\n") + "\n" + ",".join({"payment_id": "P010", "date": "2025-05-20", "payee": "Brightwater Cleaning Inc", "amount": "-960.00", "reference": "INV-0105"}.get(c, "") for c in t.splitlines()[0].split(",")) + "\n"})
end = call(f"/api/problems/{twice}")
assert end["state"] == "RESOLVED" and end["proof"]["solve"] == paid_back, end
assert call(f"/api/problems/{price}")["state"] == "DISMISSED", "what was set aside stays set aside"
print("The second payment is proved gone.")
act(twice, act="gain", kind="recovered", amount=960, measured="Bank statement of May, payment P010 from the supplier", **{"from": "2025-05-01", "until": "2025-05-31"})
impact = call("/api/impact")
assert (impact["measured"]["net"], impact["no_longer_at_stake"]["proved_by_a_check"]) == (960, 960), impact
behind = max((t for t in call("/api/map")["things"] if t["type"] == "supplier"), key=lambda t: t["at_stake"])
print(f"Most is at stake with {behind['name']}: {behind['at_stake']:,.2f} in {behind['problems']} problems.")

if args.record:

    def record(name, what):
        with open(os.path.join(args.record, name), "w", encoding="utf-8") as f:
            json.dump(what, f, separators=(",", ":"), ensure_ascii=False)
            f.write("\n")

    business = call("/api/map")
    record("business.recorded.json", {"map": business, "things": [call(f"/api/map/{t['id']}") for t in business["things"]], "impact": impact})
    for solver in ("spending-review", "cloud-costs", "failure-predictor"):
        solve(solver)
    everything = call("/api/problems")
    record("problems.recorded.json", {"list": everything, "problems": [call(f"/api/problems/{p['id']}") for p in everything["problems"]]})
    print(f"Recorded {len(business['things'])} things and {len(everything['problems'])} problems.")
