"""The terms of a linear model of an experiment, and ways to choose its runs."""

from __future__ import annotations

import itertools
import math
import time
from dataclasses import dataclass, field

import numpy as np

MOST = 128  # runs
TRIES = 20  # starts for each column of a balanced design
KEPT = 60  # unfinished fractions carried from one factor to the next
STARTS = 12  # fewer for large designs


@dataclass
class Factor:
    name: str
    levels: list[str]
    amounts: list[float] | None  # None for a category

    def __post_init__(self) -> None:
        n = len(self.levels)
        if self.amounts:
            low, high = min(self.amounts), max(self.amounts)
            self.code = np.array([[2 * (a - low) / (high - low) - 1] for a in self.amounts])
            self.pairs, self.least = [np.array([2.0])], 4.0
        elif n == 2:
            self.code, self.pairs, self.least = np.array([[-1.0], [1.0]]), [np.array([2.0])], 4.0
        else:
            self.code = np.vstack([np.eye(n - 1), -np.ones(n - 1)])
            self.pairs, self.least = [self.code[a] - self.code[b] for a, b in itertools.combinations(range(n), 2)], 2.0 * n


@dataclass
class Term:
    """One effect. `least` is n times the squared error it has at best, in a balanced design."""

    name: str
    kind: str
    of: tuple[int, ...]
    contrasts: list[np.ndarray]
    least: float


@dataclass
class Plan:
    factors: list[Factor]
    wanted: list[tuple[int, int]]  # interactions in the model
    blocks: int
    terms: list[Term] = field(default_factory=list)

    def __post_init__(self) -> None:
        for i, f in enumerate(self.factors):
            self.terms.append(Term(f.name, "effect", (i,), f.pairs, f.least))
        for i, f in enumerate(self.factors):
            if f.amounts and len(f.levels) > 2:
                self.terms.append(Term(f.name, "curve", (i,), [np.array([1.0])], 4.0))
        for i, j in self.wanted:
            a, b = self.factors[i], self.factors[j]
            self.terms.append(Term(f"{a.name} * {b.name}", "interaction", (i, j), [np.kron(p, q) / 2 for p in a.pairs for q in b.pairs], a.least * b.least / 4))
        self.free = self.blocks + sum(len(t.contrasts[0]) for t in self.terms)

    def columns(self, runs: np.ndarray, t: Term) -> np.ndarray:
        first = self.factors[t.of[0]].code[runs[:, t.of[0]]]
        if t.kind == "curve":
            return first**2
        if len(t.of) == 1:
            return first
        second = self.factors[t.of[1]].code[runs[:, t.of[1]]]
        return (first[:, :, None] * second[:, None, :]).reshape(len(runs), -1)

    def matrix(self, runs: np.ndarray, block: np.ndarray) -> np.ndarray:
        return np.hstack([np.eye(self.blocks)[block], *(self.columns(runs, t) for t in self.terms)])

    def errors(self, runs: np.ndarray, block: np.ndarray) -> list[float] | None:
        """The standard error of each term's least certain difference, for a spread of 1.
        None when the runs cannot tell the terms apart."""
        x = self.matrix(runs, block)
        if len(x) < self.free or np.linalg.matrix_rank(x) < self.free:
            return None
        inverse, at, out = np.linalg.inv(x.T @ x), self.blocks, []
        for t in self.terms:
            size = len(t.contrasts[0])
            part = inverse[at : at + size, at : at + size]
            out.append(math.sqrt(max(float(c @ part @ c) for c in t.contrasts)))
            at += size
        return out


def _fraction(plan: Plan, m: int, q: int) -> tuple[np.ndarray, np.ndarray] | None:
    """A regular fraction of 2^m runs in 2^q blocks. It adds one factor at a time and keeps the
    unfinished designs in which the fewest effects of low order coincide (least aberration)."""
    k, size = len(plan.factors), 1 << m
    order = sorted(range(k), key=lambda i: -sum(i in w for w in plan.wanted))
    place = {f: p for p, f in enumerate(order)}
    pairs = [(place[a], place[b]) for a, b in plan.wanted]
    count = np.zeros((k + 1, size), dtype=np.int64)
    count[0, 0] = 1
    states = [((), frozenset([0]), count, (0,) * (k + 1))]
    for i in range(k):
        grown: dict[tuple, tuple] = {}
        for chosen, used, count, words in states:
            for c in [1 << i] if i < m else range(1, size):
                mine = [c] + [chosen[a if b == i else b] ^ c for a, b in pairs if max(a, b) == i]
                if len(set(mine)) < len(mine) or used & set(mine):
                    continue
                new = tuple(w + int(count[n - 1, c]) if n else 0 for n, w in enumerate(words))
                grown.setdefault((new, len(used) + len(mine), tuple(int(v) for v in count[1:4, c])), ((*chosen, c), used | set(mine), count, new))
        states = []
        for chosen, used, count, words in sorted(grown.values(), key=lambda s: (s[3], s[0]))[:KEPT]:
            count, c = count.copy(), chosen[-1]
            count[1:] += count[:-1][:, np.arange(size) ^ c].copy()
            states.append((chosen, used, count, words))
    for chosen, used, _, _ in states:
        two = [a ^ b for a, b in itertools.combinations(chosen, 2)]
        blocks: list[int] = []
        taken: set[int] = set()
        for _ in range(q):
            fit = [(sum(two.count(v) for v in new), c) for c in range(1, size) if c not in taken for new in [{c} | {c ^ t for t in taken}] if not new & used]
            if not fit:
                break
            c = min(fit)[1]
            blocks.append(c)
            taken |= {c} | {c ^ t for t in taken}
        if len(blocks) == q:
            sign = lambda c: np.array([bin(r & c).count("1") & 1 for r in range(size)])  # noqa: E731
            return np.column_stack([sign(chosen[place[i]]) for i in range(k)]), sum((sign(c) << b for b, c in enumerate(blocks)), np.zeros(size, dtype=int))
    return None


def _hadamard(n: int) -> np.ndarray | None:
    """n runs of n - 1 two-level columns that are all balanced against each other (Plackett and
    Burman), from the squares modulo a prime (Paley), or from two copies of half the size."""
    p = n - 1
    if n % 4 == 0 and p % 4 == 3 and all(p % d for d in range(2, int(p**0.5) + 1)):
        squares = {i * i % p for i in range(1, p)}
        return np.vstack([[[int((j - i) % p in squares or i == j) for j in range(p)] for i in range(p)], np.zeros((1, p), dtype=int)])
    half = _hadamard(n // 2) if n % 8 == 0 else None
    return None if half is None else np.vstack([np.hstack([half, half, np.zeros((n // 2, 1), dtype=int)]), np.hstack([half, 1 - half, np.ones((n // 2, 1), dtype=int)])])


def _balanced(plan: Plan, block: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Columns in which every two are as balanced against each other as swaps can make them (after
    Xu, 2002). It adds one at a time, and rows that agree in much already should differ in the next."""
    n, columns = len(block), []
    alike = plan.blocks * (block[:, None] == block)
    for f in plan.factors:
        size, best = len(f.levels), None
        for _ in range(TRIES):
            c = rng.permutation(np.arange(n) % size)
            while True:
                shared = alike @ np.eye(size, dtype=int)[c] - np.diag(alike)[:, None] * np.eye(size, dtype=int)[c]
                own = shared[np.arange(n), c]
                change = shared[:, c] + shared[:, c].T - own[:, None] - own - 2 * alike
                change[c[:, None] == c] = 0
                a, b = divmod(int(change.argmin()), n)
                if change[a, b] >= 0:
                    break
                c[a], c[b] = c[b], c[a]
            if best is None or own.sum() < best[0]:
                best = (own.sum(), c)
        columns.append(best[1])
        alike = alike + size * (best[1][:, None] == best[1])
    return np.column_stack(columns)


def _exchange(plan: Plan, n: int, seed: int, ends: float) -> tuple[np.ndarray, np.ndarray] | None:
    """D-optimal runs: changes one setting at a time for as long as det(X'X) grows, from several starts."""
    rng, block, best = np.random.default_rng([seed, n]), np.arange(n) % plan.blocks, None
    if not plan.wanted and all(t.kind == "effect" for t in plan.terms):
        for _ in range(STARTS * 2):
            runs = _balanced(plan, block, rng)
            if (e := plan.errors(runs, block)) and max(e) ** 2 <= max(t.least for t in plan.terms) / n * (1 + 1e-9):
                return runs, block
    for start in range(max(2, min(STARTS, 6000 // (n * plan.free)))):
        runs = _balanced(plan, block, rng) if start % 2 == 0 else np.column_stack([rng.permutation(np.arange(n) % len(f.levels)) for f in plan.factors])
        x = plan.matrix(runs, block)
        core = x.T @ x + 1e-6 * np.eye(plan.free)
        inverse = np.linalg.inv(core)
        for _ in range(30):
            changed = False
            for r in range(n):
                for f, factor in enumerate(plan.factors):
                    tries = np.repeat(runs[r : r + 1], len(factor.levels), axis=0)
                    tries[:, f] = range(len(factor.levels))
                    g, old = plan.matrix(tries, np.full(len(tries), block[r])), x[r]
                    d = g @ inverse
                    gain = (1 + (d * g).sum(axis=1)) * (1 - old @ inverse @ old) + (d @ old) ** 2
                    to = int(gain.argmax())
                    if gain[to] > 1 + 1e-6 and to != runs[r, f]:
                        core += np.outer(g[to], g[to]) - np.outer(old, old)
                        runs[r, f], x[r], changed = to, g[to], True
                        inverse = np.linalg.inv(core)
            if not changed:
                break
        found = plan.errors(runs, block)
        if found and (best is None or max(found) < best[0] - 1e-9):
            best = (max(found), runs, block)
        if time.monotonic() > ends:
            break
    return best and (best[1], best[2])


def designs(plan: Plan, n: int, seed: int, ends: float) -> list[tuple[str, np.ndarray, np.ndarray]]:
    """The designs with n runs worth comparing, the most regular first."""
    sizes, out = [len(f.levels) for f in plan.factors], []
    k, whole = len(sizes), math.prod(sizes)
    if n % whole == 0 and n // whole % plan.blocks == 0:
        out.append(("full factorial", np.tile(np.array(list(itertools.product(*map(range, sizes)))), (n // whole, 1)), np.arange(n) // whole % plan.blocks))
    elif set(sizes) == {2}:
        q = plan.blocks.bit_length() - 1
        m = min(k, (n & -n).bit_length() - 1)
        if 1 << q == plan.blocks and m:
            copies = n >> m
            apart = math.gcd(copies, plan.blocks)  # copies that are blocks of their own
            if found := _fraction(plan, m, q - apart.bit_length() + 1):
                out.append(("full factorial" if m == k else "fraction", np.tile(found[0], (copies, 1)), np.concatenate([found[1] * apart + c % apart for c in range(copies)])))
        square = _hadamard(n) if not plan.wanted and plan.blocks <= 2 and k + plan.blocks - 1 < n else None
        if not out and square is not None:
            out.append(("Plackett-Burman", square[:, :k], square[:, k] if plan.blocks == 2 else np.zeros(n, dtype=int)))
    ideal = max(t.least for t in plan.terms) / n
    if not any((e := plan.errors(r, b)) and max(e) ** 2 < ideal * (1 + 1e-9) for _, r, b in out) and (found := _exchange(plan, n, seed, ends)):
        out.append(("D-optimal", *found))
    return out
