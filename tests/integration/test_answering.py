"""Grounded answering end to end: API → RLS retrieval → generator → grounding rules → JSON/SSE.

A scripted generator stands in for Claude (no paid calls) and records every chunk it is given,
which lets the tests prove what *reaches the model* — not only what reaches the user.
"""

import json
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from aletheia.answering.generator import (
    CitationEvent,
    Completed,
    ExtractiveGenerator,
    GenerationEvent,
    TextDelta,
    absolute_citation,
)
from aletheia.answering.prompt import NO_ANSWER
from aletheia.answering.service import NOT_FOUND_MESSAGE, REFUSED_MESSAGE
from aletheia.core.config import Settings
from aletheia.main import create_app
from aletheia.retrieval.search import RetrievedChunk
from tests.integration.scenario import MODEL, ROLLBACK_QUESTION, World

pytestmark = pytest.mark.integration

Script = Callable[[str, Sequence[RetrievedChunk]], list[GenerationEvent]]


def cite_first_sentence(question: str, chunks: Sequence[RetrievedChunk]) -> list[GenerationEvent]:
    content = chunks[0].content
    end = content.index(".") + 1
    citation = absolute_citation(chunks, 0, 0, end, content[:end])
    assert citation is not None
    return [
        TextDelta("Run the rollback pipeline "),
        TextDelta("and page the on-call engineer."),
        CitationEvent(citation),
        Completed("claude-opus-5-5", "end_turn", input_tokens=1000, output_tokens=50),
    ]


class ScriptedGenerator:
    name = "scripted"

    def __init__(self, script: Script) -> None:
        self.script = script
        self.seen: list[list[RetrievedChunk]] = []

    async def stream(
        self, question: str, chunks: Sequence[RetrievedChunk]
    ) -> AsyncIterator[GenerationEvent]:
        self.seen.append(list(chunks))
        for event in self.script(question, chunks):
            yield event


class FailingGenerator:
    name = "failing"

    async def stream(
        self, question: str, chunks: Sequence[RetrievedChunk]
    ) -> AsyncIterator[GenerationEvent]:
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        raise anthropic.AuthenticationError(
            "invalid x-api-key", response=httpx2.Response(401, request=request), body=None
        )
        yield  # pragma: no cover — makes this an async generator


@pytest.fixture
def settings(database_url: str, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        database_url=SecretStr(database_url),
        storage_dir=tmp_path,
        ingest_queue=f"test.ask.{uuid.uuid4().hex[:8]}",
        embedding_models=[MODEL],
        default_embedding_model=MODEL,
        reranker_model=None,
        llm_provider="extractive",
    )


async def _ask(
    world: World,
    settings: Settings,
    generator: object,
    user: str,
    question: str,
    *,
    path: str = "/v1/ask",
    **body: object,
) -> httpx2.Response:
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        app.state.generator = generator
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://t") as api:
            return await api.post(
                path,
                headers={"X-Tenant-Id": str(world.tenant_id), "X-User-Id": str(world.users[user])},
                json={"question": question, **body},
            )


def _sse_events(text: str) -> list[tuple[str, dict[str, object]]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


async def test_grounded_answer_with_exact_citation(world: World, settings: Settings) -> None:
    gen = ScriptedGenerator(cite_first_sentence)
    response = await _ask(world, settings, gen, "bob", ROLLBACK_QUESTION)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "answered"
    assert body["answer"] == "Run the rollback pipeline and page the on-call engineer."
    (citation,) = body["citations"]
    assert citation["external_id"] == "rollback.md"
    assert citation["section"] == "Rollback"
    # The absolute span points at exactly the cited text inside the cited chunk.
    source = body["sources"][citation["source_index"]]
    chunk = gen.seen[0][citation["source_index"]]
    offset = citation["char_start"] - source["char_start"]
    assert chunk.content[offset : offset + len(citation["cited_text"])] == citation["cited_text"]
    assert body["usage"] == {
        "model": "claude-opus-5-5",
        "input_tokens": 1000,
        "output_tokens": 50,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "cost_usd": 0.005,
    }


async def test_restricted_chunks_never_reach_the_model(world: World, settings: Settings) -> None:
    """Alice (sales) asks with the runbook's own words: the model never sees the runbook, and
    the answer is indistinguishable from "not found" (no existence oracle)."""
    gen = ScriptedGenerator(lambda q, c: [TextDelta(NO_ANSWER), Completed("m", "end_turn", 1, 1)])
    response = await _ask(world, settings, gen, "alice", ROLLBACK_QUESTION)

    assert all(c.external_id != "rollback.md" for call in gen.seen for c in call)
    body = response.json()
    assert body["status"] == "not_found"
    assert body["answer"] == NOT_FOUND_MESSAGE
    assert "rollback.md" not in {s["external_id"] for s in body["sources"]}


async def test_uncited_answers_are_not_shown(world: World, settings: Settings) -> None:
    script: Script = lambda q, c: [  # noqa: E731
        TextDelta("Probably restart the server."),
        Completed("claude-opus-5-5", "end_turn", 10, 5),
    ]
    body = (await _ask(world, settings, ScriptedGenerator(script), "bob", ROLLBACK_QUESTION)).json()

    assert body["status"] == "not_found"
    assert body["answer"] == NOT_FOUND_MESSAGE
    assert body["citations"] == []


async def test_model_refusal_is_reported_as_refused(world: World, settings: Settings) -> None:
    script: Script = lambda q, c: [Completed("claude-opus-5-5", "refusal", 10, 0)]  # noqa: E731
    body = (await _ask(world, settings, ScriptedGenerator(script), "bob", ROLLBACK_QUESTION)).json()

    assert (body["status"], body["answer"]) == ("refused", REFUSED_MESSAGE)


async def test_no_evidence_means_no_model_call(world: World, settings: Settings) -> None:
    gen = ScriptedGenerator(cite_first_sentence)
    body = (await _ask(world, settings, gen, "bob", "zyxwvut qqqq", mode="lexical")).json()

    assert gen.seen == []
    assert (body["status"], body["sources"], body["usage"]) == ("not_found", [], None)


async def test_stream_emits_sources_deltas_citations_then_done(
    world: World, settings: Settings
) -> None:
    gen = ScriptedGenerator(cite_first_sentence)
    response = await _ask(world, settings, gen, "bob", ROLLBACK_QUESTION, path="/v1/ask/stream")

    assert response.headers["content-type"].startswith("text/event-stream")
    events = _sse_events(response.text)
    names = [name for name, _ in events]
    assert names == ["sources", "delta", "delta", "citation", "done"]
    assert events[-1][1]["status"] == "answered"


async def test_stream_never_leaks_the_sentinel(world: World, settings: Settings) -> None:
    script: Script = lambda q, c: [  # noqa: E731
        TextDelta("NO_"),
        TextDelta("ANSWER"),
        Completed("claude-opus-5-5", "end_turn", 10, 2),
    ]
    response = await _ask(
        world, settings, ScriptedGenerator(script), "bob", ROLLBACK_QUESTION, path="/v1/ask/stream"
    )

    events = _sse_events(response.text)
    assert [name for name, _ in events] == ["sources", "done"]
    assert "NO_" not in response.text
    assert events[-1][1]["answer"] == NOT_FOUND_MESSAGE


async def test_provider_auth_errors_become_503_and_sse_error(
    world: World, settings: Settings
) -> None:
    plain = await _ask(world, settings, FailingGenerator(), "bob", ROLLBACK_QUESTION)
    streamed = await _ask(
        world, settings, FailingGenerator(), "bob", ROLLBACK_QUESTION, path="/v1/ask/stream"
    )

    assert plain.status_code == 503
    assert [name for name, _ in _sse_events(streamed.text)] == ["sources", "error"]


async def test_extractive_generator_is_grounded(world: World, settings: Settings) -> None:
    """The default offline generator (llm_provider="extractive") answers with a real citation."""
    body = (await _ask(world, settings, ExtractiveGenerator(), "bob", ROLLBACK_QUESTION)).json()

    assert body["status"] == "answered"
    assert body["citations"][0]["external_id"] == "rollback.md"
    assert body["citations"][0]["cited_text"] in body["answer"]
