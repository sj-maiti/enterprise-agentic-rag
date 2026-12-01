"""Prepare the two synthetic source generations for the scoped cloud pilot."""

import argparse
from pathlib import Path

from enterprise_rag.synthetic import generate


def prepare(root: Path) -> None:
    """Create fresh input directories with one addition, modification and deletion."""
    root.mkdir(exist_ok=False, parents=True)
    generate(root / "initial")
    changed = generate(root / "changed")
    docs = changed / "docs"
    (docs / "atlas-redis.md").write_text(
        "Atlas Redis cache recovery uses a per-tenant golden key. Rotate the golden key "
        "after recovery completes.",
        encoding="utf-8",
        newline="\n",
    )
    with (docs / "atlas-replay.md").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("\nConfirm the silver checkpoint before replay.\n")
    (docs / "network-triage.pdf").unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    prepare(parser.parse_args().out)
