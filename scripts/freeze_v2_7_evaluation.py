"""Refresh the V2-7 freeze before the FIRST paid run; never changes cases."""

import json
from pathlib import Path

from app.evaluation.v2_7_audit import environment_snapshot, execution_paths
from app.evaluation.v2_7_large_holdout import hash_path


ROOT = Path(__file__).resolve().parents[1]


def build_frozen_manifest() -> dict:
    if (ROOT / "data/evaluation/reports/v2_7_formal_attempt_claim.json").exists():
        raise ValueError(
            "Formal attempt exists; cannot re-freeze this independent evaluation."
        )
    manifest = json.loads(
        (ROOT / "data/evaluation/v2_7_large_holdout_manifest.json").read_text()
    )
    manifest["environment"] = environment_snapshot()
    manifest["frozen_files"] = [
        {"path": p, "sha256": hash_path(ROOT / p)} for p in execution_paths(ROOT)
    ]
    return manifest


if __name__ == "__main__":
    # Inspection only: apply the printed manifest with apply_patch, never overwrite
    # evidence automatically or silently re-freeze after a paid attempt.
    print(json.dumps(build_frozen_manifest(), ensure_ascii=False, indent=2))
