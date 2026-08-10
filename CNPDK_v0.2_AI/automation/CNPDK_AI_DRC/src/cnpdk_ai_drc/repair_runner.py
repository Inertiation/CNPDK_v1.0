"""Invoke the isolated KLayout geometry-repair worker."""

from __future__ import annotations

import json
from pathlib import Path

from .models import ProcessResult, RepairProposal
from .process import run_process


class RepairExecutionError(RuntimeError):
    pass


def apply_proposal(
    klayout: Path,
    script: Path,
    input_gds: Path,
    output_gds: Path,
    proposal: RepairProposal,
    directory: Path,
    timeout: int,
) -> tuple[dict, ProcessResult]:
    directory.mkdir(parents=True, exist_ok=True)
    proposal_path = directory / "proposal.json"
    result_path = directory / "repair_result.json"
    proposal_path.write_text(
        json.dumps(proposal.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    command = [
        str(klayout),
        "-b",
        "-r",
        str(script),
        "-rd",
        f"input_gds={input_gds}",
        "-rd",
        f"output_gds={output_gds}",
        "-rd",
        f"proposal_json={proposal_path}",
        "-rd",
        f"result_json={result_path}",
    ]
    process = run_process(command, directory, timeout)
    (directory / "repair_process.log").write_text(process.output, encoding="utf-8")
    if not result_path.is_file():
        raise RepairExecutionError(
            f"Repair worker returned {process.returncode} without a result file"
        )
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    if process.returncode != 0 or payload.get("status") != "PASS":
        raise RepairExecutionError(payload.get("error", "KLayout repair failed"))
    if not output_gds.is_file():
        raise RepairExecutionError("Repair worker did not create candidate GDS")
    return payload, process
