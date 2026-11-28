"""Retrieval metrics at document level.

The golden set names relevant *documents* (``expected_sources``), while retrieval returns ranked
*chunks*. A chunk is relevant when its document is; each document counts once, at the rank of its
first chunk, so ten chunks of the same page cannot inflate a score.
"""

import math
import statistics
from collections.abc import Sequence


def _first_occurrences(ranked_docs: Sequence[str], k: int) -> list[str]:
    seen: list[str] = []
    for doc in ranked_docs[:k]:
        if doc not in seen:
            seen.append(doc)
    return seen


def recall_at_k(ranked_docs: Sequence[str], relevant: set[str], k: int) -> float:
    """Share of relevant documents with at least one chunk in the top ``k`` chunks."""
    if not relevant:
        raise ValueError("recall is undefined without relevant documents")
    return len(relevant.intersection(ranked_docs[:k])) / len(relevant)


def mrr_at_k(ranked_docs: Sequence[str], relevant: set[str], k: int) -> float:
    """1 / rank of the first relevant chunk within the top ``k``; 0 if none."""
    for rank, doc in enumerate(ranked_docs[:k], start=1):
        if doc in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked_docs: Sequence[str], relevant: set[str], k: int) -> float:
    """Binary-relevance nDCG; repeated chunks of an already-credited document gain nothing."""
    if not relevant:
        raise ValueError("nDCG is undefined without relevant documents")
    credited: set[str] = set()
    dcg = 0.0
    for rank, doc in enumerate(ranked_docs[:k], start=1):
        if doc in relevant and doc not in credited:
            credited.add(doc)
            dcg += 1.0 / math.log2(rank + 1)
    ideal = sum(1.0 / math.log2(r + 1) for r in range(1, min(len(relevant), k) + 1))
    return dcg / ideal


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile (p in 0..100); simple and honest for small samples."""
    if not values:
        return float("nan")
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def mean(values: Sequence[float]) -> float:
    return statistics.fmean(values) if values else float("nan")
