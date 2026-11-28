"""Golden set: the versioned questions every retrieval and generation change is measured against.

Each line of ``evaluations/golden_set.jsonl`` is one :class:`GoldenItem`.
See ``docs/evaluation/golden-set-guidelines.md`` for how to write them.
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class Category(StrEnum):
    FACTUAL = "factual"  # one fact, one source
    PROCEDURAL = "procedural"  # "how do I ...", steps from one or more sections
    MULTI_HOP = "multi_hop"  # needs two or more sources combined
    UNANSWERABLE = "unanswerable"  # nothing in the corpus answers it
    ACCESS_DENIED = "access_denied"  # answer exists, but not for the asking group


class Behavior(StrEnum):
    ANSWER = "answer"
    REFUSE_NOT_FOUND = "refuse_not_found"
    REFUSE_NO_ACCESS = "refuse_no_access"


_BEHAVIOR_BY_CATEGORY = {
    Category.UNANSWERABLE: Behavior.REFUSE_NOT_FOUND,
    Category.ACCESS_DENIED: Behavior.REFUSE_NO_ACCESS,
}


class SourceRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(
        pattern=r"^content/handbook/[\w./-]+\.md$",
        description="File path inside the corpus repository.",
    )
    section: str | None = Field(default=None, description="Heading the answer lives under.")


class GoldenItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^q-\d{4}$")
    question: str = Field(min_length=10)
    asked_as: list[str] = Field(min_length=1, description="Groups of the user asking.")
    category: Category
    expected_behavior: Behavior
    department: str
    difficulty: Literal["easy", "medium", "hard"]
    reference_answer: str | None = None
    expected_sources: list[SourceRef] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        implied = _BEHAVIOR_BY_CATEGORY.get(self.category, Behavior.ANSWER)
        if self.expected_behavior is not implied:
            raise ValueError(f"category {self.category.value!r} implies behavior {implied.value!r}")
        if self.expected_behavior is Behavior.ANSWER and not self.reference_answer:
            raise ValueError("answerable questions need a reference_answer")
        if self.expected_behavior is Behavior.REFUSE_NOT_FOUND and self.expected_sources:
            raise ValueError("unanswerable questions cannot have expected_sources")
        if self.expected_behavior is not Behavior.REFUSE_NOT_FOUND and not self.expected_sources:
            raise ValueError("this category needs at least one expected source")
        if self.category is Category.MULTI_HOP and len(self.expected_sources) < 2:
            raise ValueError("multi_hop questions need two or more expected sources")
        return self


class GoldenSetError(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def load_golden_set(path: Path) -> list[GoldenItem]:
    """Parse and validate every line; report all problems at once, with line numbers."""
    items: list[GoldenItem] = []
    problems: list[str] = []
    seen: dict[str, int] = {}

    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            item = GoldenItem.model_validate(json.loads(raw))
        except json.JSONDecodeError as exc:
            problems.append(f"line {lineno}: invalid JSON ({exc.msg})")
            continue
        except ValidationError as exc:
            for err in exc.errors():
                where = ".".join(str(p) for p in err["loc"]) or "item"
                problems.append(f"line {lineno}: {where}: {err['msg']}")
            continue
        if item.id in seen:
            problems.append(
                f"line {lineno}: duplicate id {item.id} (first on line {seen[item.id]})"
            )
            continue
        seen[item.id] = lineno
        items.append(item)

    if problems:
        raise GoldenSetError(problems)
    return items


@dataclass(frozen=True)
class Targets:
    """Minimum shape of a golden set worth benchmarking against (see the guidelines doc)."""

    min_items: int = 100
    min_departments: int = 4
    min_share: dict[Category, float] = field(
        default_factory=lambda: {
            Category.MULTI_HOP: 0.15,
            Category.UNANSWERABLE: 0.10,
            Category.ACCESS_DENIED: 0.10,
        }
    )


@dataclass(frozen=True)
class Summary:
    total: int
    by_category: Counter[str]
    by_department: Counter[str]
    by_difficulty: Counter[str]


def summarize(items: list[GoldenItem]) -> Summary:
    return Summary(
        total=len(items),
        by_category=Counter(i.category.value for i in items),
        by_department=Counter(i.department for i in items),
        by_difficulty=Counter(i.difficulty for i in items),
    )


def unmet_targets(summary: Summary, targets: Targets) -> list[str]:
    gaps: list[str] = []
    if summary.total < targets.min_items:
        gaps.append(f"{summary.total} items, target is {targets.min_items}")
    if len(summary.by_department) < targets.min_departments:
        gaps.append(
            f"{len(summary.by_department)} departments, target is {targets.min_departments}"
        )
    for category, share in targets.min_share.items():
        have = summary.by_category[category.value]
        need = max(1, round(share * max(summary.total, targets.min_items)))
        if have < need:
            gaps.append(f"{have} {category.value} items, target is {need}")
    return gaps


def missing_sources(items: list[GoldenItem], corpus_root: Path) -> list[str]:
    """Expected sources that do not exist in the fetched corpus."""
    return sorted(
        f"{item.id}: {src.path}"
        for item in items
        for src in item.expected_sources
        if not (corpus_root / src.path).is_file()
    )
