from __future__ import annotations

import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.candidate_generator import group_markers, proposals_for_group
from cnpdk_ai_drc.marker_parser import count_markers, parse_lyrdb


REPORT = ROOT / "tests" / "AIDRC_003_COMPOSITE" / "input" / "AIDRC_test_ALL_comp_DRC.lyrdb"


class CompositeFixtureTest(unittest.TestCase):
    def test_composite_fixture_has_expected_125_markers(self):
        self.assertEqual(count_markers(REPORT), 125)
        counts = Counter(item.category for item in parse_lyrdb(REPORT))
        self.assertEqual(counts["8.2_VIA1.MIN_SPACE"], 33)
        self.assertEqual(counts["8.1_VIA1.MIN_SIZE"], 18)
        self.assertEqual(counts["10.2_VIA2.MIN_SPACE"], 18)
        self.assertEqual(counts["10.1_VIA2.MIN_SIZE"], 16)

    def test_via_groups_use_bounded_legacy_repairs(self):
        groups = group_markers(parse_lyrdb(REPORT), 0.02)
        via_group = next(group for group in groups if "VIA1.MIN_SIZE" in group.category)
        actions = {item.action for item in proposals_for_group(via_group, 3)}
        self.assertEqual(actions, {"INCREASE_VIA_SIZE"})

    def test_worker_contains_fixed_object_hard_gate(self):
        worker = (ROOT / "klayout_scripts" / "apply_repair.py").read_text(encoding="utf-8")
        self.assertIn("fixed_object_signature", worker)
        self.assertIn("Fixed device/contact/process geometry changed", worker)
        self.assertNotIn("REBUILD_VIA_ARRAY_IN_EXISTING_LANDING", worker)
        self.assertIn("INCREASE_VIA_SIZE", worker)
        self.assertIn("landing_patches", worker)


if __name__ == "__main__":
    unittest.main()
