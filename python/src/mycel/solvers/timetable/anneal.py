"""Simulated annealing for timetables too large to solve at once. The model runs
this file as a program, several at a time: it reads a school as JSON, and writes
the best timetable it met.

Every timetable on the way keeps all rules. A lesson that moves pushes the ones it
clashes with to the period it came from, and those may push others in turn (a
Kempe chain)."""

from __future__ import annotations

import json
import math
import random
import sys
import time

# Chosen on comp02, comp03, comp06, comp08 and comp20 of the 2007 competition, which the benchmark leaves out.
HOT, COLD, LONGEST = 3.0, 0.07, 7


def anneal(school: dict, seconds: float, seed: int) -> tuple[float, list[list[tuple[int, int]]]]:
    """The lowest penalty met, and the period and room of every lesson in it."""
    r = random.Random(seed)
    rnd = r.random
    length, at, seat, can, open_, need = (school[k] for k in ("periods", "at", "seat", "can", "open", "min_days"))
    short, change, most = school["day_short"], school["room_change"], school["per_day"]
    count, week = len(at), len(open_)
    ways = range(len(open_[0]))
    fits = [[k for k in ways if row[k] is not None] for row in seat]
    day, bit = [p // length for p in range(week)], [1 << p % length for p in range(week)]
    days = week // length

    # What a day costs a class or teacher, for each set of busy periods.
    clash, member, busy, price = [1 << i for i in range(count)], [[] for _ in at], [], []
    tables = [_day_costs(length, gap, alone) for gap, alone in school["kinds"]]
    for its, kind in school["groups"]:
        mask = sum(1 << i for i in its)
        for i in its:
            clash[i] |= mask
            if any(tables[kind]):
                member[i].append(len(busy))
        if any(tables[kind]):
            busy.append([0] * days)
            price.append(tables[kind])

    grid, here = [[-1 for _ in ways] for _ in range(week)], [0] * week
    on, uses = [[0] * days for _ in at], [[0 for _ in ways] for _ in at]
    lessons, index = [], {}
    for i, its in enumerate(at):
        for p, k in its:
            index[p, i] = len(lessons)
            lessons.append((i, p, k))
            grid[p][k] = i
            here[p] |= 1 << i
            on[i][day[p]] += 1
            uses[i][k] += 1
            for g in member[i]:
                busy[g][day[p]] |= bit[p]

    now = best = school["penalty"]
    keep, total = list(lessons), len(lessons)
    began, temperature, tries = time.monotonic(), HOT, 0
    while total:
        if not tries & 255:
            share = (time.monotonic() - began) / seconds
            if share >= 1 or best <= school["bound"]:
                break
            temperature = HOT * (COLD / HOT) ** share
        tries += 1
        i, p, k = lessons[int(rnd() * total)]
        to = p if rnd() < 0.2 else int(rnd() * week)
        room = fits[i][int(rnd() * len(fits[i]))]

        # (course, from period, from room, to period, to room)
        if to == p:
            if room == k or not open_[p][room]:
                continue
            moved = [(i, p, k, p, room)]
            other = grid[p][room]
            if other >= 0:
                if seat[other][k] is None:
                    continue
                moved.append((other, p, room, p, k))
        else:
            if rnd() < 0.5 and grid[to][k] < 0:
                room = k
            if not can[i][to] or not open_[to][room] or here[to] >> i & 1:
                continue
            moved, seen = [(i, p, k, to, room)], {(i, p)}
            other = grid[to][room]
            if other >= 0:
                if here[p] >> other & 1 or not can[other][p] or seat[other][k] is None:
                    continue
                moved.append((other, to, room, p, k))
                seen.add((other, to))
            whole = _chain(moved, seen, clash, here, grid, can, open_)
            if not whole or len(moved) > 2 and len({m[3:] for m in moved}) < len(moved):
                continue

        old = new = 0
        if to != p:
            touched = {g for m in moved for g in member[m[0]]}
            a, b = day[p], day[to]
            for g in touched:
                old += price[g][busy[g][a]] + (price[g][busy[g][b]] if a != b else 0)
            for x, start, _, end, _ in moved:
                if a != b:
                    mine = on[x]
                    old += short * max(0, need[x] - days + mine.count(0))
                    mine[day[start]] -= 1
                    mine[day[end]] += 1
                    new += short * max(0, need[x] - days + mine.count(0))
                    if mine[day[end]] > most:
                        new = math.inf
                for g in member[x]:
                    busy[g][day[start]] ^= bit[start]
                    busy[g][day[end]] ^= bit[end]
            for g in touched:
                new += price[g][busy[g][a]] + (price[g][busy[g][b]] if a != b else 0)
        for x, _, was, _, will in moved:
            if was != will:
                mine = uses[x]
                old += seat[x][was]
                new += seat[x][will]
                mine[was] -= 1
                old += 0 if mine[was] else change
                new += 0 if mine[will] else change
                mine[will] += 1

        if new <= old or rnd() < math.exp((old - new) / temperature):
            numbers = [index.pop((m[1], m[0])) for m in moved]
            for x, start, was, _, _ in moved:
                grid[start][was] = -1
                here[start] ^= 1 << x
            for n, (x, _, _, end, will) in zip(numbers, moved):
                grid[end][will] = x
                here[end] |= 1 << x
                index[end, x] = n
                lessons[n] = (x, end, will)
            now += new - old
            if now < best:
                best, keep = now, list(lessons)
            continue
        for x, start, was, end, will in moved:
            uses[x][was] += 1
            uses[x][will] -= 1
            if to != p:
                on[x][day[start]] += 1
                on[x][day[end]] -= 1
                for g in member[x]:
                    busy[g][day[start]] ^= bit[start]
                    busy[g][day[end]] ^= bit[end]

    out: list[list[tuple[int, int]]] = [[] for _ in at]
    for i, p, k in keep:
        out[i].append((p, k))
    return best, out


def _day_costs(length: int, gap: int, alone: int) -> list[int]:
    out = []
    for mask in range(1 << length):
        on = [k for k in range(length) if mask >> k & 1]
        holes = on[-1] - on[0] + 1 - len(on) if on else 0
        out.append(gap * holes + alone * sum(k - 1 not in on and k + 1 not in on for k in on))
    return out


def _chain(moved: list, seen: set, clash: list, here: list, grid: list, can: list, open_: list) -> bool:
    """Adds every lesson that has to give way. False when one cannot."""
    for x, start, _, end, room in moved:  # grows on the way
        hits = clash[x] & here[end]
        if grid[end][room] >= 0:
            hits |= 1 << grid[end][room]
        while hits:
            y = (hits & -hits).bit_length() - 1
            hits &= hits - 1
            if (y, end) in seen:
                continue
            k = grid[end].index(y)
            if len(moved) > LONGEST or here[start] >> y & 1 or not can[y][start] or not open_[start][k]:
                return False
            moved.append((y, end, k, start, k))
            seen.add((y, end))
    return True


if __name__ == "__main__":
    json.dump(anneal(json.load(sys.stdin), float(sys.argv[1]), int(sys.argv[2]))[1], sys.stdout)
