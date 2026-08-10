from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.config import load_config
from cnpdk_ai_drc.multi_plan import MultiPlanController


EMPTY_REPORT = "<?xml version='1.0'?><report-database><items/></report-database>"


class FakeRepairController:
    def __init__(self, config):
        self.config = config

    def run(self):
        run = self.config.runs_directory / "branch_run"
        baseline = run / "baseline"
        final = run / "final"
        baseline.mkdir(parents=True)
        final.mkdir()
        baseline_report = baseline / "DRC.lyrdb"
        baseline_report.write_text(EMPTY_REPORT, encoding="utf-8")
        (final / "final_DRC.lyrdb").write_text(EMPTY_REPORT, encoding="utf-8")
        (final / "repaired.gds").write_bytes(
            self.config.repair.plan_strategy.encode("ascii")
        )
        (final / "final_LVS.lvsdb").write_text("PASS", encoding="utf-8")
        history = {
            "pass_gate": True,
            "final_drc_count": 0,
            "baseline": {"drc_report": str(baseline_report)},
            "iterations": [
                {
                    "candidates": [
                        {
                            "status": "ACCEPTED",
                            "lvs_status": "PASS",
                            "modified_shape_count": 2,
                            "proposal": {
                                "action": "MOVE_VERTICAL_ROUTE_WITH_JUNCTIONS",
                                "delta_um": self.config.repair.safety_margin_um,
                            },
                            "metadata": {
                                "repair": {
                                    "no_unplanned_stubs": True,
                                    "junctions_relocated": True,
                                    "remote_endpoints_preserved": True,
                                }
                            },
                        }
                    ]
                }
            ],
        }
        (run / "repair_history.json").write_text(
            json.dumps(history), encoding="utf-8"
        )
        return run


class MultiPlanTest(unittest.TestCase):
    def test_three_independent_outputs_and_manual_lvs_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            input_gds = temp / "input.gds"
            reference = temp / "reference.cir"
            input_gds.write_bytes(b"GDS")
            reference.write_text(".SUBCKT TOP A\n.ENDS\n", encoding="utf-8")
            cfg = load_config(ROOT / "config.json")
            cfg = replace(
                cfg,
                input_gds=input_gds,
                reference_netlist=reference,
                runs_directory=temp / "runs",
                repair=replace(
                    cfg.repair,
                    multi_plan_enabled=True,
                    max_plans=3,
                    plan_safety_margins_um=(0.02, 0.07, 0.12),
                ),
            )
            with patch(
                "cnpdk_ai_drc.multi_plan.RepairController", FakeRepairController
            ):
                run = MultiPlanController(cfg).run()
            final = run / "final"
            self.assertTrue((final / "plan_A.gds").is_file())
            self.assertTrue((final / "plan_B.gds").is_file())
            self.assertTrue((final / "plan_C.gds").is_file())
            self.assertTrue((final / "selected_best.gds").is_file())
            self.assertTrue((final / "TOP_reference.cir").is_file())
            selection = json.loads(
                (run / "selection_report.json").read_text(encoding="utf-8")
            )
            self.assertEqual(selection["selected_plan"], "A")


if __name__ == "__main__":
    unittest.main()
