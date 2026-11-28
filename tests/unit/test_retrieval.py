import math
import uuid

import pytest

from aletheia.ingestion.chunking import Strategy
from aletheia.retrieval.embeddings import HashingEmbedder, get_model, passage_text
from aletheia.retrieval.indexes import index_name
from aletheia.retrieval.search import (
    Candidate,
    SearchConfig,
    SearchMode,
    reciprocal_rank_fusion,
)


def _cands(*names: str) -> list[Candidate]:
    return [Candidate(uuid.uuid5(uuid.NAMESPACE_DNS, n), uuid.uuid4(), 1.0) for n in names]


def _id(name: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_DNS, name)


def test_rrf_rewards_agreement_between_retrievers() -> None:
    lexical = _cands("a", "b", "c")
    vector = _cands("c", "d", "a")

    fused = [c.chunk_id for c in reciprocal_rank_fusion([lexical, vector], k=60)]

    # a: 1/61 + 1/63, c: 1/63 + 1/61 (tie, broken by id), then b and d with one vote each.
    assert set(fused[:2]) == {_id("a"), _id("c")}
    assert set(fused[2:]) == {_id("b"), _id("d")}


def test_rrf_score_formula() -> None:
    fused = reciprocal_rank_fusion([_cands("x"), _cands("y", "x")], k=60)
    scores = {c.chunk_id: c.score for c in fused}
    assert scores[_id("x")] == pytest.approx(1 / 61 + 1 / 62)
    assert scores[_id("y")] == pytest.approx(1 / 61)


def test_rrf_of_one_ranking_preserves_order() -> None:
    ranking = _cands("a", "b", "c")
    assert [c.chunk_id for c in reciprocal_rank_fusion([ranking])] == [c.chunk_id for c in ranking]


def test_hashing_embedder_is_normalized_deterministic_and_word_sensitive() -> None:
    emb = HashingEmbedder()
    a, b = emb.embed_documents(["roll back the deploy", "roll back the deploy"])
    c = emb.embed_query("quarterly sales forecast")

    assert a == b
    assert len(a) == get_model("hashing-384").dim
    assert math.isclose(sum(x * x for x in a), 1.0)
    overlap = sum(
        x * y for x, y in zip(a, emb.embed_query("how to roll back a deploy"), strict=True)
    )
    unrelated = sum(x * y for x, y in zip(a, c, strict=True))
    assert overlap > unrelated


def test_passage_text_prefixes_the_section_trail() -> None:
    assert passage_text("Up to 120 USD.", "Expenses > Meals") == "Expenses > Meals\nUp to 120 USD."
    assert passage_text("Plain.", None) == "Plain."


def test_index_names_fit_postgres_identifier_limit() -> None:
    for model in ("bge-small-en-v1.5", "x" * 80):
        for strategy in Strategy:
            name = index_name(model, strategy.value)
            assert len(name) <= 63
            assert name.isidentifier()


def test_unknown_model_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown embedding model"):
        get_model("gpt-embedding-9000")


def test_config_label() -> None:
    assert SearchConfig(mode=SearchMode.LEXICAL).label == "structure · lexical"
    assert (
        SearchConfig(strategy=Strategy.FIXED, rerank=True).label
        == "fixed · hybrid · bge-small-en-v1.5 · rerank"
    )
