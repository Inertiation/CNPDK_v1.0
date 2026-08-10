"""Repository-local launcher; no package installation is required."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
