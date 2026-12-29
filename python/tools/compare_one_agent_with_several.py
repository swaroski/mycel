"""Gives a running Mycel server the same jobs three times: to one agent whole, to the swarm as it is, which
decides by itself whether to split, and to the swarm with the wish to split.

    python tools/compare_one_agent_with_several.py OUT.json http://127.0.0.1:4000 [REPEATS]

Every job is about invented sales files and has a known answer, so nobody has to
judge it. The server needs a model, and the model costs money. Four jobs run at
once, so first let it run 24 agents (`max_concurrent_agents` in /api/system/limits).

apart    four files, and one question about each: the parts share nothing
chained  one file, and four questions that each need the answer before
joined   four files, and four questions that each need all of them
"""

import base64
import json
import random
import re
import sys
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from statistics import mean

from mycel.bench import table

TOWNS = ("north", "south", "east", "west")
GOODS = ("lamp", "chair", "rug", "clock", "shelf")
ABOUT = " Each row is one sale. Two rows with the same id are the same sale entered twice, so count it once. A negative quantity is a return, and it counts as negative sales. Amounts can have a thousands comma. An empty price means the sale was cancelled, so leave the row out."
END = " End the report with one line for each answer, as `name = number`, with two decimals, for these names: "


def sales(r: random.Random, town: str) -> tuple[str, list[tuple[str, int, int, float]]]:
    """A file as text, and the sales that count in it."""
    lines, kept = [], []
    for i in range(220):
        day, item, n = r.randrange(1, 31), r.choice(GOODS), r.choice((1, 1, 2, 3, 4, -1))
        price = round(r.choice((r.uniform(5, 90), r.uniform(1000, 2400))), 2)
        blank = r.random() < 0.06
        shown = "" if blank else f'"{price:,.2f}"'
        lines += [f"{town[0].upper()}{1000 + i},2026-06-{day:02},{item},{n},{shown}"] * (2 if r.random() < 0.08 else 1)
        if not blank:
            kept.append((item, day, n, price))
    r.shuffle(lines)
    return "id,date,item,quantity,price\n" + "\n".join(lines) + "\n", kept


def worth(rows) -> float:
    return round(sum(n * p for _, _, n, p in rows), 2)


def job(kind: str, seed: int) -> tuple[str, dict[str, str], dict[str, float]]:
    """The objective, its files and the right answers."""
    r = random.Random(f"{kind} {seed}")
    all_of = {t: sales(r, t) for t in (TOWNS if kind != "chained" else TOWNS[:1])}
    files, rows = {f"{t}.csv": text for t, (text, _) in all_of.items()}, {t: kept for t, (_, kept) in all_of.items()}
    by_item = lambda some: {g: worth([x for x in some if x[0] == g]) for g in GOODS}  # noqa: E731
    if kind == "apart":
        asked, truth = [], {}
        for t in TOWNS:
            item, day = r.choice(GOODS), r.randrange(10, 21)
            asked.append(f"in {t}.csv, the total value (quantity times price) of {item} up to and including 2026-06-{day}")
            truth[t] = worth([x for x in rows[t] if x[0] == item and x[1] <= day])
        text = "The attached files are the June sales of four shops. Find four separate numbers: " + "; ".join(asked) + "."
    elif kind == "chained":
        mine, totals = rows["north"], by_item(rows["north"])
        best = max(totals, key=totals.get)
        by_day = Counter()
        for x in mine:
            if x[0] == best:
                by_day[x[1]] += round(x[2] * x[3], 2)
        day = max(by_day, key=by_day.get)
        that = [x for x in mine if x[1] == day]
        truth = {"best_item": totals[best], "best_day": round(by_day[day], 2), "whole_day": worth(that), "rest_of_day": worth([x for x in that if x[0] != best])}
        text = "The attached north.csv is the June sales of a shop. Find the item with the highest total value (quantity times price) and give that value as best_item. Then find the day with the highest total value of that item, and give that value as best_day. Give the value of all sales on that day as whole_day, and of those of the other items on that day as rest_of_day."
    else:
        pool = [x for t in TOWNS for x in rows[t]]
        totals, shops = by_item(pool), {t: worth(rows[t]) for t in TOWNS}
        best, top = max(totals, key=totals.get), max(shops, key=shops.get)
        truth = {"all": worth(pool), "best_item": totals[best], "best_item_in_best_shop": by_item(rows[top])[best], "gap": round(shops[top] - min(shops.values()), 2)}
        text = "The attached files are the June sales of four shops. Over all four together, give the total value (quantity times price) of all sales as all, and that of the item with the highest total value as best_item. Take the shop with the highest total value, and give the total value of that same item in that shop as best_item_in_best_shop. Give the difference between the totals of the shop with the highest and the one with the lowest as gap."
    return text + ABOUT + END + ", ".join(truth) + ".", files, truth


ONE, OWN, SPLIT = "one agent", "swarm, its own choice", "swarm, asked to split"


def one(task: tuple[str, str, int, str]) -> dict:
    server, kind, seed, by = task

    def call(path: str, body: dict | None = None):
        request = urllib.request.Request(server + path, body and json.dumps(body).encode(), {"content-type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.load(reply)

    text, files, truth = job(kind, seed)
    began = time.perf_counter()
    at = "/api/objectives/" + call("/api/objectives", {"objective": text + (" Split this work between several agents." if by == SPLIT else ""), "one_agent": by == ONE, "attachments": [{"name": n, "content": base64.b64encode(c.encode()).decode()} for n, c in files.items()]})["id"]
    while (now := call(at))["status"] == "running" and time.perf_counter() - began < 600:
        time.sleep(1)
    seconds = time.perf_counter() - began
    said = {n: float(v.replace(",", "")) for n, v in re.findall(r"(\w+)[`*]*\s*=\s*[`*]*\$?(-?[\d,]+(?:\.\d+)?)", now["result"] or "")}
    kinds = Counter(e["kind"] for e in call("/api/events") if at.endswith(e["workspace_id"]))
    return {
        "job": kind, "case": seed, "by": by, "status": now["status"], "workers": kinds["agent.spawned"] - 1, "right": sum(abs(said.get(n, 1e18) - v) < 0.011 for n, v in truth.items()), "of": len(truth),
        "tool_calls": kinds["tool.executed"], "short_of_agents": kinds["swarm.limited"], "tokens": now["tokens"], "seconds": round(seconds, 1),
    }


if __name__ == "__main__":
    out, server, *more = sys.argv[1:]
    tasks = [(server, kind, seed, by) for seed in range(401, 401 + int(more[0] if more else 5)) for kind in ("apart", "chained", "joined") for by in (ONE, OWN, SPLIT)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(one, tasks))
    totals = []
    for kind in ("apart", "chained", "joined"):
        for by in (ONE, OWN, SPLIT):
            its = [r for r in rows if (r["job"], r["by"]) == (kind, by)]
            totals.append({
                "job": kind, "by": by, "finished": f"{sum(r['status'] == 'completed' for r in its)} of {len(its)}", "all_right": f"{sum(r['right'] == r['of'] for r in its)} of {len(its)}", "answers_right": f"{sum(r['right'] for r in its)} of {sum(r['of'] for r in its)}",
                "mean_workers": round(mean(r["workers"] for r in its), 1), "mean_tokens": round(mean(r["tokens"] for r in its)), "mean_seconds": round(mean(r["seconds"] for r in its), 1),
            })
    print(table(rows), table(totals), sep="\n\n")
    with open(out, "w", encoding="utf-8") as f:
        f.write(json.dumps({"mean": totals, "cases": rows}, indent=2) + "\n")
