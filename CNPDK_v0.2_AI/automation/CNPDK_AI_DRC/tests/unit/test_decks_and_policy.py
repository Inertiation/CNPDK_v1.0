from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.deck_runner import make_drc_wrapper, make_lvs_wrapper
from cnpdk_ai_drc.deepseek_client import _extract_json, deterministic_choice, normalize_usage
from cnpdk_ai_drc.models import CandidateResult, RepairProposal


class DeckAndPolicyTest(unittest.TestCase):
    def test_drc_wrapper_injects_source_and_report_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "drc.lydrc"
            generated = root / "generated.lydrc"
            original.write_text('report("TEST")\ninput(36, 0)\n', encoding="utf-8")
            make_drc_wrapper(original, root / "in.gds", root / "out.lyrdb", generated)
            text = generated.read_text(encoding="utf-8")
            self.assertIn('source("', text)
            self.assertIn("out.lyrdb", text)
            self.assertIn('report("TEST",', text)

    def test_lvs_wrapper_captures_port_check(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "lvs.lylvs"
            generated = root / "generated.lylvs"
            original.write_text(
                "lvs_success = compare\nlvs_success && flag_missing_ports\n",
                encoding="utf-8",
            )
            make_lvs_wrapper(original, root / "in.gds", root / "status", generated)
            text = generated.read_text(encoding="utf-8")
            self.assertIn("lvs_success = lvs_success && flag_missing_ports", text)
            self.assertIn('stream.write(lvs_success ? "PASS" : "FAIL")', text)

    def test_json_response_extraction(self):
        value = _extract_json(
            '```json\n{"candidate_id":"G001_RIGHT","reason":"lower DRC"}\n```'
        )
        self.assertEqual(value["candidate_id"], "G001_RIGHT")

    def test_deepseek_usage_is_normalized_for_ui_and_report(self):
        usage = normalize_usage({"usage": {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "total_tokens": 150,
            "prompt_cache_hit_tokens": 80,
            "prompt_cache_miss_tokens": 40,
            "completion_tokens_details": {"reasoning_tokens": 12},
        }})
        self.assertEqual(usage["total_tokens"], 150)
        self.assertEqual(usage["reasoning_tokens"], 12)
        self.assertEqual(usage["prompt_cache_hit_tokens"], 80)

    def test_fallback_respects_plan_strategy(self):
        def candidate(name, delta):
            proposal = RepairProposal(
                name, "G001", "MOVE_VERTICAL_ROUTE_WITH_JUNCTIONS", 36, 0,
                -2.6, delta, (-2.7, -2.6), (0.0, 1.0), "test"
            )
            return CandidateResult(
                proposal=proposal,
                directory=".",
                gds_path="candidate.gds",
                drc_count=0,
                status="DRC_COMPLETE",
            )

        values = [candidate("SMALL", 0.2), candidate("LARGE", 1.0)]
        self.assertEqual(deterministic_choice(values, "MINIMAL_CHANGE")[0], "SMALL")
        self.assertEqual(deterministic_choice(values, "ROBUST_MARGIN")[0], "LARGE")


if __name__ == "__main__":
    unittest.main()
