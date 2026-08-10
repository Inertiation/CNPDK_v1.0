from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_layout.config import load_config
from cnpdk_ai_layout.controller import _hard_gate_reasons, _pairwise_comparisons, _winner_key
from cnpdk_ai_layout.deck_runner import make_lvs_wrapper
from cnpdk_ai_layout.lvs_analyzer import analyze_lvs_mismatch
from cnpdk_ai_layout.planner import _chat_endpoint, _parse_model_json, generate_plans
from cnpdk_ai_layout.quality_score import SCORE_WEIGHTS, score_eligible_records
from cnpdk_ai_layout.repair_planner import build_repair_plan


class CoreTests(unittest.TestCase):
    def _config(self, directory: Path) -> Path:
        source = directory / "netlist"
        source.write_text(".SUBCKT TOP A B\nM1 A A B B CNPDK_NMOS W=1u L=0.18u\n.ENDS\n", encoding="utf-8")
        (directory / "TOP_reference.cir").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        payload = {
            "paths": {
                "klayout_executable": "klayout.exe", "drc_deck": "deck.lydrc",
                "lvs_deck": "deck.lylvs", "pcell_directory": "pymacros", "source_netlist": "netlist",
                "lvs_reference": "TOP_reference.cir", "output_directory": "runs"
            },
            "deepseek": {"enabled": False, "base_url": "https://api.deepseek.com", "model": "deepseek-chat", "api_key_environment_variable": "DEEPSEEK_API_KEY"},
                "layout": {"candidate_count": 10, "process_timeout_seconds": 300, "engineer_prompt": ""}
        }
        path = directory / "config.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_five_paired_strategies_without_api(self):
        with tempfile.TemporaryDirectory() as temp:
            config = load_config(self._config(Path(temp)))
            plans, usage = generate_plans(config)
            self.assertEqual(len(plans), 10)
            self.assertEqual(plans[0]["display_name"], "本地·面积利用率优先")
            self.assertEqual(plans[1]["display_name"], "AI回退·面积利用率优先")
            self.assertTrue(all("display_name" in p for p in plans))
            self.assertTrue(all(p["passive_region_gap_um"] >= 5.0 for p in plans))
            self.assertTrue(all(p["adaptive_passive_gap"] for p in plans))
            self.assertTrue(all(p["passive_pack_mode"] == "AUTO" for p in plans))
            self.assertEqual(
                [p["pair_id"] for p in plans],
                ["AREA", "AREA", "WIRELENGTH", "WIRELENGTH", "ROUTABILITY", "ROUTABILITY", "ANALOG", "ANALOG", "SIGNOFF", "SIGNOFF"],
            )
            self.assertEqual([p["strategy_source"] for p in plans[::2]], ["LOCAL"] * 5)
            self.assertEqual([p["strategy_source"] for p in plans[1::2]], ["AI_FALLBACK"] * 5)
            self.assertTrue(all(p["device_order"] == ["M1"] for p in plans))
            self.assertEqual(usage["total_tokens"], 0)

    def test_deepseek_endpoint_and_markdown_json_are_supported(self):
        self.assertEqual(
            _chat_endpoint("https://api.deepseek.com"),
            "https://api.deepseek.com/chat/completions",
        )
        parsed = _parse_model_json('```json\n{"plans": []}\n```')
        self.assertEqual(parsed, {"plans": []})

    def test_five_independent_ai_calls_and_one_length_retry(self):
        class Response:
            status = 200
            def __init__(self, payload): self.payload = payload
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(self.payload).encode("utf-8")

        attempts = {}
        def fake_urlopen(request, timeout):
            body = json.loads(request.data.decode("utf-8"))
            self.assertEqual(body["thinking"], {"type": "disabled"})
            prompt = json.loads(body["messages"][1]["content"])
            strategy_id = prompt["strategy"]["strategy_id"]
            attempts[strategy_id] = attempts.get(strategy_id, 0) + 1
            if strategy_id == "AREA" and attempts[strategy_id] == 1:
                return Response({
                    "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 6, "completion_tokens": 4, "total_tokens": 10},
                })
            names = [item["name"] for item in prompt["circuit"]["devices"]]
            content = {"plan": {
                "strategy_id": strategy_id, "device_order": names,
                "device_spacing_um": 1.0, "passive_region_gap_um": 6.0,
                "outer_margin_um": 2.0, "passive_side": "RIGHT",
                "channel_scale": 1.0, "rationale": "compact",
            }}
            return Response({
                "choices": [{"message": {"content": json.dumps(content)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 6, "completion_tokens": 4, "total_tokens": 10},
            })

        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path = self._config(directory)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["deepseek"]["enabled"] = True
            path.write_text(json.dumps(payload), encoding="utf-8")
            config = load_config(path)
            with mock.patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test-key"}), mock.patch(
                "urllib.request.urlopen", side_effect=fake_urlopen
            ) as called:
                plans, usage = generate_plans(config, directory / "diag")
            self.assertEqual(called.call_count, 6)
            self.assertEqual(usage["valid_ai_plans"], 5)
            self.assertEqual(usage["successful_calls"], 5)
            self.assertEqual(usage["api_attempts"], 6)
            self.assertEqual(usage["http_successful_calls"], 6)
            self.assertEqual(usage["total_tokens"], 60)
            self.assertTrue(all(plan["strategy_source"] == "AI" for plan in plans[1::2]))

    def test_pairwise_report_uses_ai_minus_local_deltas(self):
        local = {
            "original_plan": {"pair_id": "AREA", "strategy_source": "LOCAL", "strategy_family": "面积利用率优先"},
            "status": "ELIGIBLE", "lvs": "PASS", "score": 60.0,
            "final_drc": 10, "area_um2": 100.0, "utilization_ratio": 0.30,
            "routing_length_um": 50.0, "detour_ratio": 1.2, "via2_count": 8,
        }
        ai = {
            "original_plan": {"pair_id": "AREA", "strategy_source": "AI", "strategy_family": "面积利用率优先"},
            "status": "ELIGIBLE", "lvs": "PASS", "score": 65.0,
            "final_drc": 7, "area_um2": 90.0, "utilization_ratio": 0.35,
            "routing_length_um": 45.0, "detour_ratio": 1.1, "via2_count": 7,
        }
        rows = _pairwise_comparisons([local, ai])
        self.assertEqual(len(rows), 1)
        delta = rows[0]["delta_ai_minus_local"]
        self.assertEqual(delta["score"], 5.0)
        self.assertEqual(delta["final_drc"], -3.0)
        self.assertEqual(delta["utilization_percentage_points"], 5.0)

    def test_winner_key_is_orderable_and_prefers_higher_score(self):
        base = {
            "plan": {"device_spacing_um": 1.0, "outer_margin_um": 2.0},
            "score": 60.0, "final_drc": 10,
            "degraded_single_via_terminals": 0,
            "utilization_ratio": 0.30, "area_um2": 100.0,
        }
        better = dict(base, score=65.0)
        self.assertIsInstance(_winner_key(base), tuple)
        self.assertEqual(min([base, better], key=_winner_key), better)

    def test_candidate_count_is_clamped_to_ten(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path = self._config(directory)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["layout"]["candidate_count"] = 99
            path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(load_config(path).candidate_count, 10)

    def test_lvs_repair_budgets_are_clamped_to_three(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path = self._config(directory)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["layout"].update({
                "max_lvs_repair_attempts": 99,
                "max_repair_candidates": 99,
            })
            path.write_text(json.dumps(payload), encoding="utf-8")
            config = load_config(path)
            self.assertEqual(config.max_lvs_repair_attempts, 3)
            self.assertEqual(config.max_repair_candidates, 3)

    def test_soft_score_weights_sum_to_one_hundred(self):
        self.assertEqual(sum(SCORE_WEIGHTS.values()), 100.0)

    def test_routing_drc_is_not_a_structural_hard_gate(self):
        self.assertEqual(_hard_gate_reasons(0, "PASS", 0), [])
        self.assertEqual(
            _hard_gate_reasons(1, "PASS", 0),
            ["PLACEMENT_DRC_NOT_ZERO"],
        )
        self.assertEqual(
            _hard_gate_reasons(0, "FAIL", 0),
            ["LVS_NOT_PASS"],
        )
        self.assertEqual(
            _hard_gate_reasons(0, "PASS", 1),
            ["PASSIVE_ROUTE_INTRUSION"],
        )

    def test_hard_gate_failures_are_unscored_and_utilization_matters(self):
        low_util = {
            "status": "ELIGIBLE", "final_drc": 0, "utilization_ratio": 0.20,
            "routing_length_um": 100.0, "detour_ratio": 1.2, "via2_count": 10,
            "bend_count": 8, "branch_count": 2, "aspect_ratio": 1.1,
        }
        high_util = dict(low_util, utilization_ratio=0.35)
        rejected = dict(low_util, status="REJECTED_HARD_GATE")
        records = [low_util, high_util, rejected]
        score_eligible_records(records, target_utilization=0.35)
        self.assertIsNone(rejected["score"])
        self.assertGreater(high_util["score"], low_util["score"])
        self.assertTrue(0.0 <= high_util["score"] <= 100.0)
        self.assertEqual(high_util["score"], round(high_util["score"], 4))
        self.assertIn("via", high_util["score_metadata"]["inactive_metrics"])

    def test_drc_cohort_normalization_and_dynamic_weighting(self):
        base = {
            "status": "ELIGIBLE", "utilization_ratio": 0.30,
            "routing_length_um": 100.0, "detour_ratio": 1.2,
            "via2_count": 20, "bend_count": 10, "branch_count": 5,
            "aspect_ratio": 1.2,
        }
        low_drc = dict(base, final_drc=10)
        high_drc = dict(base, final_drc=30)
        score_eligible_records([low_drc, high_drc], target_utilization=0.35)
        self.assertEqual(low_drc["score"], 100.0)
        self.assertEqual(high_drc["score"], 0.0)
        self.assertEqual(low_drc["score_metadata"]["active_metrics"], ["final_drc"])
        self.assertEqual(low_drc["score_metadata"]["effective_weights"]["final_drc"], 100.0)

    def test_ui_performs_startup_reset_without_deleting_run_outputs(self):
        source = (ROOT / "ui_app.py").read_text(encoding="utf-8")
        self.assertIn("self.reset(startup=True)", source)
        self.assertIn("self.runtime_config, self.progress_file", source)
        self.assertNotIn("shutil.rmtree", source)

    def test_lvs_wrapper_preserves_port_diagnostic_action(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            original = directory / "deck.lylvs"
            generated = directory / "wrapped.lylvs"
            original.write_text(
                'source("old.gds")\nlvs_success = compare\n'
                'lvs_success && flag_missing_ports\n',
                encoding="utf-8",
            )
            make_lvs_wrapper(original, directory / "candidate.gds", directory / "status", generated)
            text = generated.read_text(encoding="utf-8")
            self.assertIn("lvs_success && flag_missing_ports", text)
            self.assertNotIn("lvs_success = lvs_success && flag_missing_ports", text)
            self.assertIn('tolerance("CNPDK_MIMCAP", "C", 0.0, 0.001)', text)
            self.assertLess(text.index("tolerance("), text.index("lvs_success = compare"))

    def test_lvs_wrapper_does_not_duplicate_pdk_cap_tolerance(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            original = directory / "deck.lylvs"
            generated = directory / "wrapped.lylvs"
            original.write_text(
                'source("old.gds")\n'
                'tolerance("CNPDK_MIMCAP", "C", 0.0, 0.001)\n'
                'lvs_success = compare\n',
                encoding="utf-8",
            )
            make_lvs_wrapper(
                original, directory / "candidate.gds",
                directory / "status", generated,
            )
            text = generated.read_text(encoding="utf-8")
            self.assertEqual(text.count('tolerance("CNPDK_MIMCAP", "C"'), 1)

    def test_worker_contains_terminal_coverage_and_utilization_metrics(self):
        worker = (ROOT / "klayout_scripts" / "layout_worker.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("def merged_rectangular_boxes", worker)
        self.assertIn("def add_via1_array_covering", worker)
        self.assertIn("include_via2=False", worker)
        self.assertIn('access.get("terminal") in ("D", "S")', worker)
        self.assertIn("self.top_cell.shapes(self.m1).insert(strap_box)", worker)
        self.assertIn("self.top_cell.shapes(self.m2).insert(strap_box)", worker)
        self.assertIn("self.top_cell.shapes(self.m3).insert(strap_box)", worker)
        self.assertIn("self.via2, via2_cut, via2_space", worker)
        self.assertIn("TERMINAL_STRAP_END_EXTENSION", worker)
        self.assertIn("PASSIVE_ESCAPE_POLICY", worker)
        self.assertIn("REPAIR_AFFECTED_NETS", worker)
        self.assertIn("repair_affected_nets", worker)
        self.assertIn("def _effective_passive_gap", worker)
        self.assertIn("def _candidate_passive_transforms", worker)
        self.assertIn("def _assert_not_in_passive_keepout", worker)
        self.assertIn("def finish_passive_bypass", worker)
        self.assertIn('modes = ("COLUMN",)', worker)
        self.assertIn('"passive_route_intrusion_count"', worker)
        self.assertIn("return (pya.Trans.R90,)", worker)
        self.assertIn('passive_records and PASSIVE_SIDE == "LEFT"', worker)
        self.assertIn('vdd_corridor_y = round(keepout_top', worker)
        self.assertIn('vss_corridor_y = round(keepout_bottom', worker)
        self.assertIn('record["mim_plus_gateway_x"]', worker)
        self.assertIn('"mim_plus_gateway_count"', worker)
        self.assertIn("geometry.add_via2(gateway_x, y)", worker)
        self.assertIn('"routing_length_um"', worker)
        self.assertIn('"detour_ratio"', worker)
        self.assertIn('"via1_cut_count"', worker)
        self.assertIn('"terminal_via2_cut_count"', worker)
        self.assertIn('"source_drain_m3_stack_count"', worker)
        self.assertIn('"utilization_ratio"', worker)
        self.assertIn("VIA1_SIZE = 0.26", worker)
        self.assertIn("VIA2_SIZE = 0.28", worker)
        self.assertIn("VIA2_SPACE = 0.30", worker)
        self.assertIn("VIA2_ENCLOSURE = 0.07", worker)
        self.assertIn("def insert_centered_array", worker)
        self.assertIn("ROUTING_PITCH = 0.80", worker)

    def test_lvs_analyzer_detects_merged_reference_nets(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            reference = directory / "reference.cir"
            extracted = directory / "extracted.cir"
            reference.write_text(
                ".SUBCKT TOP IN OUT VDD VSS\n"
                "M0 net5 IN VSS VSS CNPDK_NMOS W=4u L=2u\n"
                "M1 net5 IN VDD VDD CNPDK_PMOS W=4u L=2u\n"
                "R0 net5 OUT 1244 CNPDK_RPPOLY\n"
                "C0 OUT VSS 208e-15 CNPDK_MIMCAP\n.ENDS TOP\n",
                encoding="utf-8",
            )
            extracted.write_text(
                ".SUBCKT TOP IN OUT VDD VSS\n"
                "M$0 VSS IN VSS VSS CNPDK_NMOS L=2U W=4U\n"
                "M$1 VSS IN VDD VDD CNPDK_PMOS L=2U W=4U\n"
                "R$0 VSS OUT 1244 CNPDK_RPPOLY\n"
                "C$0 OUT VSS 2.08e-13 CNPDK_MIMCAP\n.ENDS TOP\n",
                encoding="utf-8",
            )
            result = analyze_lvs_mismatch(reference, extracted)
            self.assertEqual(result["classification"], "SHORT")
            self.assertEqual(result["topology_error_count"], 1)
            self.assertEqual(result["shorts"][0]["reference_nets"], ["VSS", "net5"])

    def test_lvs_analyzer_detects_one_reference_net_split_in_layout(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            reference = directory / "reference.cir"
            extracted = directory / "extracted.cir"
            reference.write_text(
                ".SUBCKT TOP IN OUT VDD VSS\n"
                "M0 OUT IN VSS VSS CNPDK_NMOS W=4u L=2u\n"
                "M1 OUT IN VDD VDD CNPDK_PMOS W=4u L=2u\n.ENDS TOP\n",
                encoding="utf-8",
            )
            extracted.write_text(
                ".SUBCKT TOP IN OUT VDD VSS\n"
                "M$0 net_a IN VSS VSS CNPDK_NMOS L=2U W=4U\n"
                "M$1 net_b IN VDD VDD CNPDK_PMOS L=2U W=4U\n.ENDS TOP\n",
                encoding="utf-8",
            )
            result = analyze_lvs_mismatch(reference, extracted)
            self.assertIn(result["classification"], {"OPEN", "SHORT_AND_OPEN"})
            self.assertIn(
                {"reference_net": "OUT", "layout_nets": ["OUT", "net_a", "net_b"]},
                result["opens"],
            )

    def test_three_repair_plans_are_whole_layout_variants(self):
        original = {
            "name": "BASE", "display_name": "基础方案",
            "passive_side": "RIGHT", "passive_region_gap_um": 5.0,
            "outer_margin_um": 1.5, "channel_scale": 0.9,
        }
        diagnosis = {
            "classification": "SHORT",
            "shorts": [{"reference_nets": ["VSS", "net5"]}],
            "opens": [],
        }
        plans = [build_repair_plan(original, diagnosis, attempt) for attempt in (1, 2, 3)]
        self.assertEqual([plan["repair_attempt"] for plan in plans], [1, 2, 3])
        self.assertTrue(all(plan["passive_escape_policy"] == "OUTWARD" for plan in plans))
        self.assertTrue(all(not plan["adaptive_passive_gap"] for plan in plans))
        self.assertEqual(plans[1]["passive_side"], "LEFT")
        self.assertGreater(plans[2]["passive_region_gap_um"], original["passive_region_gap_um"])


if __name__ == "__main__":
    unittest.main()
