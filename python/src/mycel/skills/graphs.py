from __future__ import annotations

from collections import defaultdict, deque

from . import skill


def follow(edges) -> dict[str, list[str]]:
    out = defaultdict(list)
    for a, b in sorted(edges):
        out[a].append(b)
    return out


@skill("graphs.circles", "1.0.0")
def circles(names, edges) -> list[list[str]]:
    """The groups of things in which each leads back to itself through the
    others, with a graph given as pairs. Tarjan's method, without recursion."""
    out, index, low, stack, held, found = follow(edges), {}, {}, [], set(), []
    for start in sorted(names):
        if start in index:
            continue
        work = [(start, iter(out[start]))]
        index[start] = low[start] = len(index)
        stack.append(start)
        held.add(start)
        while work:
            node, rest = work[-1]
            for nxt in rest:
                if nxt not in index:
                    index[nxt] = low[nxt] = len(index)
                    stack.append(nxt)
                    held.add(nxt)
                    work.append((nxt, iter(out[nxt])))
                    break
                if nxt in held:
                    low[node] = min(low[node], index[nxt])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    group = []
                    while True:
                        group.append(stack.pop())
                        held.discard(group[-1])
                        if group[-1] == node:
                            break
                    if len(group) > 1:
                        found.append(sorted(group))
    return sorted(found, key=lambda g: (-len(g), g))


@skill("graphs.shortest", "1.0.0")
def shortest(out: dict[str, list[str]], start: str, end: str) -> list[str] | None:
    """The way with the fewest steps from one thing to another, or None."""
    before, queue = {start: ""}, deque([start])
    while queue:
        node = queue.popleft()
        if node == end:
            path = [node]
            while before[path[-1]]:
                path.append(before[path[-1]])
            return path[::-1]
        for nxt in out.get(node, ()):
            if nxt not in before:
                before[nxt] = node
                queue.append(nxt)
    return None
