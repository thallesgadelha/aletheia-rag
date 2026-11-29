"""Cross-encoder reranking: score (query, passage) pairs jointly, more precise than vectors."""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol


class Reranker(Protocol):
    name: str

    def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


class FastEmbedReranker:
    def __init__(self, model: str, cache_dir: Path) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.name = model
        self._impl = TextCrossEncoder(model_name=model, cache_dir=str(cache_dir))

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        # One pair per batch: a batch is padded to its longest pair, and passages vary a lot in
        # length. Measured on the golden set (20 pairs per query, CPU): p50 637 → 264 ms,
        # p95 1152 → 321 ms, scores identical (ADR-0015).
        return [float(s) for s in self._impl.rerank(query, list(passages), batch_size=1)]
