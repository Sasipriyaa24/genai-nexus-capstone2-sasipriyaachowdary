"""Locate the Veldra ops data pack without hard-coding folder nesting."""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def find_pack_dir() -> Path:
    """Return the directory containing backend.py, ops.db, and docs/.

    Checks VELDRA_DATA_DIR, then data/, then data/veldra_ops_pack/ so the
    project works whether the zip was extracted directly into data/ or into a
    nested veldra_ops_pack/ folder.
    """
    candidates: list[Path] = []
    env_dir = os.environ.get("VELDRA_DATA_DIR")
    if env_dir:
        candidates.append(Path(env_dir).expanduser().resolve())
    candidates.extend([
        REPO_ROOT / "data",
        REPO_ROOT / "data" / "veldra_ops_pack",
    ])

    for path in candidates:
        if (path / "backend.py").is_file():
            return path

    searched = ", ".join(str(p) for p in candidates)
    raise FileNotFoundError(
        f"Could not find Veldra ops pack (backend.py). Searched: {searched}. "
        "Unzip veldra_ops_pack.zip into data/ at the repo root."
    )


PACK_DIR = find_pack_dir()
DOCS_DIR = PACK_DIR / "docs"


def load_backend():
    """Import backend.py from the resolved data pack directory."""
    pack_str = str(PACK_DIR)
    if pack_str not in sys.path:
        sys.path.insert(0, pack_str)
    import backend  # type: ignore[import-not-found]

    return backend
