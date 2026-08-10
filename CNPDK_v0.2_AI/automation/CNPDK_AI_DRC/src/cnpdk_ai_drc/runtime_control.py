"""File-based UI/worker control channel, safe across Windows processes."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path


def _control_dir() -> Path | None:
    value = os.environ.get("CNPDK_CONTROL_DIR", "").strip()
    return Path(value) if value else None


def emit_progress(event: str, **payload: object) -> None:
    value = os.environ.get("CNPDK_PROGRESS_FILE", "").strip()
    if not value:
        return
    path = Path(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "event": event,
        **payload,
    }
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def safe_checkpoint(stage: str, **payload: object) -> bool:
    """Wait on pause only between transactions; return True on stop request."""
    directory = _control_dir()
    emit_progress("CHECKPOINT", stage=stage, **payload)
    if directory is None:
        return False
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "stop.request").exists():
        return True
    paused = False
    while (directory / "pause.request").exists():
        if not paused:
            emit_progress("PAUSED", stage=stage)
            paused = True
        if (directory / "stop.request").exists():
            return True
        time.sleep(0.25)
    if paused:
        emit_progress("RESUMED", stage=stage)
    return (directory / "stop.request").exists()
