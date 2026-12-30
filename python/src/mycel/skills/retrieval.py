from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

from . import skill

COMMON = frozenset("a an and are as at be been by can do does for from had has have how in into is it its of on or that the their there these this to was were what when which who will with".split())


def words(text: str) -> list[str]:
    """Words without their case and plural s, and without the most common ones."""
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[^\W_]+", text.lower()) if w not in COMMON]


@skill("retrieval.rank", "1.0.0")
def rank(question: str, texts: Sequence[str]) -> list[tuple[int, float]]:
    """The texts that share words with a question, best first, as their number
    and score. A rare word counts for more, and a long text for less (BM25)."""
    held = [Counter(words(t)) for t in texts]
    sizes = [sum(h.values()) for h in held]
    usual = sum(sizes) / max(1, len(sizes)) or 1.0
    score = [0.0] * len(held)
    for w in set(words(question)):
        among = sum(w in h for h in held)
        weight = math.log(1 + (len(held) - among + 0.5) / (among + 0.5))
        for i, h in enumerate(held):
            if n := h[w]:
                score[i] += weight * n * 2.2 / (n + 1.2 * (0.25 + 0.75 * sizes[i] / usual))
    return sorted(((i, s) for i, s in enumerate(score) if s > 0), key=lambda x: (-x[1], x[0]))
