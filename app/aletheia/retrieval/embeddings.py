"""Embedding models.

Local ONNX models via ``fastembed`` (no PyTorch, no API key): reproducible, offline, free — the
right default for a benchmark. Hosted models (OpenAI, Voyage, …) plug in behind the same
``Embedder`` protocol and the same registry.

``hashing-384`` is a deterministic bag-of-words embedder with no model download. It is not
semantic beyond word overlap; it exists for tests and for running the stack without models.
"""

import hashlib
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class EmbeddingModel:
    name: str  # stored in chunk_embeddings.model
    dim: int
    provider: str
    provider_model: str


MODELS: dict[str, EmbeddingModel] = {
    m.name: m
    for m in (
        EmbeddingModel("bge-small-en-v1.5", 384, "fastembed", "BAAI/bge-small-en-v1.5"),
        EmbeddingModel("bge-base-en-v1.5", 768, "fastembed", "BAAI/bge-base-en-v1.5"),
        EmbeddingModel("hashing-384", 384, "hashing", "-"),
    )
}


def get_model(name: str) -> EmbeddingModel:
    try:
        return MODELS[name]
    except KeyError:
        raise ValueError(f"unknown embedding model {name!r}; known: {sorted(MODELS)}") from None


class Embedder(Protocol):
    model: EmbeddingModel

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def passage_text(content: str, section: str | None) -> str:
    """What gets embedded for a chunk: its heading trail adds context the content may lack."""
    return f"{section}\n{content}" if section else content


class FastEmbedEmbedder:
    def __init__(self, model: EmbeddingModel, cache_dir: Path, threads: int | None = None) -> None:
        from fastembed import TextEmbedding

        self.model = model
        self._impl = TextEmbedding(
            model_name=model.provider_model, cache_dir=str(cache_dir), threads=threads
        )

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        # batch_size=1 measured fastest on CPU for these passages (54/s vs 13/s at 64 for
        # bge-small): padding a batch to its longest passage costs more than batching saves.
        return [v.tolist() for v in self._impl.passage_embed(list(texts), batch_size=1)]

    def embed_query(self, text: str) -> list[float]:
        return [float(x) for x in next(iter(self._impl.query_embed(text)))]


_WORD = re.compile(r"\w+")


class HashingEmbedder:
    model = MODELS["hashing-384"]

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.model.dim
        for word in _WORD.findall(text.lower()):
            digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.model.dim
            vec[index] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def load_embedder(name: str, cache_dir: Path) -> Embedder:
    model = get_model(name)
    if model.provider == "hashing":
        return HashingEmbedder()
    if model.provider == "fastembed":
        return FastEmbedEmbedder(model, cache_dir)
    raise ValueError(f"no loader for provider {model.provider!r}")
