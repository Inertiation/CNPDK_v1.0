from __future__ import annotations

import sys
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.candidate_generator import SUPPORTED_RULES, group_markers, proposals_for_group, repair_priority
from cnpdk_ai_drc.marker_parser import count_markers, parse_lyrdb


REPORT = ROOT / "tests" / "AIDRC_002_ALL_RULES" / "input" / "AIDRC_test_ALL_DRC.lyrdb"


class AllRulesFixtureTest(unittest.TestCase):
    def test_default_run_is_one_precision_plan_with_hundred_transaction_cap(self):
        config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        repair = config["repair"]
        self.assertFalse(repair["multi_plan_enabled"])
        self.assertEqual(repair["max_plans"], 1)
        self.assertEqual(repair["max_transactions_per_plan"], 100)
        self.assertEqual(
            repair["plan_strategy"], "PRECISION_MIN_DRC_THEN_MIN_CHANGE"
        )
        self.assertIn("engineer_prompt", repair)

    def test_engineer_prompt_is_advisory_and_cannot_override_hard_gates(self):
        client = (ROOT / "src" / "cnpdk_ai_drc" / "deepseek_client.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("engineer_advisory", client)
        self.assertIn("cannot override LVS", client)

    def test_fixture_contains_every_supported_rule(self):
        markers = parse_lyrdb(REPORT)
        self.assertEqual(count_markers(REPORT), 44)
        self.assertEqual({item.category for item in markers}, set(SUPPORTED_RULES))

    def test_every_group_has_an_executable_proposal(self):
        groups = group_markers(parse_lyrdb(REPORT), 0.02)
        self.assertTrue(groups)
        actions = {
            proposal.action
            for group in groups
            for proposal in proposals_for_group(group, 3)
        }
        self.assertIn("MOVE_VERTICAL_ROUTE_WITH_JUNCTIONS", actions)
        self.assertIn("MOVE_HORIZONTAL_ROUTE_WITH_JUNCTIONS", actions)
        self.assertIn("INCREASE_PATH_WIDTH", actions)
        self.assertIn("INCREASE_VIA_SIZE", actions)
        self.assertIn("ADD_METAL_VIA_ENCLOSURE", actions)

    def test_width_and_via_size_workers_use_rule_specific_targeting(self):
        worker = (ROOT / "klayout_scripts" / "apply_repair.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("candidate.path.width >= minimum_dbu", worker)
        self.assertIn("sub-minimum-size Via", worker)
        self.assertIn('metal_layers = (34, 36) if layer == 35 else (36, 42)', worker)
        self.assertIn('"landing_patches": landing_patches', worker)

    def test_dependency_order_stabilizes_dimensions_before_spacing(self):
        self.assertLess(repair_priority("7.1_M1.MIN_WIDTH"), repair_priority("7.4_M1.ENC.VIA1"))
        self.assertLess(repair_priority("7.4_M1.ENC.VIA1"), repair_priority("8.1_VIA1.MIN_SIZE"))
        self.assertLess(repair_priority("8.1_VIA1.MIN_SIZE"), repair_priority("8.2_VIA1.MIN_SPACE"))
        self.assertLess(repair_priority("8.2_VIA1.MIN_SPACE"), repair_priority("7.2_M1.MIN_SPACE"))


if __name__ == "__main__":
    unittest.main()
