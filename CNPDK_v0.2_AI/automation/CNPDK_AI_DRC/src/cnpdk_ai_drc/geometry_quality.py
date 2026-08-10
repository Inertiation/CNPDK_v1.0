"""Invoke final routing-geometry canonicalization through KLayout."""

from __future__ import annotations

import json
from pathlib import Path

from .process import run_process
from .routing_geometry import GeometryQualityGate, GeometryQualityResult


class GeometryQualityError(RuntimeError):
    pass


def canonicalize_geometry(
    klayout: Path,
    script: Path,
    input_gds: Path,
    output_gds: Path,
    directory: Path,
    timeout: int,
) -> tuple[GeometryQualityResult, dict]:
    directory.mkdir(parents=True, exist_ok=True)
    result_path = directory / "geometry_quality.json"
    process = run_process(
        [
            str(klayout), "-b", "-r", str(script),
            "-rd", f"input_gds={input_gds}",
            "-rd", f"output_gds={output_gds}",
            "-rd", f"result_json={result_path}",
        ],
        directory,
        timeout,
    )
    (directory / "geometry_process.log").write_text(process.output, encoding="utf-8")
    if process.returncode != 0 or not result_path.is_file():
        raise GeometryQualityError("KLayout geometry finalizer failed")
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    result = GeometryQualityGate.evaluate(payload)
    if not result.passed or not output_gds.is_file():
        raise GeometryQualityError(result.reason)
    return result, payload
