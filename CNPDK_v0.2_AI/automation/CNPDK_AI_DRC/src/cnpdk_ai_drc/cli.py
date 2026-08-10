"""Command-line interface for environment checks and repair runs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import ConfigError, load_config
from .controller import ControllerError, RepairController
from .environment import check_environment
from .multi_plan import MultiPlanController


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="CNPDK AI DRC",
        description="Constraint-driven AI-assisted CNPDK DRC repair prototype",
    )
    parser.add_argument(
        "command", choices=("check", "run"), help="check environment or run repair"
    )
    parser.add_argument("--config", default="config.json", help="configuration JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_config(args.config)
        checks = check_environment(config)
        if args.command == "check":
            print("CNPDK AI DRC Environment Check")
            print("=" * 72)
            for check in checks:
                print(f"[{check.status:4}] {check.name}: {check.detail}")
            failures = [item for item in checks if item.status == "FAIL"]
            print("=" * 72)
            print("PASS" if not failures else f"FAIL: {len(failures)} blocking issue(s)")
            return 0 if not failures else 2

        failures = [item for item in checks if item.status == "FAIL"]
        if failures:
            for item in failures:
                print(f"[FAIL] {item.name}: {item.detail}", file=sys.stderr)
            print("Run 01_check_environment.bat and fix blocking issues.", file=sys.stderr)
            return 2
        if config.repair.multi_plan_enabled:
            run_dir = MultiPlanController(config).run()
            report = json.loads(
                (run_dir / "selection_report.json").read_text(encoding="utf-8")
            )
        else:
            run_dir = RepairController(config).run()
            report = json.loads(
                (run_dir / "repair_history.json").read_text(encoding="utf-8")
            )
        passed = bool(report.get("pass_gate"))
        print(f"Repair run finished: {run_dir}")
        print(f"Read summary: {run_dir / 'summary.txt'}")
        if passed:
            print("RESULT: PASS (DRC=0 and LVS=PASS)")
            return 0
        print(
            "RESULT: NOT REPAIRED - inspect best_effort, selection_report.json and plan logs",
            file=sys.stderr,
        )
        return 3
    except (ConfigError, ControllerError, OSError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
