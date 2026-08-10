from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.plan_scoring import score_plan


def history(*, passed=True, drc=0, delta=0.2, action="MOVE_VERTICAL_ROUTE_WITH_JUNCTIONS"):
    return {
        "pass_gate": passed,
        "final_drc_count": drc,
        "iterations": [
            {
                "candidates": [
                    {
                        "status": "ACCEPTED",
                        "lvs_status": "PASS" if passed else "FAIL",
                        "modified_shape_count": 2,
                        "proposal": {"action": action, "delta_um": delta},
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


class PlanScoringTest(unittest.TestCase):
    def test_lvs_failure_is_disqualified_not_merely_penalized(self):
        failed = score_plan("A", "MINIMAL", history(passed=False), {"OLD"}, set(), 0.02)
        clean = score_plan("B", "ROBUST", history(delta=2.0), {"OLD"}, set(), 0.12)
        self.assertFalse(failed.eligible)
        self.assertTrue(clean.eligible)
        self.assertLess(clean.rank_key(), failed.rank_key())

    def test_equal_clean_plans_prefer_less_disturbance(self):
        small = score_plan("A", "MINIMAL", history(delta=0.2), {"OLD"}, set(), 0.02)
        large = score_plan("C", "ROBUST", history(delta=1.0), {"OLD"}, set(), 0.12)
        self.assertLess(small.rank_key(), large.rank_key())

    def test_new_drc_category_ranks_before_displacement(self):
        new_error = score_plan("A", "MINIMAL", history(delta=0.1), {"OLD"}, {"NEW"}, 0.02)
        clean = score_plan("B", "ROBUST", history(delta=1.0), {"OLD"}, set(), 0.12)
        self.assertLess(clean.rank_key(), new_error.rank_key())


if __name__ == "__main__":
    unittest.main()
