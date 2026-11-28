import math

import pytest

from aletheia.evaluation.metrics import mrr_at_k, ndcg_at_k, percentile, recall_at_k

RANKED = ["a", "x", "a", "b", "y", "c"]  # documents of the ranked chunks


def test_recall_counts_documents_not_chunks() -> None:
    assert recall_at_k(RANKED, {"a", "b"}, k=3) == 0.5
    assert recall_at_k(RANKED, {"a", "b"}, k=4) == 1.0
    assert recall_at_k(RANKED, {"z"}, k=6) == 0.0


def test_mrr_uses_first_relevant_rank_within_k() -> None:
    assert mrr_at_k(RANKED, {"b"}, k=10) == 0.25
    assert mrr_at_k(RANKED, {"b"}, k=3) == 0.0
    assert mrr_at_k(RANKED, {"a", "b"}, k=10) == 1.0


def test_ndcg_hand_computed() -> None:
    # relevant a (rank 1) and b (rank 4); the second "a" chunk at rank 3 earns nothing.
    dcg = 1 / math.log2(2) + 1 / math.log2(5)
    ideal = 1 / math.log2(2) + 1 / math.log2(3)
    assert ndcg_at_k(RANKED, {"a", "b"}, k=10) == pytest.approx(dcg / ideal)


def test_ndcg_perfect_and_empty() -> None:
    assert ndcg_at_k(["a", "b"], {"a", "b"}, k=10) == pytest.approx(1.0)
    assert ndcg_at_k(["x", "y"], {"a"}, k=10) == 0.0


def test_metrics_reject_items_without_relevant_documents() -> None:
    with pytest.raises(ValueError):
        recall_at_k(RANKED, set(), k=5)
    with pytest.raises(ValueError):
        ndcg_at_k(RANKED, set(), k=5)


def test_nearest_rank_percentile() -> None:
    values = [float(v) for v in range(1, 101)]
    assert percentile(values, 50) == 50.0
    assert percentile(values, 95) == 95.0
    assert percentile([7.0], 99) == 7.0
    assert math.isnan(percentile([], 50))
