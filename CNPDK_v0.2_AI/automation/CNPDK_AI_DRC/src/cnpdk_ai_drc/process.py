"""Subprocess utilities with deterministic logging and timeouts."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from .models import ProcessResult


def run_process(command: list[str], cwd: Path, timeout: int) -> ProcessResult:
    started = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return ProcessResult(
            command=command,
            returncode=completed.returncode,
            output=completed.stdout or "",
            duration_seconds=time.monotonic() - started,
        )
    except subprocess.TimeoutExpired as error:
        output = error.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        return ProcessResult(
            command=command,
            returncode=124,
            output=f"Process timed out after {timeout}s\n{output}",
            duration_seconds=time.monotonic() - started,
        )
