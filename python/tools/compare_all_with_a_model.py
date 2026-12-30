"""Gives small invented cases of eleven solvers to a language model and to the solver.

    OPENROUTER_API_KEY=... python tools/compare_all_with_a_model.py OUT.json MODEL [SOLVER ...]

The model gets the files in the prompt, the rules in words and no tools. One
function judges both answers. It costs money. Only generated data is sent.
document-audit has its own comparison, in compare_with_models.py.
"""

import csv
import datetime as dt
import itertools
import json
import random
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from compare_with_models import ask

from mycel import Problem, Solver
from mycel.bench import table

SEEDS = (301, 302, 303)
END = "\n\nWork it through, then end with your answer as one JSON value in a ```json block, in this form:\n"
MONDAY = dt.date(2026, 3, 2)
WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def read(problem: Problem, role: str) -> list[dict[str, str]]:
    with open(problem.datasets[role], newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class Exam:
    """`make` gives (tables, constraints, parameters). `taken` turns the solver's solution into the
    form asked of the model. `judge` gives (rules broken, score) for an answer in that form."""

    lower = True  # is a lower score better
    score = ""

    def broken(self, problem: Problem, solution: dict) -> list[str]:
        """The rules the solver's own checker finds broken. The model is not asked for totals, so those checks are left out."""
        solver = Solver.load(self.name)
        return [f"{c.name}: {c.detail}" for c in solver.check(problem, solver.params(problem), solution) if c.kind == "constraint" and not c.passed]


class Roster(Exam):
    name, score = "workforce-scheduler", "wages"
    rules = """Make a roster for the week. Every shift needs the number of people in demand.csv each day, no fewer. Nobody works two shifts on one day, there are at least 11 hours between the end of one shift and the start of the next, everyone works at least min_hours and at most max_hours in the week, and nobody works on a day they are unavailable. Among the rosters that keep these rules, find the one with the lowest wages (hourly_cost times hours worked)."""
    form = '[{"name": "Ana", "date": "2026-03-02", "shift": "Early"}]'

    def make(self, r):
        names = ["Ana", "Ben", "Cho", "Dee", "Eli", "Fay", "Gus"]
        days = [(MONDAY + dt.timedelta(d)).isoformat() for d in range(7)]
        return {
            "staff": [("name", "hourly_cost", "min_hours", "max_hours"), *((n, r.randrange(17, 34), 16, 40) for n in names)],
            "shifts": [("shift", "start", "end"), ("Early", "07:00", "15:00"), ("Late", "15:00", "23:00")],
            "demand": [("date", "shift", "needed"), *((d, s, n) for d in days for s, n in (("Early", 2), ("Late", 1)))],
            "requests": [("name", "date", "want"), *((n, r.choice(days), "unavailable") for n in r.sample(names, 5))],
        }, ["coverage >= 100%", "min_rest_hours >= 11"], {"priority": "cheapest"}

    def taken(self, problem, s):
        return [{k: a[k] for k in ("name", "date", "shift")} for a in s["assignments"]]

    def judge(self, problem, answer):
        wages = {p["name"]: float(p["hourly_cost"]) for p in read(problem, "staff")}
        broken = self.broken(problem, {"assignments": [{**a, "skill": ""} for a in answer], "totals": {"filled": 0, "needed": 0, "labor_cost": 0.0}})
        return broken, sum(8 * wages.get(a["name"], 0) for a in answer)


class Routes(Exam):
    name, score = "vehicle-router", "km"
    rules = """Plan delivery routes. Every stop is visited once, by one van. A van starts at Depot at 08:00 and is back there by 18:00, and never carries more than its capacity in all. Service at a stop begins between earliest and latest. A van that comes early waits. Service takes service_minutes. distances.csv has the way between every two places. Not every van has to be used. Among the plans that keep these rules, find the one with the fewest kilometers in all."""
    form = '[{"vehicle": "Van 1", "stops": ["Stop 3", "Stop 1"]}]   (the stops in the order they are visited, without Depot)'

    def make(self, r):
        spots = {"Depot": (10.0, 10.0), **{f"Stop {i}": (r.uniform(0, 20), r.uniform(0, 20)) for i in range(1, 11)}}
        stops = [("Depot", "", "", "", "")]
        for name in list(spots)[1:]:
            first = r.randrange(8, 15)
            stops.append((name, r.randrange(4, 12), *((f"{first:02}:00", f"{first + 2:02}:00") if r.random() < 0.5 else ("", "")), 10))
        ways = []
        for a, b in itertools.permutations(spots, 2):
            km = round(1.3 * ((spots[a][0] - spots[b][0]) ** 2 + (spots[a][1] - spots[b][1]) ** 2) ** 0.5, 1)
            ways.append((a, b, km, round(km * 1.5, 1)))
        return {
            "stops": [("stop", "demand", "earliest", "latest", "service_minutes"), *stops],
            "vehicles": [("vehicle", "capacity", "start", "end", "cost_per_km"), *((f"Van {i}", 40, "08:00", "18:00", 1) for i in (1, 2, 3))],
            "distances": [("from", "to", "km", "minutes"), *ways],
        }, [], {}

    def taken(self, problem, s):
        by = defaultdict(list)
        for v in sorted(s["visits"], key=lambda v: v["order"]):
            by[v["vehicle"]].append(v["stop"])
        return [{"vehicle": k, "stops": v} for k, v in by.items()]

    def judge(self, problem, answer):
        ways = {(w["from"], w["to"]): (float(w["km"]), float(w["minutes"])) for w in read(problem, "distances")}
        stops = {s["stop"]: s for s in read(problem, "stops")}
        clock = lambda m: f"{int(m) // 60:02}:{int(m) % 60:02}:{round(m % 1 * 60) % 60:02}"  # noqa: E731
        routes, visits, km = [], [], 0.0
        for route in answer:
            at, now, far, load = "Depot", 480.0, 0.0, 0
            for i, name in enumerate(route["stops"]):
                way, s = ways[at, name], stops[name]
                begins = max(now + way[1], int(s["earliest"][:2] or 0) * 60)
                visits.append({"vehicle": route["vehicle"], "order": i + 1, "stop": name, "service_begins": clock(begins)})
                at, now, far, load = name, begins + 10, far + way[0], load + int(s["demand"])
            if route["stops"]:
                way = ways[at, "Depot"]
                routes.append({"vehicle": route["vehicle"], "leaves": "08:00:00", "back": clock(now + way[1]), "distance_km": far + way[0], "load": load})
                km += far + way[0]
        return self.broken(problem, {"routes": routes, "visits": visits, "left_out": [], "totals": {"distance_km": km, "cost": km}}), round(km, 1)


class Plan(Exam):
    name, score = "project-planner", "days"
    rules = """Plan a project. Days are counted from 1. A task runs for its days without a break, and starts only after every task it depends on has ended (a task that ends on day 3 lets the next start on day 4). On any day the tasks that run may not need more of a resource than its capacity. Find the first day of every task so that the last task ends as early as possible."""
    form = '{"Task A": 1, "Task B": 4}'

    def make(self, r):
        names = [f"Task {c}" for c in "ABCDEFGHIJKLMN"]
        rows = []
        for i, n in enumerate(names):
            before = r.sample(names[max(0, i - 5) : i], min(i, r.choice((0, 1, 1, 2))))
            needs = f"crew:{r.randrange(1, 4)}" + ("; digger:1" if r.random() < 0.35 else "")
            rows.append((n, r.randrange(1, 7), "; ".join(sorted(before)), needs))
        return {"tasks": [("task", "days", "depends_on", "needs"), *rows], "resources": [("resource", "capacity"), ("crew", 4), ("digger", 1)]}, [], {}

    def taken(self, problem, s):
        return {t["task"]: t["first_day"] for t in s["tasks"]}

    def judge(self, problem, answer):
        days = {t["task"]: int(t["days"]) for t in read(problem, "tasks")}
        rows = [{"task": t, "first_day": d, "last_day": d + days.get(t, 1) - 1, "days": days.get(t, 1), "supplier": "", "amount": 0.0, "can_slip_days": 0, "starts": "", "ends": ""} for t, d in answer.items()]
        end = max(t["last_day"] for t in rows)
        return self.broken(problem, {"tasks": rows, "totals": {"finish_days": end, "cost": 0.0, "finish_date": ""}}), end


class School(Exam):
    name, score = "timetable-planner", "penalty"
    rules = """Make a weekly timetable, Monday to Friday, periods 1 to 4 each day. Every subject of a class gets per_week lessons with its teacher. No class, teacher or room has two lessons at once. A lesson with a room_kind is in a room of that kind, and every other lesson is in a room without a kind. Nobody teaches on a day they are unavailable. A class has a subject at most twice on one day. Among the timetables that keep these rules, find the one with the lowest penalty: 5 for each free period of a class between two of its lessons on a day, 1 for each such free period of a teacher, 3 for each day that a subject of a class falls short of being spread over per_week days, and 1 for each further room that a subject of a class uses beyond its first."""
    form = '[{"day": "Monday", "period": 1, "class": "7A", "subject": "Maths", "room": "Room 1"}]'

    def make(self, r):
        subjects = [("Maths", "Mr Adu", 4, ""), ("English", "Ms Bell", 4, ""), ("Science", "Mr Cruz", 3, "lab"), ("History", "Ms Diaz", 2, ""), ("Art", "Mr Egan", 2, "")]
        away = [("Mr Egan", d) for d in r.sample(WEEK, 2)] + [("Ms Diaz", r.choice(WEEK)), ("Mr Cruz", r.choice(WEEK))]
        return {
            "lessons": [("class", "subject", "teacher", "per_week", "room_kind"), *((c, *s) for c in ("7A", "7B", "7C") for s in subjects)],
            "rooms": [("room", "kind"), ("Room 1", ""), ("Room 2", ""), ("Room 3", ""), ("Lab", "lab")],
            "unavailable": [("who", "day"), *away],
        }, [], {"periods": 4}

    def taken(self, problem, s):
        return [{k: x[k] for k in ("day", "period", "class", "subject", "room")} for x in s["lessons"]]

    def judge(self, problem, answer):
        who = {(x["class"], x["subject"]): x for x in read(problem, "lessons")}
        lessons = [{**x, "teacher": who.get((x["class"], x["subject"]), {}).get("teacher", "")} for x in answer]
        broken = self.broken(problem, {"lessons": lessons, "totals": dict.fromkeys(("class_gaps", "teacher_gaps", "days_short", "room_changes", "penalty"), 0)})

        def gaps(key):
            at = defaultdict(set)
            for x in lessons:
                at[x[key], x["day"]].add(x["period"])
            return sum(max(p) - min(p) + 1 - len(p) for p in at.values())

        its = {k: [x for x in lessons if (x["class"], x["subject"]) == k] for k in who}
        short = sum(max(0, int(w["per_week"]) - len({x["day"] for x in its[k]})) for k, w in who.items())
        rooms = sum(max(0, len({x["room"] for x in v}) - 1) for v in its.values())
        return broken, 5 * gaps("class") + gaps("teacher") + 3 * short + rooms


class Stock(Exam):
    name, score = "inventory-optimizer", "cost a quarter"
    rules = """Set stock levels for each product. Stock is looked at once a week, after the week's sales. When the stock on hand and on order is at or below reorder_point, an order is placed that brings it up to order_up_to, but for at least min_order. An order placed after week 5 with a lead time of 2 weeks can be sold from week 8 on. What is asked for and not in stock is lost. Demand in the next months will behave as it did in sales.csv, which has one row per product and week. An order costs 25, and holding stock costs 25% of unit_cost a year on the average stock. Choose whole numbers for reorder_point and order_up_to so that at least 95% of all units asked for are met, over all products together, at the lowest cost."""
    form = '[{"sku": "A", "reorder_point": 100, "order_up_to": 200}]'

    def make(self, r):
        self.demand = {s: (r.randrange(15, 90), r.uniform(0.2, 0.6)) for s in "ABCDE"}
        self.items = [(s, 0, r.choice((2, 5, 9, 20)), r.choice((7, 14, 21)), r.choice((1, 20, 50))) for s in self.demand]
        weeks = [(dt.date(2025, 1, 6) + dt.timedelta(7 * w + 6)).isoformat() for w in range(52)]
        return {
            "sales": [("date", "sku", "quantity"), *((d, s, self.week(r, s)) for d in weeks for s in self.demand)],
            "inventory": [("sku", "on_hand", "unit_cost", "lead_time_days", "min_order"), *self.items],
        }, ["service_level >= 95%"], {}

    def week(self, r, sku):
        middle, spread = self.demand[sku]
        return max(0, round(r.gauss(middle, middle * spread)))

    def taken(self, problem, s):
        return [{k: p[k] for k in ("sku", "reorder_point", "order_up_to")} for p in s["policies"]]

    def judge(self, problem, answer):
        """400 quarters drawn the way the sales were, which neither side has seen."""
        run = sys.modules[type(Solver.load(self.name)).__module__.rsplit(".", 1)[0] + ".check"].run_policy
        r, met, asked, cost, plan = random.Random(problem.seed + 5), 0.0, 0.0, 0.0, {p["sku"]: p for p in answer}
        for sku, _, price, lead, least in self.items:
            for _ in range(400):
                demand = [self.week(r, sku) for _ in range(13)]
                got, held, orders = run(demand, plan[sku]["reorder_point"], plan[sku]["order_up_to"], lead // 7, least, 1)
                met, asked, cost = met + got, asked + sum(demand), cost + held * price * 0.25 * 91 / 365 + orders * 25
        return [f"{met / asked:.1%} of units met"] if met / asked < 0.95 else [], round(cost / 400, 1)


class Quality(Exam):
    name, score, lower = "data-quality", "F1", False
    rules = """Some cells of this table were spoiled after it was right: typing errors, and values that disagree with the other rows of the same store or the same sku. Find them and give the right value of each. List nothing else."""
    form = '[{"order": "5001", "column": "city", "after": "Leeds"}]'

    def make(self, r):
        stores = [("S01", "Leeds", "Yorkshire"), ("S02", "Exeter", "South West"), ("S03", "Norwich", "East"), ("S04", "Durham", "North East")]
        goods = [("LMP-07", "Desk lamp", "Lighting"), ("CHR-11", "Folding chair", "Furniture"), ("RUG-02", "Wool rug", "Textiles"), ("CLK-05", "Wall clock", "Decor")]
        head = ("order", "store", "city", "region", "sku", "product", "category", "quantity")
        rows = [[str(5001 + i), *r.choice(stores), *r.choice(goods), str(r.randrange(1, 6))] for i in range(64)]
        self.truth = {}
        for i in r.sample(range(64), 10):
            j = r.choice((2, 3, 5, 6))
            old, new = rows[i][j], rows[i][j]
            while new == old:
                at = r.randrange(1, len(old) - 1)
                new = r.choice((old[:at] + old[at + 1 :], old[:at] + old[at + 1] + old[at] + old[at + 2 :], r.choice([x[j - 1] for x in stores] if j < 4 else [x[j - 4] for x in goods])))
            self.truth[rows[i][0], head[j]], rows[i][j] = old, new
        return {"table": [head, *rows]}, [], {"key": ["order"]}

    def taken(self, problem, s):
        rows = read(problem, "table")
        return [{"order": rows[x["row"] - 2]["order"], "column": x["column"], "after": x["after"]} for x in s["repairs"]]

    def judge(self, problem, answer):
        right = {(str(a["order"]), a["column"]) for a in answer if self.truth.get((str(a["order"]), a["column"])) == a["after"]}
        return [], round(2 * len(right) / (len(answer) + len(self.truth)), 3)


class Energy(Exam):
    name, score = "energy-saver", "cost a year"
    rules = """Lower a yearly electricity bill. readings.csv has the use in each hour of four weeks, and the year is like them: a year is 365/28 times what they come to. Choose one tariff, and any of the measures that cost at most 6,000 together. A tariff's price holds in the hours from `from` up to `to`, on its days, and standing_per_day is paid 365 times. A measure takes saves_percent off the use in its hours on its days, and measures that work in the same hour multiply (20% and 10% leave 72%). Find the choice with the lowest yearly cost, where a measure also counts its cost divided by its years."""
    form = '{"tariff": "Flat", "measures": ["LED lighting"]}'

    def make(self, r):
        base, busy = r.uniform(1, 3), r.uniform(4, 12)
        rows = []
        for h in range(28 * 24):
            at = dt.datetime.combine(MONDAY, dt.time()) + dt.timedelta(hours=h)
            work = at.weekday() < 5 and 8 <= at.hour < 18
            rows.append((at.isoformat(" ")[:16], round((base + busy * work) * r.uniform(0.85, 1.15), 2)))
        day, night = round(r.uniform(0.27, 0.33), 3), round(r.uniform(0.11, 0.19), 3)
        return {
            "readings": [("timestamp", "kwh"), *rows],
            "tariffs": [("tariff", "price", "from", "to", "days", "standing_per_day"), ("Flat", round(r.uniform(0.24, 0.27), 3), "", "", "all", 0.5), ("Day and night", day, "07:00", "23:00", "all", 0.6), ("Day and night", night, "23:00", "07:00", "all", 0.6),
                        ("Weekend", round(day - 0.02, 3), "", "", "weekdays", 0.45), ("Weekend", night, "", "", "weekends", 0.45)],
            "measures": [("measure", "saves_percent", "cost", "years", "from", "to", "days"), ("LED lighting", r.randrange(8, 16), r.randrange(1500, 4500), 12, "08:00", "18:00", "weekdays"), ("Night switch-off", r.randrange(15, 40), r.randrange(300, 2500), 8, "18:00", "08:00", "all"),
                         ("Weekend timer", r.randrange(10, 35), r.randrange(100, 900), 8, "", "", "weekends"), ("New boiler pump", r.randrange(3, 8), r.randrange(500, 3000), 15, "", "", "all")],
        }, ["budget <= 6000"], {}

    def taken(self, problem, s):
        return {"tariff": s["tariff"], "measures": s["measures"]}

    def judge(self, problem, answer):
        measures = {m["measure"]: m for m in read(problem, "measures")}
        chosen, upfront = answer["measures"], sum(float(measures.get(m, {"cost": 0})["cost"]) for m in answer["measures"])
        broken = self.broken(problem, {**answer, "tariffs": [], "unusual": [], "totals": dict.fromkeys(("yearly_cost_now", "yearly_cost", "yearly_saving", "yearly_kwh_now", "yearly_kwh"), 0.0) | {"upfront_cost": upfront}})
        if broken:
            return broken, None

        def holds(row, at):
            first, last = int(row["from"][:2] or 0), int(row["to"][:2] or 24)
            inside = first <= at.hour < last if first < last else at.hour >= first or at.hour < last
            return inside and (row["days"] == "all" or (row["days"] == "weekends") == (at.weekday() > 4))

        prices, money = [t for t in read(problem, "tariffs") if t["tariff"] == answer["tariff"]], 0.0
        for x in read(problem, "readings"):
            at, kwh = dt.datetime.fromisoformat(x["timestamp"]), float(x["kwh"])
            for m in chosen:
                kwh *= 1 - float(measures[m]["saves_percent"]) / 100 * holds(measures[m], at)
            money += kwh * next(float(t["price"]) for t in prices if holds(t, at))
        return [], round(money * 365 / 28 + 365 * float(prices[0]["standing_per_day"]) + sum(float(measures[m]["cost"]) / float(measures[m]["years"]) for m in chosen), 2)


class Incident(Exam):
    name, score, lower = "incident-finder", "right", False
    rules = """Something went wrong in one of these services during the time of metrics.csv, and it may have slowed or broken the services that call it. calls.csv says which service calls which. Name the service in which it began."""
    form = '{"service": "cart"}'

    def make(self, r):
        calls = [("web", "cart"), ("web", "search"), ("cart", "orders"), ("orders", "payment"), ("orders", "stock"), ("search", "stock"), ("payment", "bank")]
        names = ["web", "cart", "search", "orders", "payment", "stock", "bank"]
        self.truth = r.choice(names[1:])
        hurt = {self.truth}
        for _ in names:
            hurt |= {a for a, b in calls if b in hurt}
        usual = {n: (r.uniform(30, 160), r.uniform(10, 45)) for n in names}
        slower, start, rows = r.uniform(40, 90), r.randrange(22, 28), []
        for m in range(45):
            at = (dt.datetime(2026, 3, 12, 14) + dt.timedelta(minutes=m)).isoformat(" ")
            for n in names:
                slow, cpu = usual[n]
                bad = m >= start
                rows += [(at, n, "latency_ms", round(slow * r.uniform(0.9, 1.1) + bad * (n in hurt) * slower * r.uniform(0.8, 1.2), 1)), (at, n, "cpu_percent", round(cpu * r.uniform(0.85, 1.15) * (1.5 if bad and n == self.truth else 1), 1))]
        return {"metrics": [("time", "service", "metric", "value"), *rows], "calls": [("caller", "callee"), *calls]}, [], {}

    def taken(self, problem, s):
        return {"service": s["suspects"][0]["service"]}

    def judge(self, problem, answer):
        return [], float(answer["service"] == self.truth)


class Experiment(Exam):
    name, score, lower = "experiment-analyst", "share right", False
    rules = """Compare group B and group C with group A, for each of the two outcomes: four comparisons. For each give the difference of the averages (the group minus A) to three decimals, and say if it is higher, lower or unclear. Call it higher or lower only if it is significant at 5% in Welch's t-test after Holm's correction over the four comparisons."""
    form = '[{"outcome": "yield", "group": "B", "difference": 1.234, "answer": "higher"}]'

    def make(self, r):
        from scipy.stats import ttest_ind

        while True:
            moves = {(o, g): r.choice((0, 0, 1.6, -1.6)) * s for o, s in (("yield", 3.0), ("water", 8.0)) for g in "BC"}
            rows = [(g, round(r.gauss(30 + moves.get(("yield", g), 0), 3), 1), round(r.gauss(90 + moves.get(("water", g), 0), 8), 1)) for g in "ABC" for _ in range(12)]
            values = {(o, g): [x[i] for x in rows if x[0] == g] for i, o in ((1, "yield"), (2, "water")) for g in "ABC"}
            p = sorted((ttest_ind(values[k], values[k[0], "A"], equal_var=False).pvalue, k) for k in moves)
            held, corrected = 0.0, {}
            for i, (value, k) in enumerate(p):
                held = corrected[k] = max(held, min(1.0, value * (4 - i)))
            # Close calls are left out: two right methods can differ on them.
            if not any(0.01 < v < 0.15 for v in corrected.values()) and min(corrected.values()) < 0.01:
                break
        apart = {k: mean(values[k]) - mean(values[k[0], "A"]) for k in moves}
        self.truth = {k: (apart[k], "unclear" if corrected[k] > 0.05 else "higher" if apart[k] > 0 else "lower") for k in moves}
        r.shuffle(rows)
        return {"measurements": [("group", "yield", "water"), *rows]}, [], {"control": "A"}

    def taken(self, problem, s):
        return [{k: c[k] for k in ("outcome", "group", "difference")} | {"answer": c["answer"] if c["answer"] in ("higher", "lower") else "unclear"} for c in s["comparisons"]]

    def judge(self, problem, answer):
        said = {(a["outcome"], a["group"]): a for a in answer}
        return [], sum(k in said and abs(said[k]["difference"] - d) < 0.002 and said[k]["answer"] == word for k, (d, word) in self.truth.items()) / 4


class Sites(Exam):
    name, score = "site-planner", "average km"
    rules = """Choose which clinics to open. x and y are kilometers, and people go in a straight line to the nearest open clinic. The clinics may cost at most 900 together. Find the choice with the lowest average distance per person, with every place weighted by its people."""
    form = '["Site 1", "Site 4"]'

    def make(self, r):
        spot = lambda: (round(r.uniform(0, 60), 1), round(r.uniform(0, 60), 1))  # noqa: E731
        return {
            "places": [("place", "people", "x", "y"), *((f"Village {i}", r.randrange(100, 5000), *spot()) for i in range(1, 21))],
            "sites": [("site", "cost", "x", "y"), *((f"Site {i}", r.randrange(180, 420), *spot()) for i in range(1, 11))],
        }, ["budget <= 900"], {}

    def taken(self, problem, s):
        return [x["site"] for x in s["open"]]

    def judge(self, problem, answer):
        xy = lambda x: complex(float(x["x"]), float(x["y"]))  # noqa: E731
        sites, places = {s["site"]: s for s in read(problem, "sites")}, read(problem, "places")
        if strange := [a for a in answer if a not in sites] or not answer:
            return [f"unknown sites: {strange}"], None
        cost = sum(int(sites[a]["cost"]) for a in answer)
        ways = sum(int(p["people"]) * min(abs(xy(p) - xy(sites[a])) for a in answer) for p in places)
        return [f"costs {cost}"] if cost > 900 else [], round(ways / sum(int(p["people"]) for p in places), 3)


class Spending(Exam):
    name, score, lower = "spending-review", "F1", False
    kinds = ("split", "repeated", "one_bid", "over_cost", "late")
    rules = """Go through a town's purchases and projects as of 2025-12-31. List every case of these kinds, and nothing else:
- split: two or more purchases, each below 25,000, by one buyer from one supplier within 30 days, that come to 25,000 or more together (all their contract numbers in one item)
- repeated: two contracts that are alike in supplier, buyer, date, amount and description, whatever the case and punctuation of the supplier's name (both contract numbers)
- one_bid: a contract with one bid (its number)
- over_cost: a project whose actual cost is more than 10% above plan (its name)
- late: a project that ended more than 30 days after its planned end, or is unfinished more than 30 days after it (its name)"""
    form = '[{"kind": "split", "ids": ["C-1003", "C-1010"]}, {"kind": "late", "ids": ["Library roof"]}]'

    def make(self, r):
        suppliers, buyers = ["Hill & Sons", "Norton Ltd", "Bright Works", "Oakley Group", "Tern Supplies", "Marsh, Inc."], ["Schools", "Roads", "Parks", "Library"]
        day = lambda first=0: (dt.date(2025, 1, 6) + dt.timedelta(first or r.randrange(330))).isoformat()  # noqa: E731
        # Ordinary purchases are far below the limit or above it, so that no split comes about by chance.
        rows = [[r.choice(suppliers), r.choice(buyers), day(), r.choice((r.randrange(200, 1500), r.randrange(25_000, 90_000))), r.choice((2, 3, 4, 5)), r.choice(("paint", "repairs", "desks", "survey", "planting"))] for _ in range(44)]
        marks = [None] * 44
        for i in r.sample(range(44), 3):
            rows[i][4], marks[i] = 1, ("one_bid", i)
        # Two pairs that do no other business, so that it is clear which purchases belong to a split.
        pairs = r.sample(sorted(set(itertools.product(suppliers, buyers)) - {(x[0], x[1]) for x in rows}), 2)
        for n, (who, by) in zip((2, 3), pairs):
            first = r.randrange(1, 300)
            for _ in range(n):
                rows.append([who, by, day(first + r.randrange(25)), r.randrange(25_000 // n + 500, 24_500), 3, "materials"])
                marks.append(("split", n))
        i = r.choice([i for i in range(44) if marks[i] is None])
        rows.append([rows[i][0].upper().replace(",", ""), *rows[i][1:]])
        marks[i] = ("repeated", 0)
        marks.append(("repeated", 0))
        order = list(range(len(rows)))
        r.shuffle(order)
        found, contracts = defaultdict(set), []
        for at, i in enumerate(order):
            contracts.append((f"C-{1001 + at}", *rows[i]))
            if marks[i]:
                found[marks[i]].add(f"C-{1001 + at}")
        self.truth = {(kind, frozenset(ids)) for (kind, _), ids in found.items()}
        names, projects = ["Library roof", "Harbor steps", "Mill bridge", "Park lights", "School gym", "Bus shelter", "Town pool", "Fire station"], []
        costly, slow = r.sample(names, 2), r.sample(names, 2)
        for n in names:
            planned, end = r.randrange(100, 900) * 1000, dt.date(2025, r.randrange(3, 11), 15)
            projects.append((n, planned, round(planned * (r.uniform(1.13, 1.4) if n in costly else r.uniform(0.9, 1.08))), end.isoformat(), (end + dt.timedelta(r.randrange(35, 45) if n in slow else r.randrange(-20, 26))).isoformat()))
        self.truth |= {("over_cost", frozenset([n])) for n in costly} | {("late", frozenset([n])) for n in slow}
        return {"contracts": [("contract", "supplier", "buyer", "date", "amount", "bids", "description"), *contracts], "projects": [("project", "planned_cost", "actual_cost", "planned_end", "actual_end"), *projects]}, [], {"tender_limit": 25000, "today": "2025-12-31"}

    def taken(self, problem, s):
        contracts, projects = read(problem, "contracts"), read(problem, "projects")
        return [{"kind": q["kind"], "ids": [contracts[n - 2]["contract"] for n in q["contract_lines"]] or [projects[n - 2]["project"] for n in q["project_lines"]]} for q in s["questions"] if q["kind"] in self.kinds]

    def judge(self, problem, answer):
        said = [(a["kind"], frozenset(a["ids"])) for a in answer]
        return [], round(2 * len(set(said) & self.truth) / (len(said) + len(self.truth)), 3)


EXAMS = {e.name: e for e in (Stock, Roster, Routes, Plan, School, Quality, Energy, Incident, Experiment, Sites, Spending)}


def answer_in(text: str):
    """The last JSON block. Without one, None."""
    for block in reversed(re.findall(r"```(?:json)?\s*\n(.*?)```", text, re.S)):
        try:
            return json.loads(block)
        except ValueError:
            continue
    return None


def one(job: tuple[str, str, int]) -> dict:
    who, name, seed = job
    exam, row = EXAMS[name](), {"solver": name, "case": seed, "by": who}
    with tempfile.TemporaryDirectory() as folder:
        tables, constraints, parameters = exam.make(random.Random(seed))
        for role, rows in tables.items():
            with open(f"{folder}/{role}.csv", "w", newline="", encoding="utf-8") as f:
                csv.writer(f, lineterminator="\n").writerows(rows)
        problem = Problem(datasets={role: f"{folder}/{role}.csv" for role in tables}, constraints=constraints, parameters=parameters)
        began, usage, text = time.perf_counter(), {}, ""
        if who == "solver":
            result = Solver.load(name).solve(problem, time_limit=10)
            answer = exam.taken(problem, result.solution) if result.solution else None
            row["ended"] = result.status
        else:
            text, usage, row["ended"] = ask(who, exam.rules + "".join(f"\n\n{role}.csv\n{Path(folder, role + '.csv').read_text()}" for role in tables) + END + exam.form)
            answer = answer_in(text)
        row["seconds"] = round(time.perf_counter() - began, 1)
        try:
            broken, score = exam.judge(problem, answer) if answer is not None else ([], None)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
            broken, score = [f"not in the form asked for: {type(e).__name__} {e}"], None
    return {**row, "answered": answer is not None, "broken": broken, "score": score if not broken else None, "tokens": usage.get("total_tokens", 0), "cost_usd": round(usage.get("cost") or 0, 4), "text": text}


def total(rows: list[dict], name: str) -> dict:
    """Scores are compared over the cases in which the model kept every rule."""
    mine, its = ({r["case"]: r for r in rows if r["solver"] == name and (r["by"] == "solver") == s} for s in (True, False))
    both = [c for c in its if its[c]["score"] is not None and mine[c]["score"] is not None]
    average = lambda some: round(mean(some[c]["score"] for c in both), 3) if both else None  # noqa: E731
    ahead = Counter("same" if abs(mine[c]["score"] - its[c]["score"]) < 1e-6 else "solver" if (mine[c]["score"] < its[c]["score"]) == EXAMS[name].lower else "model" for c in both)
    return {
        "solver": name, "cases": len(its), "model_answered": sum(r["answered"] for r in its.values()), "model_kept_the_rules": sum(r["answered"] and not r["broken"] for r in its.values()), "solver_kept_the_rules": sum(r["answered"] and not r["broken"] for r in mine.values()),
        "measure": EXAMS[name].score, "better": "lower" if EXAMS[name].lower else "higher", "solver_score": average(mine), "model_score": average(its), "solver_ahead": ahead["solver"], "same": ahead["same"], "model_ahead": ahead["model"],
        "solver_seconds": round(mean(r["seconds"] for r in mine.values()), 1), "model_seconds": round(mean(r["seconds"] for r in its.values()), 1), "model_cost_usd": round(mean(r["cost_usd"] for r in its.values()), 4),
    }


if __name__ == "__main__":
    out, model, *only = sys.argv[1:]
    names = only or list(EXAMS)
    # The solvers use every core, so they go one at a time, apart from the model's calls.
    rows = [one(("solver", name, seed)) for name in names for seed in SEEDS]
    if model != "none":
        with ThreadPoolExecutor(max_workers=8) as pool:
            rows += pool.map(one, [(model, name, seed) for name in names for seed in SEEDS])
        totals = [total(rows, name) for name in names]
        print(table(totals))
        texts = {f"{r['solver']} {r['case']}": r["text"] for r in rows if r["text"]}
        Path(out).with_suffix(".answers.txt").write_text("\n\n".join(f"######## {k}\n{v}" for k, v in texts.items()), "utf-8")
        Path(out).write_text(json.dumps({"model": model, "cost_usd": round(sum(r["cost_usd"] for r in rows), 3), "solvers": totals, "cases": [{k: v for k, v in r.items() if k != "text"} for r in rows]}, indent=2) + "\n", "utf-8")
    else:
        print(table([{k: str(v)[:90] for k, v in r.items() if k not in ("text", "by", "tokens", "cost_usd")} for r in rows]))
