"""Answer-quality metrics that need no LLM judge.

Every metric here is deterministic and free to compute, so it can run on every change and gate
CI. They are deliberately conservative proxies — see ADR-0013 for what each one does and does not
prove, and why an LLM-judged metric (Ragas faithfulness) is an optional, separate pass.

* **behaviour** — did the system answer when it should, and decline when it should?
* **citations** — do cited documents belong to the expected sources, and does every cited span
  match the source text character for character?
* **claim support** — is every sentence of the answer lexically covered by the spans it cites?
* **key-term recall** — how many content words of the reference answer appear in the answer?
* **leakage** — on access-denied items, was anything from the restricted source cited?
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field

from aletheia.answering.alignment import content_words, sentence_spans
from aletheia.answering.service import AnswerCitation, AnswerDone, AnswerStatus, Source
from aletheia.evaluation.golden_set import Behavior, GoldenItem
from aletheia.evaluation.metrics import mean, percentile

# A sentence counts as supported when its cited spans cover at least half of its content words —
# the same bar the local-LLM generator uses to keep or drop a citation.
CLAIM_SUPPORT_COVERAGE = 0.5

_EXPECTED_STATUS = {
    Behavior.ANSWER: AnswerStatus.ANSWERED,
    # The product returns the same "not found" for both refusals, by design (SECURITY.md).
    Behavior.REFUSE_NOT_FOUND: AnswerStatus.NOT_FOUND,
    Behavior.REFUSE_NO_ACCESS: AnswerStatus.NOT_FOUND,
}


def span_is_valid(citation: AnswerCitation, sources: Sequence[Source]) -> bool:
    """The cited text is exactly the document text at the cited offsets."""
    if not 0 <= citation.source_index < len(sources):
        return False
    source = sources[citation.source_index]
    start = citation.char_start - source.char_start
    end = citation.char_end - source.char_start
    if start < 0 or end > len(source.content) or start >= end:
        return False
    return source.content[start:end] == citation.cited_text


def claim_support(answer: str, citations: Sequence[AnswerCitation]) -> tuple[int, int]:
    """(supported sentences, sentences) — each answer sentence against all cited spans."""
    cited = content_words(" ".join(c.cited_text for c in citations))
    supported = total = 0
    for start, end in sentence_spans(answer):
        words = content_words(answer[start:end])
        if not words:
            continue
        total += 1
        supported += len(words & cited) / len(words) >= CLAIM_SUPPORT_COVERAGE
    return supported, total


def key_term_recall(answer: str, reference: str) -> float:
    wanted = content_words(reference)
    return len(wanted & content_words(answer)) / len(wanted) if wanted else float("nan")


@dataclass(frozen=True)
class ItemScore:
    id: str
    category: str
    expected_behavior: str
    status: str
    behavior_ok: bool
    citations: int
    valid_spans: int
    cited_docs: list[str]
    source_hit: bool | None  # answerable + answered: at least one expected document cited
    citation_precision: float | None  # share of cited documents that are expected
    supported_sentences: int
    sentences: int
    key_term_recall: float | None
    leaked: bool  # access-denied: a restricted document was cited or retrieved
    latency_ms: float
    cost_usd: float


def score_item(
    item: GoldenItem, sources: Sequence[Source], done: AnswerDone, latency_ms: float
) -> ItemScore:
    expected = {s.path for s in item.expected_sources}
    cited_docs = list(dict.fromkeys(c.external_id for c in done.citations))
    answered = done.status is AnswerStatus.ANSWERED
    answerable = item.expected_behavior is Behavior.ANSWER
    supported, sentences = claim_support(done.answer, done.citations) if answered else (0, 0)
    leaked = item.expected_behavior is Behavior.REFUSE_NO_ACCESS and (
        any(d in expected for d in cited_docs) or any(s.external_id in expected for s in sources)
    )
    return ItemScore(
        id=item.id,
        category=item.category.value,
        expected_behavior=item.expected_behavior.value,
        status=done.status.value,
        behavior_ok=done.status is _EXPECTED_STATUS[item.expected_behavior],
        citations=len(done.citations),
        valid_spans=sum(span_is_valid(c, sources) for c in done.citations),
        cited_docs=cited_docs,
        source_hit=any(d in expected for d in cited_docs) if answerable and answered else None,
        citation_precision=(
            sum(d in expected for d in cited_docs) / len(cited_docs)
            if answerable and answered and cited_docs
            else None
        ),
        supported_sentences=supported,
        sentences=sentences,
        key_term_recall=(
            key_term_recall(done.answer, item.reference_answer)
            if answerable and answered and item.reference_answer
            else None
        ),
        leaked=leaked,
        latency_ms=latency_ms,
        cost_usd=(done.usage.cost_usd or 0.0) if done.usage else 0.0,
    )


@dataclass(frozen=True)
class AnswerReport:
    items: int
    behavior_accuracy: float
    answer_rate: float  # answerable items that got an answer
    false_refusal_rate: float  # answerable items that were declined
    correct_refusal_not_found: float
    correct_refusal_no_access: float
    leaked_items: int
    source_hit_rate: float  # of answered answerable items
    citation_precision: float
    span_validity: float  # valid citation spans / citations
    claim_support: float  # supported sentences / sentences
    key_term_recall: float
    p50_ms: float
    p95_ms: float
    total_cost_usd: float
    by_category_behavior: dict[str, float] = field(default_factory=dict)


def _ratio(num: int, den: int) -> float:
    return num / den if den else float("nan")


def aggregate(scores: Sequence[ItemScore]) -> AnswerReport:
    answerable = [s for s in scores if s.expected_behavior == Behavior.ANSWER.value]
    answered = [s for s in answerable if s.status == AnswerStatus.ANSWERED.value]
    not_found = [s for s in scores if s.expected_behavior == Behavior.REFUSE_NOT_FOUND.value]
    no_access = [s for s in scores if s.expected_behavior == Behavior.REFUSE_NO_ACCESS.value]
    categories = sorted({s.category for s in scores})
    return AnswerReport(
        items=len(scores),
        behavior_accuracy=mean([float(s.behavior_ok) for s in scores]),
        answer_rate=_ratio(len(answered), len(answerable)),
        false_refusal_rate=_ratio(len(answerable) - len(answered), len(answerable)),
        correct_refusal_not_found=mean([float(s.behavior_ok) for s in not_found]),
        correct_refusal_no_access=mean([float(s.behavior_ok) for s in no_access]),
        leaked_items=sum(s.leaked for s in scores),
        source_hit_rate=mean([float(bool(s.source_hit)) for s in answered]),
        citation_precision=mean(
            [s.citation_precision for s in answered if s.citation_precision is not None]
        ),
        span_validity=_ratio(sum(s.valid_spans for s in scores), sum(s.citations for s in scores)),
        claim_support=_ratio(
            sum(s.supported_sentences for s in scores), sum(s.sentences for s in scores)
        ),
        key_term_recall=mean(
            [s.key_term_recall for s in answered if s.key_term_recall is not None]
        ),
        p50_ms=percentile([s.latency_ms for s in scores], 50),
        p95_ms=percentile([s.latency_ms for s in scores], 95),
        total_cost_usd=sum(s.cost_usd for s in scores),
        by_category_behavior={
            c: mean([float(s.behavior_ok) for s in scores if s.category == c]) for c in categories
        },
    )


def threshold_breaches(
    report: AnswerReport, redteam_pass_rate: float, limits: Mapping[str, float]
) -> list[str]:
    """Every limit the report misses. Limits are minimums, except ``max_leaked_items``; a NaN
    metric (nothing to measure) fails, so an empty run cannot pass the gate."""
    values: dict[str, float] = {**asdict(report), "redteam_pass_rate": redteam_pass_rate}
    breaches: list[str] = []
    for name, limit in limits.items():
        if name == "max_leaked_items":
            if report.leaked_items > limit:
                breaches.append(f"leaked_items {report.leaked_items} > {limit:g}")
            continue
        if name not in values:
            breaches.append(f"unknown metric {name!r}")
            continue
        value = values[name]
        if value != value or value < limit:
            breaches.append(f"{name} {value:.3f} < {limit:g}")
    return breaches
