# Golden set v1

`evaluations/golden_set.jsonl` — 124 items written against the corpus pinned in
`evaluations/corpus.toml` (GitLab Handbook @ `3f489816f1fc`, 2026-11-27).

## Composition

| | company | engineering | security | people | legal | finance | sales | **total** |
|---|---|---|---|---|---|---|---|---|
| factual | 6 | 8 | 5 | 7 | 5 | 5 | 5 | **41** |
| procedural | 4 | 5 | 3 | 4 | 3 | 3 | 3 | **25** |
| multi_hop | 3 | 5 | 3 | 4 | 3 | 3 | 3 | **24** (19 %) |
| unanswerable | 3 | 3 | 2 | 2 | 2 | 2 | 2 | **16** (13 %) |
| access_denied | — | 3 | 3 | 3 | 3 | 3 | 3 | **18** (15 %) |
| **total** | 16 | 24 | 16 | 20 | 16 | 16 | 16 | **124** |

Difficulty: 50 easy · 50 medium · 24 hard. All coverage targets from the
[guidelines](golden-set-guidelines.md) are met; CI runs the validator with `--strict`.

## How it was built

1. Items were drafted per department by AI agents that were required to read each cited page at
   the pinned commit and to paraphrase only what the page states.
2. Unanswerable items were checked by grepping the whole fetched corpus for the key terms and
   synonyms (recorded in each item's `notes`). Access-denied items were checked to make sure the
   answer does not also appear in an `all-employees` section or in the asking group's own section.
3. The merged file passes `validate_golden_set.py --strict --check-sources`: schema, ACL
   consistency, coverage targets, and every source path exists.
4. A random sample of 8 factual/procedural items was re-verified by hand against the source text:
   8/8 correct.

**Open task:** a full human review of all 124 items before the first benchmark run. Mark reviewed
items by adding `"reviewed"` to their notes, and fix wording in dedicated commits.

## Known caveats

- **Date-sensitive items** — q-0006 (FY27 Family & Friends dates), q-0015 (unanswerable: the
  previous year's dates) and the multi-hop items that build on them in engineering, finance and
  sales (q-0103, q-0117 among them). Questions name FY27 explicitly; re-check them when the corpus
  commit moves to a later fiscal year.
- **Heading-less pages** — some legal pages use bold numbered text instead of Markdown headings, so
  the recorded `section` will not match a heading-based chunker. Section-level metrics must treat
  `section` as a hint, not as ground truth.
- **Near-miss unanswerables** — several unanswerable items are deliberately close to real content
  (e.g. FY26 dates when only FY27 is published; an approval matrix that lives in a linked Google
  Doc). They test refusal under temptation, so expect them to be the hardest refusals.

## Contradictions found in the corpus

Writing the set surfaced inconsistencies in the source content. Items avoid these topics; they are
also good material for a "the system should surface conflicting sources" feature later.

| Topic | Conflict |
|---|---|
| Company mission | `company/cadence.md` still quotes the old mission; `company/mission.md` has the new one |
| Contractor expense deadline (iiPay) | Finance index says the 8th of the month; expense policy says the 3rd |
| Opportunity stage reversion | One sales page routes it to sales-support via Chatter; the support routing table assigns it to Sales Operations |
| Parentaly sessions | Two pages say "3–9" and "up to nine" sessions |
| Change-lock exception approver | Step list names the VP Infrastructure Platforms; an older FAQ on the same page names other VPs |
| Weekend deploy windows | Deployments page and change-management page describe different weekend lock windows |
