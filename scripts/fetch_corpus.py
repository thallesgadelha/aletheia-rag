"""Fetch the evaluation corpus at the commit pinned in evaluations/corpus.toml.

Uses a shallow, blob-filtered, sparse git checkout, so only the configured handbook
sections are downloaded. Re-running is a no-op when the pinned commit is already present.

    uv run python scripts/fetch_corpus.py                 # all sections
    uv run python scripts/fetch_corpus.py --only legal    # quick, small subset
"""

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

from aletheia.evaluation.corpus import CorpusManifest, load_manifest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _current_commit(dest: Path) -> str | None:
    if not (dest / ".git").is_dir():
        return None
    try:
        return _git("rev-parse", "HEAD", cwd=dest)
    except subprocess.CalledProcessError:
        return None


def fetch(manifest: CorpusManifest, dest: Path, only: set[str] | None) -> None:
    src = manifest.source
    paths = manifest.sparse_paths(only)
    if not paths:
        sys.exit(f"no section matches --only {sorted(only or [])}")

    if _current_commit(dest) == src.commit:
        print(f"{dest} already at {src.commit[:12]}; updating sparse paths only")
        _git("sparse-checkout", "set", "--cone", *paths, cwd=dest)
        return

    dest.mkdir(parents=True, exist_ok=True)
    if not (dest / ".git").is_dir():
        _git("init", "--quiet", cwd=dest)
        _git("remote", "add", "origin", src.repository, cwd=dest)
    _git("sparse-checkout", "set", "--cone", *paths, cwd=dest)
    print(f"fetching {src.name} @ {src.commit[:12]} ({len(paths)} sections) ...")
    _git("fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", src.commit, cwd=dest)
    _git("checkout", "--quiet", "--detach", "FETCH_HEAD", cwd=dest)


def report(manifest: CorpusManifest, dest: Path) -> None:
    counts: Counter[str] = Counter()
    root = dest / manifest.source.root
    for section in manifest.sections:
        counts[section.path] = sum(1 for _ in (root / section.path).rglob("*.md"))
    print(f"\n{'section':<18}{'group':<16}{'markdown files':>14}")
    for section in manifest.sections:
        print(f"{section.path:<18}{section.group:<16}{counts[section.path]:>14}")
    print(f"{'total':<34}{sum(counts.values()):>14}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--manifest", type=Path, default=REPO_ROOT / "evaluations/corpus.toml")
    parser.add_argument("--dest", type=Path, help="default: data/corpus/<source name>")
    parser.add_argument("--only", nargs="+", metavar="SECTION", help="fetch only these sections")
    args = parser.parse_args()

    manifest = load_manifest(args.manifest)
    dest = args.dest or REPO_ROOT / "data/corpus" / manifest.source.name
    fetch(manifest, dest, set(args.only) if args.only else None)
    report(manifest, dest)


if __name__ == "__main__":
    main()
