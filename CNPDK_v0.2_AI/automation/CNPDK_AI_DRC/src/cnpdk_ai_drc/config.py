"""Configuration loading, normalization and validation."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ConfigError(RuntimeError):
    """Raised when a configuration value is missing or invalid."""


@dataclass(frozen=True)
class ToolPaths:
    klayout: Path
    python: Path
    technology: Path
    layer_properties: Path
    drc_deck: Path
    lvs_deck: Path
    pcell_directory: Path


@dataclass(frozen=True)
class APISettings:
    base_url: str
    model: str
    api_key_env: str
    timeout_seconds: int
    retries: int
    enabled: bool


@dataclass(frozen=True)
class RepairSettings:
    max_iterations: int
    candidates_per_iteration: int
    stagnation_limit: int
    safety_margin_um: float
    process_timeout_seconds: int
    allowed_layers: tuple[tuple[int, int], ...]
    multi_plan_enabled: bool
    max_plans: int
    max_transactions_per_plan: int
    plan_safety_margins_um: tuple[float, ...]
    protect_power_width: bool
    protect_power_via_count: bool
    plan_strategy: str
    allow_rule_transition: bool
    temporary_drc_budget: int
    engineer_prompt: str


@dataclass(frozen=True)
class ProjectConfig:
    config_path: Path
    project_root: Path
    input_gds: Path
    reference_netlist: Path
    runs_directory: Path
    tools: ToolPaths
    api: APISettings
    repair: RepairSettings


def _resolve(value: str, base: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def _resolve_executable(
    value: str,
    base: Path,
    environment_variable: str,
    command_names: tuple[str, ...],
    fallback_candidates: tuple[Path, ...] = (),
) -> Path:
    """Resolve an executable without embedding a developer-machine path.

    ``auto`` first honors an environment override, then searches PATH, and
    finally checks common Windows installation locations.  A non-existent
    placeholder is returned when discovery fails so the existing environment
    checker can report the missing dependency through the UI.
    """
    if str(value).strip().lower() != "auto":
        return _resolve(value, base)

    override = os.environ.get(environment_variable, "").strip()
    if override:
        return Path(override).expanduser().resolve()

    for command in command_names:
        discovered = shutil.which(command)
        if discovered:
            return Path(discovered).resolve()

    for candidate in fallback_candidates:
        if candidate.is_file():
            return candidate.resolve()

    return (base / (command_names[0] + ".not_found")).resolve()


def _required(mapping: dict[str, Any], name: str) -> Any:
    if name not in mapping:
        raise ConfigError(f"Missing configuration key: {name}")
    return mapping[name]


def load_config(path: str | Path) -> ProjectConfig:
    config_path = Path(path).resolve()
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ConfigError(f"Configuration file not found: {config_path}") from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"Invalid JSON in {config_path}: {error}") from error

    root = config_path.parent
    paths = _required(payload, "paths")
    api = _required(payload, "deepseek")
    repair = _required(payload, "repair")
    allowed = tuple(
        (int(item["layer"]), int(item.get("datatype", 0)))
        for item in _required(repair, "allowed_layers")
    )
    margins = tuple(
        float(value)
        for value in repair.get("plan_safety_margins_um", [0.02, 0.07, 0.12])
    )
    max_plans = int(repair.get("max_plans", 3))
    max_transactions = int(repair.get("max_transactions_per_plan", 20))
    if not 1 <= max_plans <= 3:
        raise ConfigError("repair.max_plans must be between 1 and 3")
    if not 1 <= max_transactions <= 100:
        raise ConfigError("repair.max_transactions_per_plan must be between 1 and 100")
    if len(margins) < max_plans or any(value < 0 for value in margins):
        raise ConfigError(
            "repair.plan_safety_margins_um must contain one non-negative value per plan"
        )

    return ProjectConfig(
        config_path=config_path,
        project_root=root,
        input_gds=_resolve(_required(paths, "input_gds"), root),
        reference_netlist=_resolve(_required(paths, "reference_netlist"), root),
        runs_directory=_resolve(_required(paths, "runs_directory"), root),
        tools=ToolPaths(
            klayout=_resolve_executable(
                _required(paths, "klayout_executable"),
                root,
                "KLAYOUT_EXE",
                ("klayout_app.exe", "klayout.exe", "klayout"),
                tuple(
                    Path(folder) / "KLayout" / "klayout_app.exe"
                    for folder in (
                        os.environ.get("ProgramFiles", ""),
                        os.environ.get("LOCALAPPDATA", ""),
                    )
                    if folder
                ),
            ),
            python=(
                Path(sys.executable).resolve()
                if str(_required(paths, "python_executable")).strip().lower()
                == "auto"
                else _resolve(_required(paths, "python_executable"), root)
            ),
            technology=_resolve(_required(paths, "technology_file"), root),
            layer_properties=_resolve(_required(paths, "layer_properties_file"), root),
            drc_deck=_resolve(_required(paths, "drc_deck"), root),
            lvs_deck=_resolve(_required(paths, "lvs_deck"), root),
            pcell_directory=_resolve(_required(paths, "pcell_directory"), root),
        ),
        api=APISettings(
            base_url=str(_required(api, "base_url")).rstrip("/"),
            model=str(_required(api, "model")),
            api_key_env=str(_required(api, "api_key_environment_variable")),
            timeout_seconds=int(api.get("timeout_seconds", 60)),
            retries=int(api.get("retries", 2)),
            enabled=bool(api.get("enabled", True)),
        ),
        repair=RepairSettings(
            max_iterations=min(
                int(repair.get("max_iterations", 20)), max_transactions
            ),
            candidates_per_iteration=int(repair.get("candidates_per_iteration", 3)),
            stagnation_limit=int(repair.get("stagnation_limit", 3)),
            safety_margin_um=float(repair.get("safety_margin_um", 0.02)),
            process_timeout_seconds=int(repair.get("process_timeout_seconds", 300)),
            allowed_layers=allowed,
            multi_plan_enabled=bool(repair.get("multi_plan_enabled", True)),
            max_plans=max_plans,
            max_transactions_per_plan=max_transactions,
            plan_safety_margins_um=margins[:max_plans],
            protect_power_width=bool(repair.get("protect_power_width", True)),
            protect_power_via_count=bool(
                repair.get("protect_power_via_count", True)
            ),
            plan_strategy=str(repair.get("plan_strategy", "MINIMAL_CHANGE")),
            allow_rule_transition=bool(repair.get("allow_rule_transition", True)),
            temporary_drc_budget=max(
                0, int(repair.get("temporary_drc_budget", 50))
            ),
            engineer_prompt=str(repair.get("engineer_prompt", "")).strip(),
        ),
    )
