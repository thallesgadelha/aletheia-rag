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
        return [float(s) for s in self._impl.rerank(query, list(passages), batch_size=32)]
