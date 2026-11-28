import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from aletheia.evaluation.corpus import acl_problems, load_manifest
from aletheia.evaluation.golden_set import (
    GoldenItem,
    GoldenSetError,
    Targets,
    load_golden_set,
    summarize,
    unmet_targets,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LEGAL_DOC = "content/handbook/legal/privacy/index.md"
ENG_DOC = "content/handbook/engineering/on-call/index.md"
COMPANY_DOC = "content/handbook/company/culture/index.md"


def _item(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "q-0001",
        "question": "Who approves a new data processing agreement?",
        "asked_as": ["legal"],
        "category": "factual",
        "expected_behavior": "answer",
        "department": "legal",
        "difficulty": "easy",
        "reference_answer": "The legal team approves it.",
        "expected_sources": [{"path": LEGAL_DOC}],
    }
    return base | overrides


def _write(tmp_path: Path, *items: dict[str, Any]) -> Path:
    path = tmp_path / "golden.jsonl"
    path.write_text("\n".join(json.dumps(i) for i in items) + "\n", encoding="utf-8")
    return path


def test_valid_item_loads(tmp_path: Path) -> None:
    items = load_golden_set(_write(tmp_path, _item()))
    assert [i.id for i in items] == ["q-0001"]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"expected_behavior": "refuse_not_found"}, "implies behavior"),
        ({"reference_answer": None}, "need a reference_answer"),
        ({"expected_sources": []}, "at least one expected source"),
        ({"category": "multi_hop"}, "two or more expected sources"),
        (
            {"category": "unanswerable", "expected_behavior": "refuse_not_found"},
            "cannot have expected_sources",
        ),
        ({"expected_sources": [{"path": "../etc/passwd"}]}, "String should match pattern"),
    ],
)
def test_inconsistent_items_are_rejected(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        GoldenItem.model_validate(_item(**overrides))


def test_all_problems_reported_with_line_numbers(tmp_path: Path) -> None:
    path = _write(tmp_path, _item(), _item(), _item(id="bad"))

    with pytest.raises(GoldenSetError) as exc:
        load_golden_set(path)

    assert any("line 2: duplicate id q-0001" in p for p in exc.value.problems)
    assert any(p.startswith("line 3: id:") for p in exc.value.problems)


def test_targets_report_missing_coverage() -> None:
    summary = summarize([GoldenItem.model_validate(_item())])
    gaps = unmet_targets(summary, Targets())

    assert "1 items, target is 100" in gaps
    assert any("access_denied" in g for g in gaps)


def test_acl_consistency_against_real_manifest() -> None:
    manifest = load_manifest(REPO_ROOT / "evaluations/corpus.toml")
    items = [
        # fine: legal reads legal; anyone reads company
        GoldenItem.model_validate(_item()),
        GoldenItem.model_validate(
            _item(id="q-0002", asked_as=["sales"], expected_sources=[{"path": COMPANY_DOC}])
        ),
        # wrong: sales cannot read engineering, yet the item expects an answer
        GoldenItem.model_validate(
            _item(id="q-0003", asked_as=["sales"], expected_sources=[{"path": ENG_DOC}])
        ),
        # wrong: access_denied, but legal can read the legal doc
        GoldenItem.model_validate(
            _item(id="q-0004", category="access_denied", expected_behavior="refuse_no_access")
        ),
        # wrong: unknown group
        GoldenItem.model_validate(_item(id="q-0005", asked_as=["marketing"])),
    ]

    problems = acl_problems(items, manifest)

    assert problems == [
        f"q-0003: asked_as cannot read {ENG_DOC}",
        f"q-0004: access_denied, but asked_as can read {LEGAL_DOC}",
        "q-0005: unknown groups ['marketing']",
        f"q-0005: asked_as cannot read {LEGAL_DOC}",
    ]


def test_committed_golden_set_is_valid() -> None:
    load_golden_set(REPO_ROOT / "evaluations/golden_set.jsonl")
