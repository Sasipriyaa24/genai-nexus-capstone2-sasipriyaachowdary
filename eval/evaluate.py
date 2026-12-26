#!/usr/bin/env python3
"""Run the custom 10-task evaluation suite (eval/test_set.json) using Veldra's score.py.

Usage:
    python eval/evaluate.py
    python eval/evaluate.py --only T01,T05
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_SET = REPO_ROOT / "eval" / "test_set.json"


def _find_score_py() -> Path:
    for candidate in (
        REPO_ROOT / "data" / "score.py",
        REPO_ROOT / "data" / "veldra_ops_pack" / "score.py",
    ):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Could not find score.py under data/ or data/veldra_ops_pack/.")


def main() -> int:
    score_py = _find_score_py()
    cmd = [sys.executable, str(score_py), "--tasks", str(TEST_SET), *sys.argv[1:]]
    return subprocess.call(cmd, cwd=str(REPO_ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
