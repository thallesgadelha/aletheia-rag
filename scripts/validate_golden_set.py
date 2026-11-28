"""Validate the golden set: schema, ids, access-control consistency and coverage targets.

uv run python scripts/validate_golden_set.py                 # schema + ACL, print coverage
uv run python scripts/validate_golden_set.py --strict        # also fail on unmet targets
uv run python scripts/validate_golden_set.py --check-sources # sources exist in fetched corpus
"""

import argparse
import sys
from pathlib import Path

from aletheia.evaluation.corpus import acl_problems, load_manifest
from aletheia.evaluation.golden_set import (
    GoldenSetError,
    Targets,
    load_golden_set,
    missing_sources,
    summarize,
    unmet_targets,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _fail(title: str, problems: list[str]) -> None:
    print(f"✗ {title}:", file=sys.stderr)
    for p in problems:
        print(f"  - {p}", file=sys.stderr)
    sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", type=Path, default=REPO_ROOT / "evaluations/golden_set.jsonl")
    parser.add_argument("--manifest", type=Path, default=REPO_ROOT / "evaluations/corpus.toml")
    parser.add_argument("--strict", action="store_true", help="fail when targets are unmet")
    parser.add_argument("--check-sources", action="store_true", help="needs `make corpus` first")
    args = parser.parse_args()

    try:
        items = load_golden_set(args.path)
    except GoldenSetError as exc:
        _fail("schema", exc.problems)

    manifest = load_manifest(args.manifest)
    if problems := acl_problems(items, manifest):
        _fail("access control", problems)

    if args.check_sources:
        corpus_root = REPO_ROOT / "data/corpus" / manifest.source.name
        if not corpus_root.is_dir():
            _fail("sources", [f"{corpus_root} not found — run `make corpus`"])
        if missing := missing_sources(items, corpus_root):
            _fail("sources missing from corpus", missing)

    summary = summarize(items)
    print(f"✓ {summary.total} valid items")
    for label, counter in (
        ("category", summary.by_category),
        ("department", summary.by_department),
        ("difficulty", summary.by_difficulty),
    ):
        parts = ", ".join(f"{k}={v}" for k, v in sorted(counter.items())) or "—"
        print(f"  {label:<11} {parts}")

    gaps = unmet_targets(summary, Targets())
    if gaps:
        print("targets not met yet:")
        for gap in gaps:
            print(f"  - {gap}")
        if args.strict:
            sys.exit(1)
    else:
        print("✓ all coverage targets met")


if __name__ == "__main__":
    main()
