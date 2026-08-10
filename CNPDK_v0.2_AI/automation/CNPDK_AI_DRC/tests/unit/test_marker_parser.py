from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.candidate_generator import group_markers, proposals_for_group
from cnpdk_ai_drc.marker_parser import count_markers, parse_lyrdb


REPORT = (
    ROOT
    / "tests"
    / "AIDRC_001_M2_MIN_SPACE"
    / "input"
    / "LVS_test_AIDRC_DRC.lyrdb"
)


class MarkerParserTest(unittest.TestCase):
    def test_real_report_has_three_markers(self):
        self.assertEqual(count_markers(REPORT), 3)
        markers = parse_lyrdb(REPORT)
        self.assertEqual(len(markers), 3)
        self.assertTrue(all(item.category == "9.2_M2.MIN_SPACE" for item in markers))
        self.assertTrue(all(item.cell == "TOP" for item in markers))
        self.assertAlmostEqual(markers[0].measured_gap_um, 0.102, places=6)

    def test_collinear_markers_form_one_repair_group(self):
        groups = group_markers(parse_lyrdb(REPORT), safety_margin_um=0.02)
        self.assertEqual(len(groups), 1)
        group = groups[0]
        self.assertEqual(len(group.markers), 3)
        self.assertEqual((group.layer, group.datatype), (36, 0))
        self.assertAlmostEqual(group.target_um, 0.30)

    def test_proposals_move_edges_away(self):
        group = group_markers(parse_lyrdb(REPORT), 0.02)[0]
        proposals = proposals_for_group(group, 3)
        self.assertEqual(len(proposals), 3)
        self.assertAlmostEqual(proposals[0].delta_um, -0.198, places=6)
        self.assertAlmostEqual(proposals[1].delta_um, 0.198, places=6)
        self.assertAlmostEqual(proposals[2].delta_um, 0.218, places=6)


if __name__ == "__main__":
    unittest.main()
