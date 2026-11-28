# Golden set guidelines

The golden set (`evaluations/golden_set.jsonl`) is the yardstick for every retrieval and
generation decision. It is written **before** the retrieval code, by reading the corpus, so it
cannot be unconsciously tuned to whatever the system happens to retrieve.

## Workflow

```bash
make corpus        # fetch the pinned handbook subset into data/corpus/gitlab-handbook
make golden-set    # validate schema + ACL consistency, print coverage vs targets
uv run python scripts/validate_golden_set.py --check-sources   # every source path exists
```

1. Open a handbook page, find a fact or procedure a real employee would ask about.
2. Phrase the question the way **a person would ask it**, not with the page's own wording —
   otherwise lexical search looks better than it is.
3. Write the reference answer in one to three sentences, from the page only.
4. Record the file path (and heading, when the page is long) as `expected_sources`.
5. Pick `asked_as` deliberately: who would ask this? Add `access_denied` variants by asking the
   same question as a group that cannot read the source.

## Schema

One JSON object per line. Validation lives in `app/aletheia/evaluation/golden_set.py`.

| Field | Notes |
|---|---|
| `id` | `q-0001`, sequential, never reused |
| `question` | Natural phrasing, ≥ 10 characters |
| `asked_as` | Groups of the asking user (see `evaluations/corpus.toml`); `all-employees` is implicit |
| `category` | `factual` · `procedural` · `multi_hop` · `unanswerable` · `access_denied` |
| `expected_behavior` | Derived from category: `answer` · `refuse_not_found` · `refuse_no_access` |
| `department` | Department the question is about |
| `difficulty` | `easy` · `medium` · `hard` |
| `reference_answer` | Required when the behavior is `answer` |
| `expected_sources` | `[{"path": "content/handbook/...md", "section": "optional heading"}]` |
| `notes` | Anything a reviewer should know (ambiguity, page likely to change) |

Rules enforced by the validator:

- `multi_hop` needs ≥ 2 sources; `unanswerable` has none; everything else has ≥ 1.
- `answer` items must be readable by `asked_as`; `access_denied` items must **not** be.
- With `--check-sources`, every path must exist in the fetched corpus at the pinned commit.

## Coverage targets

| Target | Value | Why |
|---|---|---|
| Items | ≥ 100 | Enough to see differences between retrieval strategies |
| Departments | ≥ 4 | Avoid tuning to one writing style |
| `multi_hop` | ≥ 15 % | Where naive top-k retrieval breaks |
| `unanswerable` | ≥ 10 % | Measures refusal instead of hallucination |
| `access_denied` | ≥ 10 % | Measures leakage — the hard security gate |

Aim for roughly 40 % easy, 40 % medium, 20 % hard.

## Illustrative shape

The paths below are **made up for illustration** — real items must point to real pages.

```json
{"id": "q-0001", "question": "How many days do I have to submit expense reports?", "asked_as": ["engineering"], "category": "factual", "expected_behavior": "answer", "department": "finance", "difficulty": "easy", "reference_answer": "…", "expected_sources": [{"path": "content/handbook/finance/expenses/index.md", "section": "Deadlines"}]}
{"id": "q-0002", "question": "What is the escalation path during a severity 1 incident?", "asked_as": ["sales"], "category": "access_denied", "expected_behavior": "refuse_no_access", "department": "engineering", "difficulty": "medium", "expected_sources": [{"path": "content/handbook/engineering/incident-management/index.md"}]}
{"id": "q-0003", "question": "Does Acme offer a company car?", "asked_as": ["people"], "category": "unanswerable", "expected_behavior": "refuse_not_found", "department": "people", "difficulty": "easy"}
```

## Versioning

- The golden set is code: changes go through PRs and CI validates them.
- Never edit an item to make a metric look better. If an item is wrong, fix it in a dedicated
  commit that says why, and re-run the benchmark.
- When the corpus commit in `corpus.toml` changes, re-run `--check-sources` and review failures.
