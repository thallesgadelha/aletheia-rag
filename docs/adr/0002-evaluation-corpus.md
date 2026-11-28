# ADR-0002: Use a pinned GitLab Handbook subset as the evaluation corpus

- **Status:** Accepted
- **Date:** 2026-11-28

## Context

Retrieval quality cannot be shown without realistic data. Options considered:

| Option | Pros | Cons |
|---|---|---|
| Synthetic company docs written with an LLM | Full control, any ACL layout | Unrealistic, homogeneous style; models "know" what they wrote |
| Public QA benchmarks (e.g. BEIR subsets) | Established metrics | Not enterprise-shaped, no departments or permissions |
| **GitLab Handbook** | Real operating handbook, thousands of pages, organised by department, public | Markdown only; content changes over time |

## Decision

Use a subset of the GitLab Handbook (`gitlab-com/content-sites/handbook`) **pinned to one commit**
in `evaluations/corpus.toml`. Twelve top-level sections (~3,000 files) are mapped to seven access
groups to model departmental permissions. A handful of PDF/DOCX/CSV files will be added in week 1
to exercise the non-Markdown parsers.

The corpus is fetched by `scripts/fetch_corpus.py` (shallow, sparse, blob-filtered clone) into the
gitignored `data/` directory. **It is not redistributed in this repository**; the README credits the
source. The repository's `LICENSE` file covers the GitLab software; before publishing any excerpt of
the content (e.g. in screenshots or the demo), confirm the content license on the handbook site.

## Consequences

- Benchmarks are reproducible: same commit, same files, same golden set.
- The ACL mapping is artificial (the real handbook is public) — stated openly in the docs.
- Bumping the commit is a deliberate change: re-run `--check-sources` and the benchmark.
