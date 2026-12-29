"""Finds what is wrong in a table and proposes a repair for each cell, with the
reason. It learns the rules from the table itself and uses no model."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median

MISSING = {"n/a", "na", "null", "none", "nan", "-", "--", "?", "unknown", "missing", "#n/a", "nil"}
WORDS = {"na", "nan", "none", "nil", "missing", "unknown"}  # a film can be called Unknown and a person Nan, so one is not enough
NUMBER = re.compile(r"^([-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[-+]?\.\d+)\s*([^\d\s,.][^\d]*)?$")
FEW, MANY = 2, 5  # seen this often or less is rare; this often or more is established
STRONG = 0.8  # how much better than chance a rule must be before it replaces a value


@dataclass
class Repair:
    row: int
    column: str
    before: str
    after: str
    kind: str
    reason: str
    confidence: str  # certain (only how it is written), likely, or uncertain
    basis: str = ""  # for `agrees`, the column whose value decides


@dataclass
class Rule:
    """The value of `by` nearly always decides the value of `then`."""

    by: str
    then: str
    holds: float
    lift: float


@dataclass
class Cleaned:
    rows: list[dict[str, str]]
    repairs: dict[tuple[int, str], Repair] = field(default_factory=dict)
    rules: list[Rule] = field(default_factory=list)
    flags: dict[tuple[int, str], str] = field(default_factory=dict)  # doubtful, and left as it is


def shape(value: str) -> str:
    """`6:55 a.m.` as `9:9 a.a.`: what kind of character stands where."""
    return re.sub(r"[^\W\d_]+", "a", re.sub(r"\d+", "9", value))


def distance(a: str, b: str, most: int) -> int:
    """Changes needed to turn one into the other, or `most` + 1 when it is more."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row = row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(last[j] + 1, row[-1] + 1, last[j - 1] + (x != y)))
        if min(row) > most:
            return most + 1
    return row[-1]


def plain(number: str) -> str:
    text = number.replace(",", "").lstrip("+")
    if len(text) > 16 and "." in text:
        text = f"{float(text):.12f}"  # 0.052000000000000005 is how a computer writes 0.052
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" + text if text.startswith(".") else text or "0"


def digits_kept(before: str, after: str) -> bool:
    """Whether every digit that `before` still has is in its place in `after`.
    37 and 38 are two values, and 3x is a spoiled one."""
    if len(before) == len(after):
        return all(x == y or not (x.isdigit() and y.isdigit()) for x, y in zip(before, after))
    return not any(c.isdigit() for c in before + after)


def slip(a: str, b: str) -> int | None:
    """How far a spoiled `a` is from `b`, or None when they are two different things."""
    if a == b or not digits_kept(a, b):
        return None
    mine, theirs = re.split(r"[\W_]+", a), re.split(r"[\W_]+", b)
    if len(mine) != len(theirs):
        most = max(1, len(a) // 6)
        d = distance(a, b, most)
        return d if d <= most else None
    total = 0
    for x, y in zip(mine, theirs):
        most = max(1, len(x) // 4)  # Romero is two letters from Robert
        d = distance(x, y, most) if x != y else 0
        if d > most:
            return None
        total += d
    return total


class Cleaner:
    def __init__(self, rows: list[dict[str, str]], columns: list[str], locked: frozenset[str] = frozenset()):
        self.columns = columns
        self.locked = locked  # judged like any other column, and never changed
        self.out = Cleaned([dict(r) for r in rows])
        self.first = rows

    def put(self, row: int, column: str, after: str, kind: str, reason: str, confidence: str, basis: str = "") -> None:
        before = self.first[row][column]
        if column in self.locked:
            if after != before:
                self.flag(row, column, f"{reason}, so {after!r} was expected")
            return
        self.out.rows[row][column] = after
        self.out.repairs.pop((row, column), None)
        if after != before:
            self.out.repairs[row, column] = Repair(row, column, before, after, kind, reason, confidence, basis)

    def flag(self, row: int, column: str, why: str) -> None:
        self.out.flags[row, column] = why

    def run(self) -> Cleaned:
        for c in self.columns:
            self._spaces(c)
            self._missing(c)
            self._marks(c)
            self._numbers(c)
            self._extra(c)
        self._misplaced()
        self.out.rules = self._rules()
        for _ in range(2):  # a value repaired by one rule can settle another
            self._agree()
            for c in self.columns:
                self._typos(c)
        while self._withdraw():
            pass
        for c in self.columns:
            self._outliers(c)
        for cell in self.out.repairs.keys() & self.out.flags.keys():
            del self.out.flags[cell]
        return self.out

    def _values(self, column: str) -> list[tuple[int, str]]:
        return [(i, r[column]) for i, r in enumerate(self.out.rows) if r[column]]

    def _spaces(self, c: str) -> None:
        there = {v for _, v in self._values(c)}
        for i, v in self._values(c):
            tidy = " ".join(v.split())
            if tidy not in there:
                tidy = v.strip()  # spaces inside are left when it is always written so
            if tidy != v:
                self.put(i, c, tidy, "spaces", "extra spaces", "certain")

    def _missing(self, c: str) -> None:
        seen = Counter(v.lower() for _, v in self._values(c))
        for i, v in self._values(c):
            if v.lower() in MISSING and (v.lower() not in WORDS or seen[v.lower()] >= 3):
                self.put(i, c, "", "missing", f"{v!r} stands for no value", "certain")

    def _marks(self, c: str) -> None:
        """What a careless export leaves: O''Brien, and `Austin-*` beside many Austin."""
        counts = Counter(v for _, v in self._values(c))
        for i, v in self._values(c):
            single = re.sub(r"(?<=\w)''(?=\w)", "'", v)
            bare = re.sub(r"^[\W_]+|[\W_]+$", "", v)
            if single != v:
                self.put(i, c, single, "marks", "the quote inside the word is doubled", "certain")
            elif bare != v and counts[bare] >= MANY and counts[v] * 20 <= counts[bare] and not NUMBER.match(bare):
                self.put(i, c, bare, "marks", f"{bare!r} is there {counts[bare]} times without the marks around it", "certain")

    def _numbers(self, c: str) -> None:
        """A column of numbers written in more than one way."""
        values = self._values(c)
        read = [(i, v, m) for i, v in values if (m := NUMBER.match(v))]
        if len(read) < 0.95 * len(values) or not read:
            return
        units = Counter((m[2] or "").strip().lower().rstrip(".") for _, _, m in read)
        letters = {u for u in units if u}
        # One unit, however it is spelled: oz, oz. and ounce start alike.
        if len({u[0] for u in letters}) > 1:
            return
        bare = [float(plain(m[1])) for _, _, m in read if not m[2]]
        with_unit = [float(plain(m[1])) for _, _, m in read if m[2]]
        percent = letters == {"%"}
        if percent and not bare or len(letters) == 1 and not bare and not any("," in m[1] for _, _, m in read):
            return  # one unit, written one way
        if percent and median(with_unit) > 20 * max(1e-12, abs(median(bare))):
            return  # 9% beside 0.09 needs a person
        commas = 0 < sum("," in m[1] for _, _, m in read) < len(read)
        for i, v, m in read:
            if m[2]:
                self.put(i, c, plain(m[1]), "unit", f"the column holds numbers, and {m[2].strip()!r} was written with this one", "uncertain" if percent else "certain")
            elif commas and "," in v:
                self.put(i, c, v.replace(",", ""), "unit", "the other numbers in the column have no thousands separators", "certain")

    def _extra(self, c: str) -> None:
        """A value with something in front of or behind the usual kind of value."""
        values = self._values(c)
        shapes = Counter(shape(v) for _, v in values)
        if not shapes:
            return
        usual, n = shapes.most_common(1)[0]
        if n < 0.6 * len(values) or not any(ch in usual for ch in "9") or len(usual) < 3:
            return
        for i, v in values:
            if shape(v) == usual or " " not in v:
                continue
            words = v.split(" ")
            size = usual.count(" ") + 1
            fits = [part for part in (" ".join(words[-size:]), " ".join(words[:size])) if shape(part) == usual]
            rest = words[:-size] if fits and fits[0] == " ".join(words[-size:]) else words[size:]
            if fits and len(words) > size and (len(rest) > 2 or usual in (shape(w.strip(";,()")) for w in rest)):
                self.flag(i, c, f"most values look like {self._sample(values, usual)!r}")
            elif fits and len(words) > size:
                self.put(i, c, fits[0], "extra", f"most values look like {self._sample(values, usual)!r}, without the rest", "certain")

    @staticmethod
    def _sample(values: list[tuple[int, str]], usual: str) -> str:
        return next(v for _, v in values if shape(v) == usual)

    def _misplaced(self) -> None:
        """`Madison WI` in city while state is empty."""
        for to in self.columns:
            known = {v for v, n in Counter(v for _, v in self._values(to)).items() if n >= MANY}
            if not 2 <= len(known) <= 500:
                continue
            for c in self.columns:
                if c == to:
                    continue
                hits = [(i, r[c].rsplit(" ", 1)) for i, r in enumerate(self.out.rows) if not r[to] and " " in r[c]]
                hits = [(i, w) for i, w in hits if w[1] in known and not w[1].isdigit()]
                empty = sum(not r[to] for r in self.out.rows)
                if to not in self.locked and c not in self.locked and len(hits) >= 3 and len(hits) >= 0.5 * empty:
                    for i, (rest, moved) in hits:
                        self.put(i, c, rest, "moved", f"{moved!r} belongs in {to}, which was empty", "certain", to)
                        self.put(i, to, moved, "moved", f"it was written at the end of {c}", "certain", c)

    def _rules(self) -> list[Rule]:
        rows, out = self.out.rows, []
        for by in self.columns:
            groups = defaultdict(list)
            for r in rows:
                if r[by]:
                    groups[r[by]].append(r)
            big = [g for g in groups.values() if len(g) >= 3]
            if sum(map(len, big)) < 0.5 * len(rows) or len(big) < 2:
                continue
            for then in self.columns:
                if then == by:
                    continue
                agree = total = 0
                everywhere: Counter = Counter()
                for g in big:
                    seen = Counter(r[then] for r in g if r[then])
                    everywhere += seen
                    total += seen.total()
                    agree += max(seen.values(), default=0)
                if total < 0.3 * len(rows) or len(everywhere) < 2:
                    continue
                holds, chance = agree / total, max(everywhere.values()) / total
                # What small groups agree on by luck does not make a rule.
                lucky = len(big) / total
                lift = (holds - max(chance, lucky)) / (1 - max(chance, lucky)) if max(chance, lucky) < 1 else 0
                if lift >= 0.5:
                    out.append(Rule(by, then, holds, lift))
        return out

    def _agree(self) -> None:
        rows = self.out.rows
        for then in self.columns:
            votes: list[dict[str, tuple[float, str, int, int]]] = [{} for _ in rows]
            against: list[float] = [0.0] * len(rows)
            strongest: list[float] = [0.0] * len(rows)
            for rule in (r for r in self.out.rules if r.then == then):
                counts: dict[str, Counter] = defaultdict(Counter)
                for r in rows:
                    if r[rule.by] and r[then]:
                        counts[r[rule.by]][r[then]] += 1
                for i, r in enumerate(rows):
                    seen = counts.get(r[rule.by])
                    if not seen or seen.total() < 3:
                        continue
                    (top, n), second = seen.most_common(1)[0], (seen.most_common(2)[1][1] if len(seen) > 1 else 0)
                    if n <= second:
                        continue
                    weight = rule.lift * n / seen.total()
                    against[i] += rule.lift * seen[r[then]] / seen.total() if r[then] else 0
                    strongest[i] = max(strongest[i], rule.lift)
                    had = votes[i].get(top, (0.0, "", 0, 0))
                    best = (rule.by, n, seen.total()) if n / seen.total() >= had[2] / max(1, had[3]) else had[1:]
                    votes[i][top] = (had[0] + weight, *best)
            for i, choices in enumerate(votes):
                now = rows[i][then]
                if not choices:
                    continue
                value, (weight, by, n, total) = max(choices.items(), key=lambda kv: (kv[1][0], kv[0]))
                others = sum(v[0] for k, v in choices.items() if k != value)
                if value == now or weight <= max(others, 1.5 * against[i]):
                    continue
                if n < 3 or 2 * n <= total or (i, then) in self.out.repairs and self.out.repairs[i, then].kind == "moved":
                    continue
                # Filling a gap can be undone at a glance. Replacing what is there takes a strong rule.
                if now and strongest[i] < STRONG:
                    self.flag(i, then, f"{n} of the {total} rows with the same {by} say {value!r}")
                    continue
                sure = n >= 3 and n / total >= 0.8
                self.put(i, then, value, "agrees", f"{n} of the {total} rows with the same {by} say {value!r}", "likely" if sure else "uncertain", by)

    def _withdraw(self) -> int:
        """Later repairs change what earlier ones were counted on. The ones that no longer follow are taken back."""
        counts: dict[tuple[str, str], dict[str, Counter]] = {}
        gone = 0
        for (i, c), r in list(self.out.repairs.items()):
            if r.kind != "agrees":
                continue
            if (r.basis, c) not in counts:
                seen = counts[r.basis, c] = defaultdict(Counter)
                for row in self.out.rows:
                    if row[c]:
                        seen[row[r.basis]][row[c]] += 1
            seen = counts[r.basis, c][self.out.rows[i][r.basis]]
            n, total = seen[r.after], seen.total()
            if n < 3 or 2 * n <= total or not self.out.rows[i][r.basis]:
                del self.out.repairs[i, c]
                self.out.rows[i][c] = r.before
                gone += 1
                if r.before:
                    self.flag(i, c, f"some of the rows with the same {r.basis} say {r.after!r}")
            else:
                r.reason = f"{n} of the {total} rows with the same {r.basis} say {r.after!r}"
                r.confidence = "likely" if n / total >= 0.8 else "uncertain"
        return gone

    def _typos(self, c: str) -> None:
        values = self._values(c)
        counts = Counter(v for _, v in values)
        self._fix(c, counts, whole=True)
        # Then word by word, for `50 pxtients` where no two values are alike.
        words = Counter(w for _, v in self._values(c) for w in v.split() if w.isalpha() and len(w) > 3)
        self._fix(c, words, whole=False)

    def _fix(self, c: str, counts: Counter, whole: bool) -> None:
        common = [v for v, n in counts.items() if n >= MANY]
        top = max(counts.values(), default=0)
        rare = [v for v, n in counts.items() if len(v) > 1 and n * 20 <= top]
        if not common or len(rare) * len(common) > 1_000_000:
            return
        # Among people or titles a rare one is no surprise. Only a list that hardly ever changes can correct one.
        if sum(counts[v] for v in common) < 0.9 * sum(counts.values()):
            return
        fixes = {}
        for v in rare:
            near = sorted((d, -counts[w], w) for w in common if counts[v] * 20 <= counts[w] and (d := slip(v, w)) is not None)
            if near and (len(near) == 1 or near[0][0] < near[1][0] or near[0][1] <= 20 * near[1][1]):
                fixes[v] = (near[0][2], near[0][0], len(near))
        for i, v in self._values(c):
            for part in [v] if whole else v.split():
                if part in fixes:
                    right, far, choices = fixes[part]
                    if len(part) < 4:  # AK and AL are one letter apart and both exist
                        self.flag(i, c, f"it is nearly {right!r}, which is there {counts[right]} times")
                        continue
                    after = right if whole else " ".join(right if w == part else w for w in self.out.rows[i][c].split(" "))
                    self.put(i, c, after, "typo", f"{part!r} is nearly {right!r}, which is there {counts[right]} times", "likely" if far == 1 and choices == 1 and len(part) > 3 else "uncertain")

    def _outliers(self, c: str) -> None:
        values = [(i, float(plain(m[1]))) for i, v in self._values(c) if (m := NUMBER.match(v)) and not m[2]]
        if len(values) < 30 or len(values) < 0.95 * len(self._values(c)):
            # A column with a usual shape: list the few that do not have it.
            all_values = self._values(c)
            shapes = Counter(shape(v) for _, v in all_values)
            if shapes and shapes.most_common(1)[0][1] >= 0.95 * len(all_values):
                usual = shapes.most_common(1)[0][0]
                for i, v in all_values:
                    if shape(v) != usual:
                        self.flag(i, c, f"most values look like {self._sample(all_values, usual)!r}")
            return
        numbers = sorted(v for _, v in values)
        low, mid, high = (numbers[int(len(numbers) * q)] for q in (0.25, 0.5, 0.75))
        spread = high - low
        if spread <= 0 or len(set(numbers)) < 5:
            return
        for i, v in values:
            if abs(v - mid) > 10 * spread:
                self.flag(i, c, f"half of the values lie between {low:g} and {high:g}")


def duplicates(rows: list[dict[str, str]], columns: list[str], key: list[str]) -> list[dict]:
    """Rows that say the same twice, and keys that are used twice for different things."""
    out, seen = [], {}
    # A running number tells two copies of a row apart, so it is left out where
    # the rest of a row is nearly always different too.
    # Two such columns, or one of names, say that the rows are different things.
    running = [c for c in columns if c not in key and len(rows) > 1 and len({r[c] for r in rows}) == len(rows)]
    if len(running) > 1 or any(not re.search(r"\d", r[c]) for c in running for r in rows):
        running = []
    kept = [c for c in columns if c not in running]
    if len({tuple(r[c] for c in kept) for r in rows}) < 0.95 * len(rows):
        kept = columns
    if len(kept) < 2:
        return []
    for i, r in enumerate(rows):
        same = tuple(r[c] for c in kept)
        if any(same) and seen.setdefault(same, i) != i:
            out.append({"row": i, "same_as": seen[same], "kind": "same row", "on": ", ".join(kept)})
    copies, first = {d["row"] for d in out}, {}
    for i, r in enumerate(rows):
        value = tuple(r[c] for c in key)
        if key and all(value) and i not in copies and first.setdefault(value, i) != i:
            out.append({"row": i, "same_as": first[value], "kind": "same key, different row", "on": ", ".join(key)})
    return out


def drift(before: list[dict[str, str]], now: list[dict[str, str]], old: list[str], new: list[str]) -> list[dict]:
    """How the table differs from an earlier delivery of it."""
    out = [{"column": c, "change": "gone", "before": "", "now": ""} for c in old if c not in new]
    out += [{"column": c, "change": "new", "before": "", "now": ""} for c in new if c not in old]
    for c in new:
        if c not in old or not before or not now:
            continue
        a, b = ([r[c] for r in rows if r[c]] for rows in (before, now))
        empty = [1 - len(v) / len(rows) for v, rows in ((a, before), (b, now))]
        if abs(empty[1] - empty[0]) >= 0.1:
            out.append({"column": c, "change": "empty cells", "before": f"{empty[0]:.1%}", "now": f"{empty[1]:.1%}"})
        x, y = ([float(plain(m[1])) for v in values if (m := NUMBER.match(v)) and not m[2]] for values in (a, b))
        numeric = [bool(v) and len(n) >= 0.95 * len(v) for v, n in ((a, x), (b, y))]
        if numeric[0] != numeric[1] and a and b:
            out.append({"column": c, "change": "kind of value", "before": "numbers" if numeric[0] else "text", "now": "numbers" if numeric[1] else "text"})
        elif all(numeric) and min(len(x), len(y)) >= 20 and len(set(b)) < 0.9 * len(b):  # running numbers always move
            x.sort()
            middle = median(y)
            if not x[len(x) // 10] <= middle <= x[-1 - len(x) // 10]:
                out.append({"column": c, "change": "middle value", "before": f"{median(x):g}", "now": f"{middle:g}"})
        elif not any(numeric) and len(set(a)) <= 50:
            unseen = Counter(v for v in b if v not in set(a))
            if unseen.total() >= 0.05 * len(b) > 0:
                out.append({"column": c, "change": "values not seen before", "before": f"{len(set(a))} values", "now": ", ".join(v for v, _ in unseen.most_common(3))})
    return out
