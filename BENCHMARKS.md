# Benchmarks

> **No results yet.** Numbers appear here only when produced by a script from the versioned golden
> set and the pinned corpus — never typed by hand.

## Setup (to be recorded with every run)

- Corpus: `evaluations/corpus.toml` commit
- Golden set: git SHA of `evaluations/golden_set.jsonl`, item count
- Hardware, embedding model, reranker, LLM, date

## Planned experiments

### Retrieval (week 2) — answerable items

| Chunking | Embedding | Search | Rerank | Recall@5 | Recall@10 | MRR@10 | nDCG@10 | P95 latency |
|---|---|---|---|---|---|---|---|---|
| fixed | — | lexical | — | | | | | |
| fixed | model A | vector | — | | | | | |
| structure-aware | model A | hybrid (RRF) | — | | | | | |
| structure-aware | model A | hybrid (RRF) | cross-encoder | | | | | |
| … | model B | … | … | | | | | |

### Answers (week 3)

| Config | Faithfulness | Answer relevancy | Citation accuracy | Correct refusals | Leakage | Cost / answer |
|---|---|---|---|---|---|---|
| | | | | | | |
