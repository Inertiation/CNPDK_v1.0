from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.reporting import build_handoff_report


class ReportingTest(unittest.TestCase):
    def test_manual_handoff_report_covers_every_parsed_marker(self):
        report = ROOT / "tests" / "AIDRC_004_COMPOSITE_NO_VIA_ARRAY" / "input" / "AIDRC_test_ALL_comp_DRC.lyrdb"
        history = {
            "status": "STOPPED_UNSUPPORTED_DRC",
            "baseline": {"drc_count": 125, "lvs": "PASS"},
            "iterations": [{
                "group": {"category": "7.1_M1.MIN_WIDTH"},
                "candidates": [{
                    "status": "REJECTED_EXECUTION",
                    "message": "No top-level sub-minimum-width Path found at the width marker",
                }],
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            json_path = build_handoff_report(Path(directory), history, report)
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["remaining_drc"], 125)
            self.assertEqual(sum(item["count"] for item in payload["manual_required"]), 125)
            self.assertFalse((Path(directory) / "repair_report.html").exists())


if __name__ == "__main__":
    unittest.main()
