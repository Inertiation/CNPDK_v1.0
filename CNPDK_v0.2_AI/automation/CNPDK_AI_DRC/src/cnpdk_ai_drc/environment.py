"""Fail-fast checks for the user's Windows/KLayout installation."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass

from .config import ProjectConfig


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    detail: str


def check_environment(config: ProjectConfig) -> list[CheckResult]:
    checks: list[CheckResult] = []
    paths = {
        "KLayout executable": config.tools.klayout,
        "Python executable": config.tools.python,
        "Technology file": config.tools.technology,
        "Layer properties": config.tools.layer_properties,
        "DRC deck": config.tools.drc_deck,
        "LVS deck": config.tools.lvs_deck,
        "PCell directory": config.tools.pcell_directory,
        "Input GDS": config.input_gds,
        "Reference netlist": config.reference_netlist,
    }
    for name, path in paths.items():
        checks.append(
            CheckResult(name, "PASS" if path.exists() else "FAIL", str(path))
        )

    checks.append(
        CheckResult(
            "Controller Python",
            "PASS" if sys.version_info >= (3, 10) else "FAIL",
            sys.version.split()[0],
        )
    )
    if config.tools.lvs_deck.is_file():
        text = config.tools.lvs_deck.read_text(encoding="utf-8", errors="replace")
        correct = bool(re.search(r"metal3_label\s*=\s*labels\(42,\s*10\)", text))
        checks.append(
            CheckResult(
                "M3 label consistency",
                "PASS" if correct else "FAIL",
                "Expected metal3_label = labels(42, 10)",
            )
        )
    key_present = bool(os.environ.get(config.api.api_key_env, "").strip())
    checks.append(
        CheckResult(
            "DeepSeek API key",
            "PASS" if key_present else "WARN",
            f"Environment variable {config.api.api_key_env}",
        )
    )
    checks.append(
        CheckResult(
            "Multi-plan safety policy",
            "PASS"
            if config.repair.protect_power_width
            and config.repair.protect_power_via_count
            else "WARN",
            (
                f"plans={config.repair.max_plans}, "
                f"transactions/plan={config.repair.max_transactions_per_plan}, "
                f"protect_power_width={config.repair.protect_power_width}, "
                f"protect_power_via_count={config.repair.protect_power_via_count}"
            ),
        )
    )
    return checks
