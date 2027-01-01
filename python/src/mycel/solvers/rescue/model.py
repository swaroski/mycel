"""Pick-up and delivery rounds. Taking donations out and putting them back finds good ones.
Column generation finds more and proves how good they are: a linear program chooses among
rounds, and a search over partial rounds looks for the ones it still lacks."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field, replace

import numpy as np

from mycel.compute import LinearModel

MINUTE = 0.01  # kg that one minute of driving weighs, so that food always comes first
SHORT = 100.0  # what missing a hard limit by one kg costs inside the model
NARROW, WIDE, APART = 300, 25_000, 8_000  # partial rounds kept per step, in a quick look, in a proof and at the end
MOST_ROUNDS = 2_000  # given to the last choice in whole numbers
TURNS, PATIENCE = 2000, 2  # of taking donations out and putting them back, and how many times that without a better plan
WORSE = 0.08  # of all food, the most that one turn may lose


@dataclass
class Day:
    """Places are numbered donors first, then charities, then the kinds of vans."""

    way: list[list[int]]
    kg: list[float]
    ready: list[int]
    until: list[int]  # last pick-up
    latest: list[list[int]]  # last arrival of a donation at a charity
    opens: list[int]
    fair: list[float]  # share of the food each charity should get
    room: list[float]
    vans: list[tuple[float, int, int, int]]  # room, start, end and how many are alike
    stop: int
    weight: float  # what a kg at the wrong charity costs, against one that is wasted
    least: float | None = None
    wasted: float | None = None

    def __post_init__(self) -> None:
        from scipy.sparse.csgraph import floyd_warshall

        # A detour can be quicker in a travel file, and only this lower bound may rule a round out.
        self.quickest = floyd_warshall(np.array(self.way, float) + 1e-9).round().astype(int).tolist()


@dataclass
class Round:
    kind: int
    pairs: tuple[tuple[int, int], ...]
    minutes: int
    steps: list[tuple[int, int]] = field(default_factory=list)  # a donation and a charity, or -1 to pick it up


@dataclass
class Plan:
    rounds: list[Round]
    cost: float
    bound: float | None  # none when the search was cut short
    short: float  # kg by which the hard limits are missed
    late: bool


def search(day: Day, kind: int, price: np.ndarray, base: float, width: int, worst: float, apart: bool, ends: float) -> tuple[list[Round], bool]:
    """Rounds for one kind of van that cost at most `worst` at these prices. Of two partial
    rounds with the same food done and on board, one that is later and dearer is dropped.
    With `apart`, only if every donation also went to the same charity."""
    n, (room, start, end, _) = len(day.kg), day.vans[kind]
    home, costs = n + len(day.opens) + kind, price.tolist()
    cheapest = [min(row) for row in costs]
    # place, arrived, free again, on board, done, load, cost, minutes, what went where, step before, last step
    layer = [(home, start, start, 0, 0, 0.0, base, 0, (), None, None)]
    found, whole = [], True
    while layer:
        kept: dict = {}
        for label in layer:
            if time.monotonic() > ends:
                return [r for _, r in found], False
            at, arrived, free, aboard, done, load, cost, minutes, where, _, _ = label
            ways = day.way[at]
            moves = []
            for i in range(n):
                bit = 1 << i
                if aboard & bit:
                    for c, last in enumerate(day.latest[i]):
                        here = at == n + c
                        come = arrived if here else max(free + ways[n + c], day.opens[c])
                        if come <= last:
                            moves.append((n + c, come, free if here else come + day.stop, aboard ^ bit, done | bit, load - day.kg[i], cost + costs[i][c] + (0 if here else MINUTE * ways[n + c]), minutes + (0 if here else ways[n + c]), (*where, (i, c)), label, (i, c)))
                elif not done & bit and cheapest[i] <= max(worst, 0) + 1 and load + day.kg[i] <= room + 1e-9:
                    come = max(free + ways[i], day.ready[i])
                    if come <= day.until[i]:
                        moves.append((i, come, come + day.stop, aboard | bit, done, load + day.kg[i], cost + MINUTE * ways[i], minutes + ways[i], where, label, (i, -1)))
            for m in moves:
                to, free, hope, fits = m[0], m[2], m[6], m[2] <= end
                near = day.quickest[to]
                for i in range(n):
                    if m[3] >> i & 1:
                        hope += cheapest[i]
                        fits &= any(m[1 if to == n + c else 2] + near[n + c] <= last for c, last in enumerate(day.latest[i]))
                    elif not m[4] >> i & 1 and free + near[i] <= day.until[i] and cheapest[i] < 0:
                        hope += cheapest[i]
                if not fits or hope > worst:
                    continue
                key = (m[0], m[3], m[4], tuple(sorted(m[8])) if apart else 0)
                rivals = kept.setdefault(key, [])
                if any(r[1] <= m[1] and r[2] <= m[2] and r[6] <= m[6] + 1e-12 for r in rivals):
                    continue
                rivals[:] = [r for r in rivals if not (m[1] <= r[1] and m[2] <= r[2] and m[6] <= r[6])] + [m]
        layer = [m for rivals in kept.values() for m in rivals]
        if len(layer) > width:
            whole = False
            layer = sorted(layer, key=lambda m: m[6] + sum(cheapest[i] for i in range(n) if m[3] >> i & 1))[:width]
        for m in layer:
            back = day.way[m[0]][home]
            if not m[3] and m[2] + back <= end and m[6] + MINUTE * back <= worst:
                steps, label = [], m
                while label[9] is not None:
                    steps.append(label[10])
                    label = label[9]
                found.append((m[6] + MINUTE * back, Round(kind, tuple(sorted(m[8])), m[7] + back, steps[::-1])))
    return [r for _, r in sorted(found, key=lambda f: (f[0], f[1].pairs))], whole


class Master:
    """Which rounds to drive. Rows: vans, donations, food in the wrong place, room and the hard limits."""

    def __init__(self, day: Day):
        k, n, c = len(day.vans), len(day.kg), len(day.opens)
        self.day, self.total = day, sum(day.kg)
        fair, kg = np.array(day.fair), np.array(day.kg)
        apart = kg[:, None, None] * (fair[None, None, :] - np.eye(c)[None])  # of donation i at charity j, how much charity l then lacks
        blocks = [np.zeros((n, c, k)), np.repeat(np.eye(n)[:, None], c, axis=1), apart, kg[:, None, None] * np.eye(c)[None]]
        limit = [[v[3] for v in day.vans], [1.0] * n, [0.0] * c, [min(r, self.total) for r in day.room]]
        extra = [np.zeros((c, k + n)), -np.eye(c), np.zeros((c, c))]
        cost = [day.weight] * c
        if day.least is not None:
            blocks.append(kg[:, None, None] * (day.least * fair[None, None, :] - np.eye(c)[None]))
            limit.append([0.0] * c)
        if day.wasted is not None:
            blocks.append(np.broadcast_to(-kg[:, None, None], (n, c, 1)))
            limit.append([day.wasted - self.total])
        hard = sum(len(v) for v in limit[4:])
        self.pair, self.limit = np.concatenate(blocks, axis=2), np.concatenate([np.array(v, float) for v in limit])
        self.extra = np.vstack([np.hstack([*extra, np.zeros((c, hard))]), np.hstack([np.zeros((hard, k + n + 2 * c)), -np.eye(hard)])])
        self.extra_cost, self.hard = np.array(cost + [SHORT] * hard), hard
        self.pool: dict[tuple, Round] = {}

    def add(self, rounds: list[Round]) -> int:
        before = len(self.pool)
        for r in rounds:
            old = self.pool.get((r.kind, r.pairs))
            if old is None or r.minutes < old.minutes:
                self.pool[r.kind, r.pairs] = r
        return len(self.pool) - before

    def table(self, fixed: list[Round]) -> tuple[list[Round], np.ndarray, np.ndarray, np.ndarray, float]:
        """The rounds that go with those in `fixed`, their rows and costs, and what `fixed` leaves of the limits."""
        gone = {i for r in fixed for i, _ in r.pairs}
        free = [r for r in self.pool.values() if not any(i in gone for i, _ in r.pairs)]
        rows = np.zeros((len(fixed) + len(free), len(self.limit)))
        for row, r in zip(rows, [*fixed, *free]):
            row[r.kind] = 1
            for i, c in r.pairs:
                row += self.pair[i, c]
        cost = np.array([MINUTE * r.minutes - sum(self.day.kg[i] for i, _ in r.pairs) for r in [*fixed, *free]])
        n = len(fixed)
        return free, np.vstack([rows[n:], self.extra]), np.concatenate([cost[n:], self.extra_cost]), self.limit - rows[:n].sum(axis=0), self.total + float(cost[:n].sum())

    def relaxed(self, fixed: list[Round]) -> tuple[float, np.ndarray]:
        """The least cost with parts of rounds allowed, and the price of every limit."""
        from scipy.optimize import linprog

        _, rows, cost, limit, base = self.table(fixed)
        found = linprog(cost, A_ub=rows.T, b_ub=limit, method="highs")
        return base + found.fun, found.ineqlin.marginals

    def price(self, y: np.ndarray, fixed: list[Round]) -> np.ndarray:
        price = -np.array(self.day.kg)[:, None] - self.pair @ y
        price[[i for r in fixed for i, _ in r.pairs]] = 1e9
        return price

    def whole(self, seconds: float, fixed: list[Round], y: np.ndarray, within: float) -> tuple[Plan, bool]:
        """The best choice among the rounds with a price up to `within`, and whether that is certain."""
        rounds, rows, cost, limit, base = self.table(fixed)
        dear = cost - rows @ y
        dear[len(rounds) :] = -np.inf
        keep = np.sort(np.argsort(dear, kind="stable")[: MOST_ROUNDS + len(self.extra)])
        sure, keep = len(keep) == len(dear), keep[dear[keep] <= within]
        rows, cost, rounds = rows[keep], cost[keep], [rounds[j] for j in keep if j < len(rounds)]
        m = LinearModel()
        for j, c in enumerate(cost):
            m.var(high=self.day.vans[rounds[j].kind][3] if j < len(rounds) else self.total * 2 + 1, cost=float(c), integer=j < len(rounds))
        for i, most in enumerate(limit):
            m.add({int(j): float(rows[j, i]) for j in np.flatnonzero(rows[:, i])}, high=float(most))
        found = m.solve(seconds=max(seconds, 0.5))
        if not found.values:
            return Plan([], float("inf"), None, 0.0, True), False
        chosen = [*fixed, *(r for r, x in zip(rounds, found.values) for _ in range(round(x)))]
        return Plan(chosen, base + found.objective, None, sum(found.values[len(cost) - self.hard :]) if self.hard else 0.0, found.status != "optimal"), sure


class Swaps:
    """Takes a few donations out of the rounds and puts them back where they cost least, again and again."""

    def __init__(self, day: Day, seed: int):
        self.day, self.luck, self.total = day, random.Random(seed), sum(day.kg)

    def step(self, kind: int, state: tuple, step: tuple[int, int]) -> tuple | None:
        """Where a van is after one more stop: place, arrived, free again, load, minutes. None if it comes too late."""
        day, (at, arrived, free, load, minutes), (i, c) = self.day, state, step
        to = i if c < 0 else len(day.kg) + c
        if to != at or c < 0:
            way = day.way[at][to]
            arrived = max(free + way, day.ready[i] if c < 0 else day.opens[c])
            at, free, minutes = to, arrived + day.stop, minutes + way
        load += day.kg[i] if c < 0 else -day.kg[i]
        fits = arrived <= (day.until[i] if c < 0 else day.latest[i][c]) and load <= day.vans[kind][0] + 1e-9
        return (at, arrived, free, load, minutes) if fits else None

    def drive(self, kind: int, state: tuple | None, steps: list[tuple[int, int]]) -> int | None:
        for s in steps:
            state = state and self.step(kind, state, s)
        if state is None:
            return None
        home = len(self.day.kg) + len(self.day.opens) + kind
        back = self.day.way[state[0]][home]
        return state[4] + back if state[2] + back <= self.day.vans[kind][2] else None

    def food(self, got: list[float]) -> float:
        """What this split of the food costs, without the driving."""
        day, saved = self.day, sum(got)
        cost = self.total - saved + day.weight * sum(max(0.0, f * saved - g) for f, g in zip(day.fair, got))
        cost += SHORT * sum(max(0.0, (day.least or 0) * f * saved - g) for f, g in zip(day.fair, got))
        return cost + SHORT * max(0.0, self.total - saved - day.wasted) if day.wasted is not None else cost

    def rest(self, kind: int, steps: list[tuple[int, int]]) -> list[tuple[int, int, int, float]]:
        """From every step on: its place, when it opens, the last arrival that keeps the rest in time, and the minutes left."""
        day, n = self.day, len(self.day.kg)
        after = (n + len(day.opens) + kind, 0, day.vans[kind][2], 0)
        out = [after]
        for i, c in reversed(steps):
            at = i if c < 0 else n + c
            last = day.until[i] if c < 0 else day.latest[i][c]
            if after[0] == at:
                after = at, after[1], min(last, after[2]), after[3]
            else:
                way = day.way[at][after[0]]
                after = at, day.ready[i] if c < 0 else day.opens[c], min(last, after[2] - day.stop - way), after[3] + way
            out.append(after)
        return out[::-1]

    def insert(self, vans: list[tuple[int, list]], got: list[float], i: int) -> None:
        day, now = self.day, self.food(got)
        n, best, where = len(day.kg), -1e-9, None
        gain = sorted((self.food([*got[:c], g + day.kg[i], *got[c + 1 :]]) - now, c) for c, g in enumerate(got) if g + day.kg[i] <= day.room[c] + 1e-9)
        for v, (kind, steps) in enumerate(vans):
            if not steps and (kind, []) in vans[:v]:
                continue
            state, rest = self.home(kind), self.rest(kind, steps)
            before = self.drive(kind, state, steps)
            for p in range(len(steps) + 1):
                picked = self.step(kind, state, (i, -1))
                for q in range(p, len(steps) + 1):
                    if picked is None:
                        break
                    to, opens, last, left = rest[q]
                    for more, c in gain:
                        if more >= best:
                            break
                        there = self.step(kind, picked, (i, c))
                        if there is None:
                            continue
                        way = day.way[n + c][to]
                        if (there[1] if to == n + c else max(there[2] + way, opens)) <= last and more + MINUTE * (there[4] + way + left - before) < best:
                            best, where = more + MINUTE * (there[4] + way + left - before), (v, p, q, c)
                    picked = self.step(kind, picked, steps[q]) if q < len(steps) else None
                if p < len(steps):
                    state = self.step(kind, state, steps[p])
        if where:
            v, p, q, c = where
            kind, steps = vans[v]
            vans[v] = kind, [*steps[:p], (i, -1), *steps[p:q], (i, c), *steps[q:]]
            got[c] += day.kg[i]

    def run(self, rounds: list[Round], ends: float) -> tuple[list[list[Round]], bool]:
        """The rounds after every step that was better, the best last, and whether time ran out."""
        day, n = self.day, len(self.day.kg)
        vans = [(r.kind, r.steps) for r in rounds]
        vans += [(k, []) for k, v in enumerate(day.vans) for _ in range(v[3] - sum(r.kind == k for r in rounds))]
        best, now, kept, turn, last = float("inf"), (float("inf"), vans), [], 0, 0
        while turn < last + PATIENCE * TURNS:
            if time.monotonic() > ends:
                return kept, True
            _, vans = now
            inside = [i for _, steps in vans for i, c in steps if c < 0]
            many = self.luck.randint(1, max(5, len(inside) // 3))
            if not turn:
                out = set()
            elif inside and self.luck.random() < 0.5:  # some that are fetched one after another
                first = self.luck.randrange(len(inside))
                out = set(inside[first : first + many])
            else:
                out = set(self.luck.sample(range(n), min(n, many)))
            vans = [(k, [s for s in steps if s[0] not in out]) for k, steps in vans]
            # Without a stop on the way, a file with its own travel times can make a round too long.
            vans = [(k, s if self.drive(k, self.home(k), s) is not None else []) for k, s in vans]
            got, there = [0.0] * len(day.opens), {i for _, steps in vans for i, _ in steps}
            for _, steps in vans:
                for i, c in steps:
                    got[c] += day.kg[i] if c >= 0 else 0.0
            missing = [i for i in range(n) if i not in there]
            self.luck.shuffle(missing)
            for i in missing:
                self.insert(vans, got, i)
            minutes = [self.drive(k, self.home(k), s) or 0 for k, s in vans]
            cost = self.food(got) + MINUTE * sum(minutes)
            # A worse plan is fine at first, and less and less so. Then it starts again.
            worse = WORSE * self.total * (1 - turn % TURNS / TURNS)
            if cost < now[0] + worse * self.luck.random():
                now = cost, vans
            turn += 1
            if cost < best - 1e-9:
                best, last = cost, turn
                kept.append([Round(k, tuple(sorted(s for s in steps if s[1] >= 0)), m, steps) for (k, steps), m in zip(vans, minutes) if steps])
        return kept, False

    def home(self, kind: int) -> tuple:
        start = self.day.vans[kind][1]
        return len(self.day.kg) + len(self.day.opens) + kind, start, start, 0.0, 0


def plan(day: Day, seconds: float, known: list[Round], seed: int) -> Plan:
    """The best rounds, starting from those of a plan that is `known`."""
    narrow = max(20, min(NARROW, 40_000 // len(day.kg) ** 2))
    began, master, width, bound = time.monotonic(), Master(day), narrow, None
    until = lambda share: began + seconds * share  # noqa: E731
    better, late = Swaps(day, seed).run(known, until(0.4))
    for rounds in [known, *better]:
        master.add(rounds)
    while time.monotonic() < until(0.7):
        low, y = master.relaxed([])
        fresh, all_seen = 0, True
        for k in range(len(day.vans)):
            rounds, seen = search(day, k, master.price(y, []), -float(y[k]), width, -1e-7, False, until(0.7))
            fresh += master.add(rounds[:150])
            all_seen &= seen
        if fresh:
            width = narrow
        elif all_seen:
            bound = low
            break
        elif width < WIDE:
            width = min(WIDE, width * 9)
        else:
            break
    late |= time.monotonic() > until(0.7)
    y = master.relaxed([])[1]
    best = min((master.whole(seconds * 0.1, start, y, float("inf"))[0] for start in ([], (better or [known])[-1])), key=lambda p: p.cost)
    late |= best.late
    share = 0.25
    while bound is not None and best.cost - bound > 1e-6 and share <= 1 and not late:
        # A plan at most this much dearer than the bound is made only of rounds whose price is within it.
        within, seen = (best.cost - bound) * share + 1e-6, True
        for k in range(len(day.vans)):
            more, all_of = search(day, k, master.price(y, []), -float(y[k]), APART, within, True, until(0.9))
            master.add(more)
            seen &= all_of
        found, sure = master.whole(until(1) - time.monotonic(), [], y, within)
        best = found if found.cost < best.cost - 1e-9 else best
        late |= found.late or time.monotonic() > until(0.9)
        if not (seen and sure):
            break
        if best.cost - bound <= within and not found.late:
            bound = best.cost
        share *= 2
    return replace(best, bound=bound, late=late)
