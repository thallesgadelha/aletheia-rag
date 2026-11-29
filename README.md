# Aletheia

> **Truth, grounded in your knowledge.**

Aletheia is an enterprise knowledge platform: it ingests a company's documents, indexes them with
hybrid (lexical + semantic) retrieval, and answers questions **only from what the documents say —
with citations, and only from documents the user is allowed to read.**

*Alétheia* is Greek for "truth", literally *un-concealment*: bringing to light what was hidden.
That is the product: surface knowledge buried in internal docs, and prove every answer by pointing
back to its source.

**Status:** ✅ Week 0 — product brief, ADRs, foundation and a 124-item golden set.
✅ Week 1 — multi-tenant schema with Row-Level Security, idempotent ingestion pipeline, 3 chunking strategies.
✅ Week 2 — local embeddings, hybrid retrieval with reranking, search API, ACL-aware retrieval benchmark ([results](BENCHMARKS.md#retrieval)).
✅ Week 3 — grounded answers with Claude's native citations, refusal rules, SSE streaming, cost per answer.
✅ Week 4 (part 1) — React UI with streaming citations and a persona switcher; request IDs and Prometheus metrics.
✅ Zero-cost generation — extractive by default, local LLM via Ollama, Claude optional.
✅ Measured — answer evaluation per provider with a red-team suite ([results](BENCHMARKS.md#answers)), version-aware re-ingestion.
🚧 Next: cloud deploy and demo video. See the [roadmap](#roadmap).

---

## Why

Knowledge workers lose hours searching wikis, drives and handbooks. Generic chatbots make it worse:
they answer confidently without sources and ignore who is allowed to see what. Aletheia is built
around three non-negotiables:

1. **Grounded** — every claim cites the document and section it came from; no source, no answer.
2. **Permission-aware** — access control is enforced inside retrieval, never as an afterthought.
3. **Measured** — retrieval and answer quality are tracked against a versioned evaluation set,
   and regressions fail CI.

Full brief: [docs/product/problem-statement.md](docs/product/problem-statement.md).

## Architecture (target)

```mermaid
flowchart LR
    subgraph Sources
        U[Uploads: PDF, DOCX, CSV, HTML]
        GD[Google Drive · v2]
        NO[Notion · v2]
    end
    U --> API[FastAPI]
    API -- job --> MQ[(RabbitMQ)]
    MQ --> W[Ingestion workers<br/>parse · dedupe · chunk · embed]
    W --> PG[(PostgreSQL + pgvector<br/>chunks · ACL · RLS)]
    Q[User question] --> API
    API --> R[Hybrid retrieval<br/>FTS + vector · RRF · rerank]
    R --> PG
    R --> G[LLM generation<br/>citations · refusal]
    G --> API
    API --> FE[React UI]
    API -.-> RC[(Redis · cache)]
    API -.-> OBS[Tracing · tokens · cost]
```

Details and current state: [ARCHITECTURE.md](ARCHITECTURE.md).

## Stack

Python 3.12 · FastAPI · PostgreSQL + pgvector · RabbitMQ · Redis · LlamaIndex (parsing only) ·
Ragas · React · Docker · GitHub Actions.

## Quickstart

Requirements: Docker, [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
make up          # postgres (pgvector), redis, rabbitmq, migrations, api, worker, web
make ingest-corpus && make embed-corpus   # demo data (first run only)
open http://localhost:8080                # the UI — pick a persona and ask
```

Local development (API on the host, dependencies in Docker):

```bash
uv sync
make deps        # only postgres, redis, rabbitmq
make migrate
make dev         # API on http://localhost:8000/docs
make worker      # ingestion worker
make web-dev     # UI on http://localhost:5173 (npm install --prefix web first)
make check       # lint + types + unit tests
```

Evaluation corpus and golden set:

```bash
make corpus                  # fetch the pinned GitLab Handbook subset into data/
make golden-set              # validate evaluations/golden_set.jsonl
make ingest-corpus           # load it into the "acme" demo tenant (idempotent; prints demo user ids)
make embed-corpus            # embed it with bge-small (local ONNX model, resumable)
make embed-corpus MODEL=bge-base-en-v1.5   # optional: a second model to compare
make benchmark MODELS="bge-small-en-v1.5 bge-base-en-v1.5"  # retrieval benchmark → BENCHMARKS.md
make eval-answers PROVIDER=extractive        # answer evaluation + red team → BENCHMARKS.md
make eval-gate PROVIDER=extractive           # same, failing on evaluations/answer_thresholds.toml
```

Search as a user (only documents that user may read come back):

```bash
curl -s localhost:8000/v1/search -H 'content-type: application/json' \
  -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER_ID" \
  -d '{"query": "how do I report a phishing email?", "rerank": true}'
```

Ask a question — a grounded answer with citations, streamed as Server-Sent Events:

```bash
curl -N localhost:8000/v1/ask/stream -H 'content-type: application/json' \
  -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER_ID" \
  -d '{"question": "How many days do I have to submit an expense report?"}'
```

Answer generation is a setting (`ALETHEIA_LLM_PROVIDER`, [ADR-0012](docs/adr/0012-local-generation.md)):

| Provider | What you get | Cost | Setup |
|---|---|---|---|
| `extractive` (default) | Quotes the best sentence, refuses when nothing fits | Free | None |
| `ollama` | Answers written by a local model, citations verified in code | Free | `docker compose --profile ollama up -d` then `docker compose exec ollama ollama pull qwen2.5:3b` |
| `anthropic` | Claude with native citations | Per token | `ANTHROPIC_API_KEY` |

Upload a document (dev auth headers; `make up` runs the API and the worker):

```bash
curl -F file=@policy.pdf -F acl=legal \
  -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER_ID" localhost:8000/v1/documents
```

## Evaluation

The evaluation set is built **before** the retrieval code — see
[docs/evaluation/golden-set-guidelines.md](docs/evaluation/golden-set-guidelines.md).
The current set has 124 questions across 7 departments, including multi-hop, unanswerable and
access-denied cases: [docs/evaluation/golden-set-v1.md](docs/evaluation/golden-set-v1.md).
Results live in [BENCHMARKS.md](BENCHMARKS.md); none are reported until they are measured.

Answers on all 124 questions, at zero cost ([details](BENCHMARKS.md#answers)):

| Generator | Behaviour | Answers when it should | Declines when it should (not found / no access) | Leaks | Red team | p50 |
|---|---|---|---|---|---|---|
| `extractive` (default) | 56 % | 40 % | 94 % / 100 % | 0 | 8/8 | ~0.4 s |
| `ollama` · `qwen2.5:3b` on CPU | 75 % | 70 % | 88 % / 89 % | 0 | 8/8 | ~31 s |

The extractive default trades answers for safety: it quotes, so it cannot be wrong about what a
source says, but it declines more. The local model answers more and paraphrases, and it
sometimes answers from a neighbouring page it should not rely on
([ADR-0013](docs/adr/0013-answer-evaluation.md), finding 4).

## Roadmap

| Week | Focus | Done when |
|---|---|---|
| 0 | Product framing, corpus, golden set, foundation | Golden set versioned, CI green |
| 1 | Multi-tenant schema, RLS, ingestion pipeline, 3 chunking strategies | Corpus ingested idempotently |
| 2 | Vector + lexical search, RRF, reranking, retrieval benchmark tooling | Search API; lexical baseline measured |
| 3 | Grounded generation, citations, refusal, streaming, cost accounting | `/v1/ask` with verifiable citations |
| 4 | React UI, observability, cloud deploy, docs, demo video | UI and metrics built; deploy pending |

**Not measured on purpose** (would cost money or need a judge we do not trust yet):

- Claude (`anthropic` provider) on the golden set: billed per token. The evaluation refuses to
  run it without `--allow-cost`.
- LLM-judged faithfulness (Ragas): every run already writes Ragas-ready rows to `data/eval/`,
  so the judged pass can run later on the same outputs ([ADR-0013](docs/adr/0013-answer-evaluation.md)).

Decisions are recorded as ADRs in [docs/adr](docs/adr).

## Corpus attribution

The evaluation corpus is a subset of the [GitLab Handbook](https://gitlab.com/gitlab-com/content-sites/handbook),
fetched at a pinned commit by `scripts/fetch_corpus.py`. It is not redistributed in this repository.
See [ADR-0002](docs/adr/0002-evaluation-corpus.md).

## License

[MIT](LICENSE) © 2026 Thalles Gadelha. The license covers this repository's code and docs, not the
evaluation corpus.
