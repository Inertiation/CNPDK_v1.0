"""Run up to three independent repair branches and select by hard-gated score."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .config import ProjectConfig
from .controller import RepairController, sha256
from .marker_parser import parse_lyrdb
from .plan_scoring import PlanScore, score_plan


PLAN_DEFINITIONS = (
    ("A", "MINIMAL_CHANGE"),
    ("B", "CONGESTION_ESCAPE"),
    ("C", "ROBUST_MARGIN"),
)


def _json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _categories(report: Path) -> set[str]:
    return {marker.category for marker in parse_lyrdb(report)}


def _new_run(root: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    result = root / stamp
    suffix = 1
    while result.exists():
        result = root / f"{stamp}_{suffix}"
        suffix += 1
    result.mkdir(parents=True)
    return result


class MultiPlanController:
    def __init__(self, config: ProjectConfig):
        self.config = config

    def run(self) -> Path:
        cfg = self.config
        outer = _new_run(cfg.runs_directory)
        plans_root = outer / "plans"
        plans_root.mkdir()
        records = []
        scores: list[PlanScore] = []
        baseline_categories: set[str] | None = None

        for index, (plan_id, strategy) in enumerate(
            PLAN_DEFINITIONS[: cfg.repair.max_plans]
        ):
            plan_root = plans_root / f"plan_{plan_id}_{strategy.lower()}"
            plan_root.mkdir()
            margin = cfg.repair.plan_safety_margins_um[index]
            plan_repair = replace(
                cfg.repair,
                multi_plan_enabled=False,
                max_iterations=cfg.repair.max_transactions_per_plan,
                safety_margin_um=margin,
                plan_strategy=strategy,
            )
            branch_cfg = replace(
                cfg,
                runs_directory=plan_root,
                repair=plan_repair,
            )
            branch_run = RepairController(branch_cfg).run()
            history_path = branch_run / "repair_history.json"
            history = json.loads(history_path.read_text(encoding="utf-8"))
            baseline_report = Path(history["baseline"]["drc_report"])
            if baseline_categories is None:
                baseline_categories = _categories(baseline_report)
            output_dir = branch_run / (
                "final" if history.get("pass_gate") else "best_effort"
            )
            report_name = (
                "final_DRC.lyrdb"
                if history.get("pass_gate")
                else "remaining_DRC.lyrdb"
            )
            final_categories = _categories(output_dir / report_name)
            score = score_plan(
                plan_id,
                strategy,
                history,
                baseline_categories,
                final_categories,
                margin,
            )
            scores.append(score)
            _json(plan_root / "plan_report.json", score.to_dict())
            records.append(
                {
                    "plan_id": plan_id,
                    "strategy": strategy,
                    "requested_margin_um": margin,
                    "run_directory": str(branch_run),
                    "history": str(history_path),
                    "score": score.to_dict(),
                }
            )

        eligible = sorted((score for score in scores if score.eligible), key=lambda s: s.rank_key())
        selected = eligible[0] if eligible else None
        final = outer / ("final" if selected else "best_effort")
        final.mkdir()

        for record in records:
            plan_id = record["plan_id"]
            branch = Path(record["run_directory"])
            score = next(item for item in scores if item.plan_id == plan_id)
            source_dir = branch / ("final" if score.eligible else "best_effort")
            source_gds = source_dir / (
                "repaired.gds" if score.eligible else "last_verified.gds"
            )
            if source_gds.is_file():
                shutil.copy2(source_gds, final / f"plan_{plan_id}.gds")
            shutil.copy2(
                Path(record["history"]), final / f"plan_{plan_id}_history.json"
            )
            shutil.copy2(
                Path(record["run_directory"]).parent / "plan_report.json",
                final / f"plan_{plan_id}_report.json",
            )

        if selected:
            selected_record = next(
                item for item in records if item["plan_id"] == selected.plan_id
            )
            selected_branch = Path(selected_record["run_directory"])
            selected_final = selected_branch / "final"
            shutil.copy2(selected_final / "repaired.gds", final / "selected_best.gds")
            shutil.copy2(selected_final / "final_DRC.lyrdb", final / "final_DRC.lyrdb")
            shutil.copy2(selected_final / "final_LVS.lvsdb", final / "final_LVS.lvsdb")
            # The stock CNPDK LVS deck searches by the layout top-cell name.
            shutil.copy2(cfg.reference_netlist, final / "TOP_reference.cir")

        selection = {
            "schema_version": 2,
            "mode": "THREE_PLAN_LEXICOGRAPHIC",
            "input_sha256": sha256(cfg.input_gds),
            "max_plans": cfg.repair.max_plans,
            "max_transactions_per_plan": cfg.repair.max_transactions_per_plan,
            "power_net_policy": {
                "allow_width_reduction": not cfg.repair.protect_power_width,
                "allow_via_reduction": not cfg.repair.protect_power_via_count,
            },
            "plans": records,
            "selected_plan": selected.plan_id if selected else None,
            "pass_gate": selected is not None,
            "finished": datetime.now().isoformat(timespec="seconds"),
        }
        _json(outer / "selection_report.json", selection)
        _json(final / "selection_report.json", selection)
        summary = [
            "CNPDK AI DRC Multi-Plan Summary",
            "================================",
            f"Pass gate: {'PASS' if selected else 'FAIL'}",
            f"Plans executed: {len(records)}",
            f"Selected plan: {selected.plan_id if selected else 'NONE'}",
            f"Maximum transactions per plan: {cfg.repair.max_transactions_per_plan}",
            "VDD/VSS width reduction: FORBIDDEN",
            "VDD/VSS via reduction: FORBIDDEN",
            f"Output: {final}",
        ]
        (outer / "summary.txt").write_text("\n".join(summary), encoding="utf-8")
        return outer
