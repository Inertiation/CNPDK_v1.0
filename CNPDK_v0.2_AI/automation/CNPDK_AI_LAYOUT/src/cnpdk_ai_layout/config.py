from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    root: Path
    klayout: Path
    drc_deck: Path
    lvs_deck: Path
    pcell_directory: Path
    source_netlist: Path
    lvs_reference: Path
    output_root: Path
    api_url: str
    api_model: str
    api_key_env: str
    api_enabled: bool
    api_timeout: int
    engineer_prompt: str
    candidate_count: int
    max_lvs_repair_attempts: int
    max_repair_candidates: int
    timeout: int
    mim_capacitance_relative_tolerance: float
    target_utilization: float
    target_clearance_um: float


def _resolve_executable(value: str, root: Path) -> Path:
    if str(value).strip().lower() != "auto":
        item = Path(value).expanduser()
        return item if item.is_absolute() else (root / item).resolve()

    override = os.environ.get("KLAYOUT_EXE", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    for command in ("klayout_app.exe", "klayout.exe", "klayout"):
        discovered = shutil.which(command)
        if discovered:
            return Path(discovered).resolve()

    for folder in (
        os.environ.get("ProgramFiles", ""),
        os.environ.get("LOCALAPPDATA", ""),
    ):
        if folder:
            candidate = Path(folder) / "KLayout" / "klayout_app.exe"
            if candidate.is_file():
                return candidate.resolve()

    return (root / "klayout_app.exe.not_found").resolve()


def load_config(path: str | Path) -> Config:
    config_path = Path(path).resolve()
    data = json.loads(config_path.read_text(encoding="utf-8"))
    root = config_path.parent
    def resolve(value: str) -> Path:
        item = Path(value)
        return item if item.is_absolute() else (root / item).resolve()
    return Config(
        root=root,
        klayout=_resolve_executable(data["paths"]["klayout_executable"], root),
        drc_deck=resolve(data["paths"]["drc_deck"]),
        lvs_deck=resolve(data["paths"]["lvs_deck"]),
        pcell_directory=resolve(data["paths"]["pcell_directory"]),
        source_netlist=resolve(data["paths"]["source_netlist"]),
        lvs_reference=resolve(data["paths"]["lvs_reference"]),
        output_root=resolve(data["paths"]["output_directory"]),
        api_url=data["deepseek"]["base_url"].rstrip("/"),
        api_model=data["deepseek"]["model"],
        api_key_env=data["deepseek"]["api_key_environment_variable"],
        api_enabled=bool(data["deepseek"].get("enabled", True)),
        api_timeout=min(600, max(30, int(data["deepseek"].get("timeout_seconds", 240)))),
        engineer_prompt=str(data["layout"].get("engineer_prompt", "")).strip(),
        candidate_count=min(10, max(1, int(data["layout"].get("candidate_count", 10)))),
        max_lvs_repair_attempts=min(
            3, max(0, int(data["layout"].get("max_lvs_repair_attempts", 3)))
        ),
        max_repair_candidates=min(
            3, max(0, int(data["layout"].get("max_repair_candidates", 3)))
        ),
        timeout=int(data["layout"].get("process_timeout_seconds", 300)),
        mim_capacitance_relative_tolerance=min(
            0.01,
            max(0.0, float(data.get("verification", {}).get("mim_capacitance_relative_tolerance", 0.001))),
        ),
        target_utilization=min(
            1.0,
            max(0.05, float(data.get("scoring", {}).get("target_utilization", 0.30))),
        ),
        target_clearance_um=max(
            0.1, float(data.get("scoring", {}).get("target_clearance_um", 5.0))
        ),
    )
