"""Scenarios B to F: supply chain, tax, marketing, workforce, and one cause behind four departments.

    python demos/scenarios.py http://127.0.0.1:4000 [B C D E F]

Each one finds a problem in made-up files, compares ways out, has a person
approve one, and proves the result with newer files or a second check. Stops
with an error at the first step that does not do what it should. Start it on a
server without problems of its own. finance.py is scenario A.
"""

import datetime as dt
import random
import sys

from client import act, call, example, problem, run, state, track


def solved(solver, files, **given):
    """A solve that has to pass all its checks."""
    solve, now = run(solver, files, **given)
    assert now["status"] == "solved", (solver, now["status"], now.get("error"), (now.get("result") or {}).get("summary"), (now.get("result") or {}).get("questions"))
    return solve, now["result"]


def table(head, rows):
    return "\n".join([",".join(head), *(",".join(map(str, r)) for r in rows)]) + "\n"


def carry_out(what, note, plan=None):
    if plan is not None:
        act(what, act="choose", plan=plan)
    act(what, act="approve")
    act(what, act="done", note=note)
    assert state(what) == "VERIFYING"


def supply_chain():
    files, given = example("inventory-optimizer")
    solve, result = solved("inventory-optimizer", files, **given)
    assert track(solve)["new"] > 0
    low = max((p for p in call("/api/problems")["problems"] if p["kind"] == "below_reorder_point"), key=lambda p: p["first_at"])
    sku = low["entities"][0]["name"]
    act(low["id"], act="triage", owner="Mara")
    act(low["id"], act="investigate")
    print(f"  {low['title']}")
    # Three levels of service, each worked out and checked.
    for level in (90, 95, 99):
        other, r = solved("inventory-optimizer", files, **{**given, "constraints": [f"service_level >= {level}%"]})
        cost = r["metrics"]["annual_cost"]
        print(f"  Stock for {level}% of demand costs {cost:,.0f} a year, and {sum(c['passed'] for c in r['verification'])} checks passed")
        act(low["id"], act="plan", plan={"title": f"Order for {level}% of demand", "cost": cost, "risk": {90: "high", 95: "medium", 99: "low"}[level], "reversible": False, "note": "The cost is for a year of stock and orders for every product.", "solve": other})
    plans = call(f"/api/problems/{low['id']}")["plans"]
    costs = [p["cost"] for p in plans if p.get("solve")]
    assert len(costs) == 3 and costs == sorted(costs), costs
    carry_out(low["id"], "Ordered at 95%.", plan=next(i for i, p in enumerate(plans) if "95%" in p["title"]))
    # The goods are in. The next count shows it.
    after = "\n".join(",".join([c[0], "99999", *c[2:]]) if (c := line.split(","))[0] == sku else line for line in files["inventory"].split("\n"))
    later, _ = solved("inventory-optimizer", {**files, "inventory": after}, **given)
    assert track(later)["resolved"] == 1 and state(low["id"]) == "RESOLVED"
    print(f"  The next count proves that {sku} is in stock again")


def tax():
    files, given = example("tax-records")
    solve, result = solved("tax-records", files, **given)
    track(solve)
    print(f"  {result['summary']}")
    camera, filed = problem("receipt_missing", "LENSWORKS CAMERA"), next(p["id"] for p in call("/api/problems")["problems"] if p["kind"] == "return_differs")
    assert len(call(f"/api/solves/{solve}/report", raw=True)) > 5000 and len(call(f"/api/solves/{solve}/bundle", raw=True)) > 5000
    print("  The report and the files behind it are ready for the accountant")
    carry_out(camera, "The shop sent the invoice again.", plan=0)
    later, _ = solved("tax-records", {**files, "receipts": files["receipts"] + "R950,2026-02-18,Lensworks,1894.00,315.67,\n"}, **given)
    assert track(later)["resolved"] == 1 and state(camera) == "RESOLVED"
    act(filed, act="escalate", why="The accountant decides whether the return has to be corrected.")
    print("  The camera has its receipt. The return waits for the accountant")


def marketing():
    files, given = example("campaign-budget")
    solve, result = solved("campaign-budget", files, **given)
    track(solve)
    print(f"  {result['summary']}")
    shift, lamp = problem("budget_shift", "ad budget"), problem("ad_without_stock", "search lamp")
    act(shift, act="triage", owner="Ines")
    act(shift, act="investigate")
    for budget in (None, 4000, 3600):
        other, r = solved("campaign-budget", files, **{**given, "constraints": [f"budget <= {budget}"] if budget else []})
        m = r["metrics"]
        print(f"  {m['spend']:,.0f} a week in ads: {m['gain']:,.0f} more profit, between {m['gain_low']:,.0f} and {m['gain_high']:,.0f}")
        act(shift, act="plan", plan={"title": f"Spend {m['spend']:,.0f} a week", "cost": 0, "gain": max(m["gain_low"], 0), "days": 28, "risk": "low", "reversible": True, "note": "The gain is the low end of its range, for a week.", "solve": other})
    plans = call(f"/api/problems/{shift}")["plans"]
    best = max((i for i, p in enumerate(plans) if p.get("solve")), key=lambda i: plans[i]["gain"])
    carry_out(shift, "The new split began on Monday.", plan=best)
    act(shift, act="still_there", saw="Two weeks are over, and the trial needs four.")
    carry_out(lamp, "The lamp can be delivered again.", plan=0)
    later, _ = solved("campaign-budget", {**files, "campaigns": files["campaigns"].replace("desk lamp,0", "desk lamp,640")}, **given)
    track(later)
    assert state(lamp) == "RESOLVED" and state(shift) != "RESOLVED"
    print("  The ad for the sold-out lamp is dealt with. The new split is no success until it is measured")


def workforce():
    files, given = example("workforce-scheduler")
    solve, result = solved("workforce-scheduler", files, **given)
    roster = result["solution"]["assignments"]
    # The roster in force: the same, with a few shifts nobody took and one person without rest.
    current = table(("name", "date", "shift", "skill"), [(a["name"], a["date"], a["shift"], a.get("skill") or "") for a in roster[:-6]])
    _, old = run("workforce-scheduler", files, **{**given, "answer": current})
    failed = [c for c in old["result"]["verification"] if not c["passed"]]
    assert old["status"] == "unverified" and failed
    print(f"  The roster in force fails {len(failed)} checks: {failed[0]['detail']}")
    made = call("/api/problems", {"title": "Shifts without people in the ward roster", "department": "Workforce", "severity": "high", "criterion": "A second check of the roster in force finds every shift filled and every rule kept."})["id"]
    act(made, act="investigate")
    for name, words in (("cheapest", "the lowest cost"), ("fairest", "fair shares")):
        other, r = solved("workforce-scheduler", files, **{**given, "parameters": {**given["parameters"], "priority": name}})
        m = r["metrics"]
        act(made, act="plan", plan={"title": f"A new roster with {words} first", "cost": m["labor_cost"], "days": 1, "risk": "low", "reversible": True, "note": "The cost is the pay for the two weeks.", "solve": other})
        print(f"  With {words} first, the two weeks cost {m['labor_cost']:,.0f}, and {len(r['verification'])} checks passed")
        last = r["solution"]["assignments"], other
    carry_out(made, "The new roster is published.", plan=1)
    again = call(f"/api/solves/{last[1]}/verify", {})
    assert again and all(c["passed"] for c in again if c.get("required", True)), again
    _, now = run("workforce-scheduler", files, **{**given, "answer": table(("name", "date", "shift", "skill"), [(a["name"], a["date"], a["shift"], a.get("skill") or "") for a in last[0]])})
    assert now["status"] == "solved", now["result"]["summary"]
    act(made, act="confirm", saw=f"The published roster was checked against the files: {now['result']['summary']}")
    assert state(made) == "RESOLVED"
    print("  The published roster passes every check, and a person closed the problem")


def lamp_shop(late):
    """A made-up shop whose lamp supplier delivers late. With `late` false, the weeks after it was dealt with."""
    r, end = random.Random(1), dt.date(2026, 11, 29)
    days, lamp, chair = [end - dt.timedelta(i) for i in range(349, -1, -1)], "desk lamp", "office chair"
    sales = [(d, sku, max(0, round(n * (0.7 if d.weekday() > 4 else 1) * r.gauss(1, 0.15)))) for d in days for sku, n in ((lamp, 20), (chair, 12))]
    orders = [(d, "orders", sku, max(0, round(n * (0.7 if d.weekday() > 4 else 1) * (0.3 if late and sku == lamp and (end - d).days < 12 else 1) * r.gauss(1, 0.07)))) for d in days[-84:] for sku, n in ((lamp, 40), (chair, 30))]
    freight = [(d, "express freight", "", round((95 if late and (end - d).days < 20 else 30) * r.gauss(1, 0.08), 2)) for d in days[-84:]]
    ads = [(end - dt.timedelta(7 * w), c, round(u * r.uniform(0.7, 1.3), 2), round(u * k * r.uniform(0.9, 1.1))) for w in range(11, -1, -1) for c, u, k in (("lamp search", 400, 0.09), ("chair search", 600, 0.05))]
    bills = [("N-71", "Norlight Ltd", "2026-10-05", 3000), ("N-78", "Norlight Ltd", "2026-11-02", 3300), ("K-12", "Kessel Chairs", "2026-11-03", 5400)]
    paid = [("B1", "2026-10-20", "NORLIGHT", 3000, "N-71"), ("B2", "2026-11-16", "NORLIGHT", 3300, "N-78"), ("B3", "2026-11-17", "KESSEL CHAIRS", 5400, "K-12")]
    lines = [("N-71", "lamp", 200, 15, 3000), ("N-78", "lamp", 200, 16.5, 3300), ("K-12", "chair", 60, 90, 5400)]
    if not late:
        bills[1], lines[1] = ("N-78", "Norlight Ltd", "2026-11-02", 3000), ("N-78", "lamp", 200, 15, 3000)
        paid.append(("B4", "2026-11-27", "NORLIGHT", -300, "N-78"))
    return {
        "metric-watch": {"readings": table(("date", "metric", "group", "value"), orders + freight), "goals": "metric,good,worth\norders,up,18\nexpress freight,down,1\n"},
        "inventory-optimizer": {"sales": table(("date", "sku", "quantity"), sales), "inventory": table(("sku", "on_hand", "unit_cost", "lead_time_days", "order_cost", "supplier"), [(lamp, 0 if late else 1500, 15, 21, 40, "Norlight Ltd"), (chair, 1500, 90, 14, 40, "Kessel Chairs")])},
        "campaign-budget": {"results": table(("date", "campaign", "spend", "conversions"), ads), "campaigns": table(("campaign", "value", "product", "stock"), [("lamp search", 18, lamp, 0 if late else 1500), ("chair search", 60, chair, 1500)])},
        "document-audit": {"invoices": table(("invoice_id", "vendor", "date", "total"), bills), "payments": table(("payment_id", "date", "payee", "amount", "reference"), paid), "lines": table(("invoice_id", "item", "quantity", "unit_price", "amount"), lines), "contracts": "vendor,item,unit_price\nNorlight Ltd,lamp,15\n"},
    }


def cross_department():
    for solver, files in lamp_shop(True).items():
        solve, result = solved(solver, files)
        print(f"  {solver}: {result['summary']}")
        track(solve)
    case = next(c for c in call("/api/map")["cases"] if len(c["departments"]) >= 4)
    print(f"  {len(case['problems'])} problems in {', '.join(case['departments'])} meet in {case['name']}")
    assert case["name"].startswith("Norlight")
    whole = call("/api/problems", {"title": "Norlight delivers late, and four departments pay for it", "department": "Several", "severity": "critical", "criterion": "Every part is proved gone.", "parts": case["problems"]})["id"]
    act(whole, act="investigate")
    act(whole, act="cause", text="Norlight delivers the lamp late", because="The lamp is out of stock, its orders fell, express freight rose and its ad still runs", against="The files do not show why the deliveries are late")
    act(whole, act="judge", cause=0, verdict="supported", why="All parts concern the lamp or its supplier, and began within three weeks")
    # Ways to get 600 lamps, each worked out and checked.
    offers = "supplier,item,price,lead_days,capacity\nNorlight Ltd,desk lamp,15,35,900\nBrightside,desk lamp,17.2,6,400\nHelio,desk lamp,18.1,9,900\n"
    for title, days in (("Wait for Norlight", 40), ("Buy from whoever delivers within ten days", 10)):
        solve, r = solved("procurement-optimizer", {"needs": f"item,quantity,within_days\ndesk lamp,600,{days}\n", "offers": offers})
        cost, slowest = r["metrics"]["cost"], max(o["lead_days"] for o in r["solution"]["orders"])
        # What each further day without lamps costs, from the fall in orders.
        fell = next(p for p in call("/api/problems")["problems"] if p["kind"] == "orders_fell")
        lost = fell["amount"] / 12 * slowest
        print(f"  {title}: {cost:,.0f} for the lamps, and about {lost:,.0f} of orders lost in {slowest:.0f} days at today's pace")
        act(whole, act="plan", plan={"title": title, "cost": round(cost + lost, 2), "days": slowest, "risk": "high" if days > 10 else "medium", "reversible": False, "note": f"{cost:,.2f} for the lamps and an estimated {lost:,.2f} of lost orders.", "solve": solve})
    plans = call(f"/api/problems/{whole}")["plans"]
    assert plans[1]["cost"] < plans[0]["cost"]
    carry_out(whole, "600 lamps ordered, the ad paused until they came, and the price taken up with Norlight.", plan=1)
    for part in case["problems"]:
        if state(part) not in ("RESOLVED", "MONITORING"):
            if not call(f"/api/problems/{part}")["plans"]:
                act(part, act="investigate")
                act(part, act="plan", plan={"title": "See the whole case", "note": ""})
            carry_out(part, "Done with the whole case.", plan=0)
    try:
        act(whole, act="confirm", saw="Looks fine")
        raise AssertionError("a case closed before its parts")
    except OSError:
        print("  The case cannot close before its parts")
    for solver, files in lamp_shop(False).items():
        solve, _ = solved(solver, files)
        track(solve)
    left = [call(f"/api/problems/{p}")["title"] for p in case["problems"] if state(p) != "RESOLVED"]
    assert not left, left
    act(whole, act="confirm", saw="The later files prove every part gone.")
    assert state(whole) == "RESOLVED"
    print("  The files of the weeks after prove every part gone, and the case is closed")


ALL = {"B": supply_chain, "C": tax, "D": marketing, "E": workforce, "F": cross_department}
for letter in sys.argv[2:] or ALL:
    print(f"{letter}. {ALL[letter].__name__.replace('_', ' ')}")
    ALL[letter]()
print("All of it worked.")
