"""How far each signal moved when the incident began, and what that says about
each service. A crash in a service's own log counts too. Lines that only
report a failed call do not say much: they are written by the callers. In
traces, a failed call counts against the service that should have answered."""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from statistics import median

# What a service is asked to do is a consequence elsewhere, not a sign of its own fault.
# `requests_per_second` is demand, and `request_duration` is not.
DEMAND = re.compile(r"^(work)?load\b|^(http_)?(requests?|rps|qps|throughput|traffic)(\b|_(per|rate|count|total|in)(_|\b))", re.I)
CRASH = re.compile(r"traceback \(most recent|exception|panic:|\bfatal\b|segfault|out of memory|\n\s+at \S+\(|stack ?trace|unhandled|uncaught", re.I)
CALL = re.compile(r"rpc error|connection refused|connect(?:ion)? (?:timed out|reset)|econnrefused|upstream|status code|deadline exceeded", re.I)
VARIES = re.compile(r"\S*\d\S*")
CRASH_WEIGHT, CALLEE_WEIGHT, FLOOR, FEWEST = 2.0, 0.25, 0.05, 5
BINS = 60


@dataclass
class Signal:
    service: str
    metric: str
    times: list[float]
    values: list[float]


@dataclass
class Move:
    signal: Signal
    before: float
    after: float
    spread: float

    @property
    def times_spread(self) -> float:
        return abs(self.after - self.before) / self.spread


@dataclass
class Line:
    service: str
    text: str
    before: int
    after: int

    @property
    def weight(self) -> float:
        grown = math.log1p(self.after) - math.log1p(self.before)
        if self.after < 2 or grown <= 1 or not CRASH.search(self.text):
            return 0.0
        return CRASH_WEIGHT * grown * (0.5 if CALL.search(self.text) else 1)


@dataclass
class Span:
    late: bool
    service: str
    operation: str
    span: str
    parent: str
    failed: bool


@dataclass
class Failing:
    """Calls of one kind that fail more often since the start."""

    caller: str
    operation: str
    answers: str
    before: int
    before_of: int
    after: int
    after_of: int

    @property
    def expected(self) -> float:
        return self.before * self.after_of / self.before_of


@dataclass
class Suspect:
    service: str
    score: float = 0.0
    moves: list[Move] = field(default_factory=list)
    crash: Line | None = None
    failing: Failing | None = None


def shape(message: str) -> str:
    """A log line without the parts that differ each time."""
    return VARIES.sub("#", message)[:160]


def at(ordered: list[float], share: float) -> float:
    place = share * (len(ordered) - 1)
    low = int(place)
    return ordered[low] + (ordered[min(low + 1, len(ordered) - 1)] - ordered[low]) * (place - low)


def move(s: Signal, start: float) -> Move | None:
    cut = bisect_left(s.times, start)
    before, after = sorted(s.values[:cut]), s.values[cut:]
    if len(before) < FEWEST or len(after) < FEWEST:
        return None
    middle, now = median(before), median(after)
    # A flat signal has no spread. One twentieth of its level stands in for it.
    spread = max(at(before, 0.9) - at(before, 0.1), FLOOR * abs(middle)) or max(FLOOR * abs(now), 1e-9)
    return Move(s, middle, now, spread)


def lines(log: list[tuple[float, str, str]], start: float) -> list[Line]:
    before, after = Counter(), Counter()
    for when, service, message in log:
        (after if when >= start else before)[service, shape(message)] += 1
    return [Line(service, text, before[service, text], n) for (service, text), n in after.items()]


FRAMES = (
    re.compile(r'File "(?P<file>[^"\n]+)", line (?P<line>\d+)(?:, in (?P<name>\S+))?'),  # Python
    re.compile(r"\bat (?P<name>[\w.$<>]+)\((?P<file>[\w$-]+\.(?:java|kt|scala)):(?P<line>\d+)\)"),
    re.compile(r"\bat (?:(?P<name>[^\s(]+) \()?(?:file://)?(?P<file>[^\s():]+\.[cm]?[jt]sx?):(?P<line>\d+):\d+\)?"),  # JavaScript
    re.compile(r"(?m)^\s+(?P<file>/\S+\.(?:go|rs|php|rb)):(?P<line>\d+)"),
)
BORROWED = re.compile(r"site-packages|dist-packages|node_modules|node:internal|/lib/python\d|/usr/lib|/usr/local/go/|/pkg/mod/|/\.cargo/|<frozen|<string>")


@dataclass
class Place:
    """A line of the service's own code that its stack traces name."""

    text: str  # as the trace has it
    file: str
    line: int
    name: str
    before: int
    after: int


def place(message: str) -> tuple[str, str, int, str] | None:
    """The innermost line of a stack trace that is not in a library."""
    for n, kind in enumerate(FRAMES):
        own = [m for m in kind.finditer(message) if not BORROWED.search(m["file"]) and not re.match(r"(java|javax|jdk|sun|org\.springframework|kotlin|scala)\.", m.groupdict().get("name") or "")]
        if own:
            # Python names the innermost call last, and the others name it first.
            m = own[-1 if n == 0 else 0]
            return m[0].strip(), m["file"], int(m["line"]), m.groupdict().get("name") or ""
    return None


def places(log: list[tuple[float, str, str]], start: float) -> dict[str, list[Place]]:
    """For each service, the places in its code whose traces became more frequent."""
    counts: dict[tuple[str, tuple], list[int]] = defaultdict(lambda: [0, 0])
    for when, service, message in log:
        if found := place(message):
            counts[service, found][when >= start] += 1
    out = defaultdict(list)
    for (service, found), (before, after) in counts.items():
        if after >= 2 and math.log1p(after) - math.log1p(before) > 1:
            out[service].append(Place(*found, before, after))
    return {s: sorted(p, key=lambda p: (-p.after, p.file, p.line))[:3] for s, p in out.items()}


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def failing(spans: list[Span], services: Iterable[str]) -> list[Failing]:
    children = defaultdict(list)
    for s in spans:
        children[s.parent].append(s)
    counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    leads: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for s in spans:
        below = children[s.span] if s.span else []
        kind = counts[s.service, s.operation]
        kind[2 * s.late + 1] += 1
        # A failure that came up from below is counted there.
        kind[2 * s.late] += s.failed and not any(c.failed for c in below)
        leads[s.service, s.operation].update(c.service for c in below if c.service != s.service)
    names = sorted({(_plain(n), n) for n in services}, key=lambda x: (-len(x[0]), x))
    out = []
    for (service, operation), (before, before_of, after, after_of) in counts.items():
        if before_of < FEWEST or after < FEWEST:
            continue
        # The service that usually answers this call, or one that its name mentions, or the service itself.
        if seen := leads[service, operation]:
            answers = min(seen, key=lambda n: (-seen[n], n))
        else:
            answers = next((n for plain, n in names if len(plain) > 3 and plain in _plain(operation) and n != service), service)
        f = Failing(service, operation, answers, before, before_of, after, after_of)
        if math.log1p(after) - math.log1p(f.expected) > 1:
            out.append(f)
    return sorted(out, key=lambda f: (-f.after, f.caller, f.operation))


def rank(signals: list[Signal], log: list[Line], calls: list[tuple[str, str]], start: float, failed: Sequence[Failing] = ()) -> list[Suspect]:
    found: dict[str, Suspect] = {}
    for s in signals:
        suspect = found.setdefault(s.service, Suspect(s.service))
        if not DEMAND.search(s.metric) and (m := move(s, start)):
            suspect.moves.append(m)
            suspect.score += math.log1p(m.times_spread)
    for line in log:
        if line.weight:
            suspect = found.setdefault(line.service, Suspect(line.service))
            if suspect.crash is None or line.weight > suspect.crash.weight:
                suspect.crash = line
    for s in found.values():
        s.score += s.crash.weight if s.crash else 0.0
    # Every new failure probably has the same cause, so a service counts by the share it accounts for.
    new = sum(f.after - f.expected for f in failed)
    for name in dict.fromkeys(f.answers for f in failed):
        its = [f for f in failed if f.answers == name]
        after, expected = sum(f.after for f in its), sum(f.expected for f in its)
        suspect = found.setdefault(name, Suspect(name))
        suspect.failing = its[0]
        suspect.score += CRASH_WEIGHT * (math.log1p(after) - math.log1p(expected)) * (after - expected) / new
    own = {name: s.score for name, s in found.items()}
    callees = defaultdict(set)
    for caller, callee in calls:
        if caller != callee:
            callees[caller].add(callee)
    for name, s in found.items():
        s.score -= CALLEE_WEIGHT * max((own.get(c, 0.0) for c in callees[name]), default=0.0)
        s.moves.sort(key=lambda m: -m.times_spread)
    return sorted(found.values(), key=lambda s: (-s.score, s.service))


def begin(signals: list[Signal]) -> float | None:
    """The moment that best divides the measurements into two kinds, or None if
    none does. Each signal votes with how unlikely its ranks are to split so."""
    first, last = min(s.times[0] for s in signals), max(s.times[-1] for s in signals)
    width = (last - first) / BINS
    if width <= 0:
        return None
    votes = [0.0] * BINS
    for s in signals:
        if DEMAND.search(s.metric):
            continue
        boxes = defaultdict(list)
        for t, v in zip(s.times, s.values):
            boxes[min(BINS - 1, int((t - first) / width))].append(v)
        filled = sorted(boxes)
        middles = [median(boxes[b]) for b in filled]
        n = len(middles)
        if n < 12 or min(middles) == max(middles):
            continue
        # Equal values share a rank.
        ordered = sorted(middles)
        ranks = [bisect_left(ordered, v) + (ordered.count(v) - 1) / 2 - (n - 1) / 2 for v in middles]
        deviation = math.sqrt(sum(r * r for r in ranks) / n)
        total = 0.0
        for i in range(1, n):
            total += ranks[i - 1]
            if FEWEST <= i <= n - 3:
                votes[filled[i]] += max(0.0, abs(total) / math.sqrt(i * (n - i) / n) / deviation - 3) ** 2
    best = max(range(BINS), key=votes.__getitem__)
    return first + best * width if votes[best] > 0 else None


@dataclass
class Step:
    """One kind of span, by the time it takes itself, without the calls it waits for."""

    service: str
    operation: str
    calls_before: int
    calls_after: int
    own_ms_before: float | None
    own_ms_after: float
    share: float


def slowest(spans: list[tuple[float, str, str, str, str, float]], start: float, shown: int) -> list[Step]:
    """`spans` are time in seconds, service, operation, span, parent and length in
    milliseconds. Where every time is a whole second nobody can tell which calls ran
    side by side, so they count as made one after the other."""
    whole = all(t == int(t) for t, *_ in spans)
    children: dict[str, list[tuple[float, float]]] = {}
    for t, _, _, _, parent, ms in spans:
        if parent:
            children.setdefault(parent, []).append((t * 1000, t * 1000 + ms))
    own: dict[tuple[str, str], tuple[list[float], list[float]]] = {}
    for t, service, operation, span, _, ms in spans:
        inner, waited, reached = sorted(children.get(span, ())), 0.0, t * 1000
        if whole:
            waited = min(ms, sum(b - a for a, b in inner))
        for a, b in [] if whole else inner:
            a, b = max(a, reached), min(b, t * 1000 + ms)
            if b > a:
                waited, reached = waited + b - a, b
        own.setdefault((service, operation), ([], []))[t >= start].append(ms - waited)
    total = sum(sum(after) for _, after in own.values()) or 1.0
    steps = [Step(s, o, len(b), len(a), sum(b) / len(b) if b else None, sum(a) / len(a), sum(a) / total) for (s, o), (b, a) in own.items() if a]
    return sorted(steps, key=lambda x: (-x.share, x.service, x.operation))[:shown]
