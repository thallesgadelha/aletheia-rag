"""Evaluation corpus manifest (``evaluations/corpus.toml``) and its access-control mapping."""

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from aletheia.evaluation.golden_set import Behavior, GoldenItem

PUBLIC_GROUP = "all-employees"


class CorpusSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z0-9-]+$")
    repository: str
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    root: str


class CorpusSection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(pattern=r"^[a-z0-9-]+$")
    group: str = Field(pattern=r"^[a-z0-9-]+$")


class CorpusManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source: CorpusSource
    sections: list[CorpusSection] = Field(min_length=1)

    @property
    def groups(self) -> set[str]:
        return {s.group for s in self.sections}

    def sparse_paths(self, only: set[str] | None = None) -> list[str]:
        return [
            f"{self.source.root}/{s.path}" for s in self.sections if only is None or s.path in only
        ]

    def group_for(self, doc_path: str) -> str | None:
        """Access group that owns a document path, or None if it is outside the corpus."""
        for section in self.sections:
            if doc_path.startswith(f"{self.source.root}/{section.path}/"):
                return section.group
        return None

    def can_read(self, groups: list[str], doc_path: str) -> bool:
        owner = self.group_for(doc_path)
        return owner is not None and (owner == PUBLIC_GROUP or owner in groups)


def load_manifest(path: Path) -> CorpusManifest:
    with path.open("rb") as fh:
        return CorpusManifest.model_validate(tomllib.load(fh))


def acl_problems(items: list[GoldenItem], manifest: CorpusManifest) -> list[str]:
    """Golden items whose expected behavior contradicts the corpus access mapping."""
    problems: list[str] = []
    known = manifest.groups | {PUBLIC_GROUP}
    for item in items:
        unknown = sorted(set(item.asked_as) - known)
        if unknown:
            problems.append(f"{item.id}: unknown groups {unknown}")
        for src in item.expected_sources:
            if manifest.group_for(src.path) is None:
                problems.append(f"{item.id}: {src.path} is outside every corpus section")
                continue
            readable = manifest.can_read(item.asked_as, src.path)
            if item.expected_behavior is Behavior.ANSWER and not readable:
                problems.append(f"{item.id}: asked_as cannot read {src.path}")
            if item.expected_behavior is Behavior.REFUSE_NO_ACCESS and readable:
                problems.append(f"{item.id}: access_denied, but asked_as can read {src.path}")
    return problems
