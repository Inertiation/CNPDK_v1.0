from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from .config import Config
from .deck_runner import run_drc, run_lvs
from .lvs_analyzer import analyze_lvs_mismatch
from .marker_parser import marker_categories
from .planner import generate_plans
from .process import run_process
from .quality_score import SCORE_WEIGHTS, score_eligible_records
from .repair_planner import build_repair_plan
from .runtime_control import emit_progress, safe_checkpoint


def _write(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _routing_connection_markers(report: Path) -> list[str]:
    """Collect via/contact routing errors for the downstream repair handoff."""
    keywords = ("VIA", "CONTACT", "CT.", "ENC", "CUT")
    categories: list[str] = []
    try:
        for category, description in marker_categories(report):
            text = f"{category} {description}".upper()
            if any(keyword in text for keyword in keywords):
                categories.append(category)
    except (OSError, ValueError):
        return ["UNREADABLE_DRC_REPORT"]
    return sorted(set(categories))


def _hard_gate_reasons(
    placement_drc: int,
    lvs: str,
    passive_intrusions: int,
) -> list[str]:
    """Only structural correctness is a hard gate for DRC-repair handoff."""
    reasons: list[str] = []
    if placement_drc != 0:
        reasons.append("PLACEMENT_DRC_NOT_ZERO")
    if lvs != "PASS":
        reasons.append("LVS_NOT_PASS")
    if passive_intrusions != 0:
        reasons.append("PASSIVE_ROUTE_INTRUSION")
    return reasons


def _run_worker(
    config: Config,
    worker: Path,
    plan: dict,
    directory: Path,
) -> tuple[Path, Path, Path, object]:
    directory.mkdir(parents=True, exist_ok=True)
    plan_path = directory / "plan.json"
    placement_gds = directory / "placement.gds"
    output_gds = directory / "generated.gds"
    result_path = directory / "generation_result.json"
    _write(plan_path, plan)
    args = [
        str(config.klayout), "-b", "-r", str(worker),
        "-rd", "batch_mode=1",
        "-rd", f"pcell_directory={config.pcell_directory}",
        "-rd", f"source_netlist={config.source_netlist}",
        "-rd", f"plan_json={plan_path}",
        "-rd", f"placement_gds={placement_gds}",
        "-rd", f"output_gds={output_gds}",
        "-rd", f"result_json={result_path}",
    ]
    process = run_process(args, directory, config.timeout)
    (directory / "generation.log").write_text(process.output, encoding="utf-8")
    return placement_gds, output_gds, result_path, process


def _execute_revision(
    config: Config,
    worker: Path,
    plan: dict,
    directory: Path,
    revision: str,
) -> dict:
    record: dict = {
        "plan": plan,
        "revision": revision,
        "status": "GENERATION_FAILED",
        "score": None,
    }
    placement_gds, output_gds, result_path, process = _run_worker(
        config, worker, plan, directory
    )
    if process.returncode != 0 or not output_gds.is_file() or not placement_gds.is_file():
        tail = "\n".join(process.output.strip().splitlines()[-12:])
        record["error"] = tail or "KLayout did not create candidate GDS/result files"
        return record

    try:
        placement_drc, _, _ = run_drc(
            config.klayout, config.drc_deck, placement_gds,
            directory / "placement_verify", config.timeout,
        )
        final_drc, final_report, _ = run_drc(
            config.klayout, config.drc_deck, output_gds,
            directory / "final_verify", config.timeout,
        )
        lvs, lvsdb, _ = run_lvs(
            config.klayout, config.lvs_deck, output_gds,
            config.lvs_reference, directory / "final_verify", config.timeout,
            config.mim_capacitance_relative_tolerance,
        )
        generation = json.loads(result_path.read_text(encoding="utf-8"))
        area = float(generation.get("area_um2", 1e12))
        utilization = float(generation.get("utilization_ratio", 0.0))
        routing_connection_drc = _routing_connection_markers(final_report)
        passive_intrusions = int(generation.get("passive_route_intrusion_count", 0))
        hard_gate_reasons = _hard_gate_reasons(
            placement_drc, lvs, passive_intrusions
        )
        eligible = not hard_gate_reasons
        diagnosis = None
        extracted = output_gds.parent / "TOP_extracted.cir"
        if lvs == "FAIL" and extracted.is_file():
            diagnosis = analyze_lvs_mismatch(config.lvs_reference, extracted)
            _write(directory / "lvs_diagnosis.json", diagnosis)
        record.update({
            "status": "ELIGIBLE" if eligible else "REJECTED_HARD_GATE",
            "placement_drc": placement_drc,
            "final_drc": final_drc,
            # Via/contact/metal routing DRC is deliberately a soft handoff item.
            # Placement legality, LVS and fixed-macro intrusion remain hard gates.
            "critical_connection_drc": [],
            "routing_connection_drc": routing_connection_drc,
            "hard_gate_reasons": hard_gate_reasons,
            "requires_drc_repair": final_drc > 0,
            "lvs": lvs,
            "lvs_diagnosis": diagnosis,
            "area_um2": area,
            "utilization_ratio": utilization,
            "via1_cut_count": generation.get("via1_cut_count", 0),
            "terminal_strap_count": generation.get("terminal_strap_count", 0),
            "source_drain_m3_stack_count": generation.get(
                "source_drain_m3_stack_count", 0
            ),
            "terminal_via2_cut_count": generation.get("terminal_via2_cut_count", 0),
            "terminal_strap_area_um2": generation.get("terminal_strap_area_um2", 0.0),
            "degraded_single_via_terminals": generation.get(
                "degraded_single_via_terminals", 0
            ),
            "routing_length_um": generation.get("routing_length_um", 0.0),
            "routing_lower_bound_um": generation.get("routing_lower_bound_um", 0.0),
            "detour_ratio": generation.get("detour_ratio", 1.0),
            "via2_count": generation.get("via2_count", 0),
            "bend_count": generation.get("bend_count", 0),
            "branch_count": generation.get("branch_count", 0),
            "aspect_ratio": generation.get("aspect_ratio", 1.0),
            "effective_passive_gap_um": generation.get("effective_passive_gap_um"),
            "passive_pack_mode": generation.get("passive_pack_mode"),
            "passive_obstruction_count": generation.get("passive_obstruction_count", 0),
            "passive_route_intrusion_count": passive_intrusions,
            "passive_bypass_track_count": generation.get("passive_bypass_track_count", 0),
            "passive_cluster_bbox_um": generation.get("passive_cluster_bbox_um"),
            "mim_plus_gateway_count": generation.get("mim_plus_gateway_count", 0),
            "score": None,
            "gds": str(output_gds),
            "drc_report": str(final_report),
            "lvs_report": str(lvsdb or ""),
            "wide_terminal_via_arrays": generation.get(
                "wide_terminal_via_arrays", False
            ),
        })
    except Exception as exc:
        record.update({"status": "VERIFICATION_FAILED", "error": str(exc)})
    return record


def _topology_error_count(record: dict) -> int:
    if record.get("lvs") == "PASS":
        return 0
    diagnosis = record.get("lvs_diagnosis") or {}
    return int(diagnosis.get("topology_error_count", 1_000_000))


def _repair_shortlist_key(record: dict) -> tuple:
    return (
        _topology_error_count(record),
        int(record.get("final_drc", 1_000_000)),
        -float(record.get("utilization_ratio", 0.0)),
        float(record.get("area_um2", 1e12)),
    )


def _winner_key(record: dict) -> tuple:
    plan = record.get("plan", {})
    clearance = float(plan.get("device_spacing_um", 0.0)) + float(
        plan.get("outer_margin_um", 0.0)
    )
    return (
        -float(record.get("score") or 0.0),
        int(record.get("final_drc", 1_000_000)),
        int(record.get("degraded_single_via_terminals", 1_000_000)),
        -float(record.get("utilization_ratio", 0.0)),
        float(record.get("area_um2", 1e12)),
        -clearance,
    )


def _pairwise_comparisons(candidates: list[dict]) -> list[dict]:
    """Compare each AI candidate against the matching deterministic baseline."""
    groups: dict[str, dict[str, dict]] = {}
    for candidate in candidates:
        plan = candidate.get("original_plan", candidate.get("plan", {}))
        pair_id = plan.get("pair_id")
        source = plan.get("strategy_source")
        if not pair_id or not source:
            continue
        slot = "LOCAL" if source == "LOCAL" else "AI"
        groups.setdefault(pair_id, {})[slot] = candidate

    rows: list[dict] = []
    for pair_id in ("AREA", "WIRELENGTH", "ROUTABILITY", "ANALOG", "SIGNOFF"):
        pair = groups.get(pair_id, {})
        local = pair.get("LOCAL")
        ai = pair.get("AI")
        if not local or not ai:
            continue
        def delta(key: str):
            left, right = local.get(key), ai.get(key)
            if left is None or right is None:
                return None
            return round(float(right) - float(left), 4)
        plan = ai.get("original_plan", ai.get("plan", {}))
        rows.append({
            "pair_id": pair_id,
            "strategy_family": plan.get("strategy_family", pair_id),
            "ai_source": plan.get("strategy_source", "AI"),
            "local_status": local.get("status"), "ai_status": ai.get("status"),
            "local_lvs": local.get("lvs"), "ai_lvs": ai.get("lvs"),
            "local_score": local.get("score"), "ai_score": ai.get("score"),
            "delta_ai_minus_local": {
                "score": delta("score"), "final_drc": delta("final_drc"),
                "area_um2": delta("area_um2"),
                "utilization_percentage_points": (
                    None if delta("utilization_ratio") is None
                    else round(100.0 * delta("utilization_ratio"), 4)
                ),
                "routing_length_um": delta("routing_length_um"),
                "detour_ratio": delta("detour_ratio"),
                "via2_count": delta("via2_count"),
            },
        })
    return rows


def _adopt_revision(candidate: dict, revision: dict) -> None:
    initial_result = candidate["initial_result"]
    attempts = candidate["repair_attempts"]
    original_plan = candidate["original_plan"]
    candidate.clear()
    candidate.update(revision)
    candidate["initial_result"] = initial_result
    candidate["repair_attempts"] = attempts
    candidate["original_plan"] = original_plan
    candidate["selected_revision"] = revision["revision"]
    candidate["resolved_by_lvs_repair"] = True


def run_layout(config: Config) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = config.output_root / stamp
    run_dir.mkdir(parents=True)
    planning_started = time.perf_counter()
    emit_progress(
        "PLANNING_STARTED", run_directory=str(run_dir),
        strategy_count=5, expected_candidates=config.candidate_count,
    )
    diagnostic_dir = run_dir / "ai_diagnostics"
    plans, usage = generate_plans(config, diagnostic_dir)
    planning_seconds = round(time.perf_counter() - planning_started, 2)
    emit_progress(
        "PLANNING_COMPLETE", plan_count=len(plans),
        run_directory=str(run_dir), planning_seconds=planning_seconds, **usage,
    )
    worker = config.root / "klayout_scripts" / "layout_worker.py"
    candidates: list[dict] = []

    # V0: initial generations. The initial GDS does not consume a repair chance.
    for index, plan in enumerate(plans, 1):
        if safe_checkpoint("BETWEEN_PLANS", current=index, total=len(plans)):
            break
        display_name = plan.get("display_name", plan["name"])
        emit_progress(
            "PLAN_STARTED", current=index, total=len(plans), plan=display_name
        )
        directory = run_dir / "candidates" / f"plan_{index:02d}_{plan['name']}" / "initial"
        record = _execute_revision(config, worker, plan, directory, "initial")
        record["original_plan"] = dict(plan)
        record["initial_result"] = dict(record)
        record["repair_attempts"] = []
        record["selected_revision"] = "initial"
        record["resolved_by_lvs_repair"] = False
        candidates.append(record)
        emit_progress(
            "PLAN_COMPLETE", current=index, total=len(plans), plan=display_name,
            status=record["status"], placement_drc=record.get("placement_drc"),
            final_drc=record.get("final_drc"), lvs=record.get("lvs"),
            score=record.get("score", 0.0),
        )
        _write(
            run_dir / "progress.json",
            {"current": index, "total": len(plans), "candidates": candidates},
        )

    # Only the best structural failures receive up to three whole-layout
    # regenerations. Each attempt creates a new immutable GDS and report set.
    repairable = [
        item for item in candidates
        if item.get("lvs") == "FAIL"
        and item.get("placement_drc") == 0
        and item.get("status") == "REJECTED_HARD_GATE"
    ]
    repairable.sort(key=_repair_shortlist_key)
    repairable = repairable[: config.max_repair_candidates]
    for candidate_index, candidate in enumerate(repairable, 1):
        diagnosis = candidate.get("lvs_diagnosis") or {
            "classification": "UNKNOWN",
            "shorts": [], "opens": [], "topology_error_count": 1_000_000,
        }
        original_plan = candidate["original_plan"]
        candidate_root = Path(candidate["gds"]).parent.parent
        for attempt in range(1, config.max_lvs_repair_attempts + 1):
            if safe_checkpoint(
                "BETWEEN_LVS_REPAIRS", candidate=candidate_index,
                total=len(repairable), attempt=attempt,
            ):
                break
            repair_plan = build_repair_plan(original_plan, diagnosis, attempt)
            emit_progress(
                "LVS_REPAIR_STARTED", candidate=candidate_index,
                total=len(repairable), attempt=attempt,
                plan=repair_plan["display_name"],
                classification=diagnosis.get("classification", "UNKNOWN"),
            )
            revision = _execute_revision(
                config, worker, repair_plan,
                candidate_root / "repairs" / f"attempt_{attempt:02d}",
                f"repair_{attempt:02d}",
            )
            candidate["repair_attempts"].append(revision)
            if _topology_error_count(revision) < _topology_error_count(candidate):
                diagnosis = revision.get("lvs_diagnosis") or diagnosis
            emit_progress(
                "LVS_REPAIR_COMPLETE", candidate=candidate_index,
                total=len(repairable), attempt=attempt,
                status=revision["status"], lvs=revision.get("lvs"),
                final_drc=revision.get("final_drc"),
                topology_errors=_topology_error_count(revision),
            )
            if revision.get("status") == "ELIGIBLE":
                _adopt_revision(candidate, revision)
                break
        _write(run_dir / "progress.json", {"candidates": candidates})

    # Hard gates decide eligibility. Only passing V0/V1-V3 revisions receive a
    # user-facing quality score; failed revisions intentionally remain unscored.
    revision_records: list[dict] = []
    for candidate in candidates:
        revision_records.append(candidate.get("initial_result", candidate))
        revision_records.extend(candidate.get("repair_attempts", []))
    score_eligible_records(revision_records, config.target_utilization)
    for candidate in candidates:
        selected_revision = candidate.get("selected_revision", "initial")
        selected = candidate.get("initial_result", candidate)
        for revision in candidate.get("repair_attempts", []):
            if revision.get("revision") == selected_revision:
                selected = revision
                break
        candidate["score"] = selected.get("score") if candidate.get("status") == "ELIGIBLE" else None
        candidate["score_breakdown"] = (
            selected.get("score_breakdown") if candidate.get("status") == "ELIGIBLE" else None
        )
        candidate["score_metadata"] = (
            selected.get("score_metadata") if candidate.get("status") == "ELIGIBLE" else None
        )

    eligible = [item for item in candidates if item.get("status") == "ELIGIBLE"]
    final_dir = run_dir / "final"
    final_dir.mkdir()
    if eligible:
        winner = min(eligible, key=_winner_key)
        shutil.copy2(winner["gds"], final_dir / "AI_generated_layout.gds")
        if winner.get("drc_report"):
            shutil.copy2(winner["drc_report"], final_dir / "remaining_DRC.lyrdb")
        if winner.get("lvs_report"):
            shutil.copy2(winner["lvs_report"], final_dir / "final_LVS.lvsdb")
        shutil.copy2(config.source_netlist, final_dir / "netlist")
        shutil.copy2(config.lvs_reference, final_dir / "TOP_reference.cir")
        status = "PASS_TO_DRC_REPAIR"
    else:
        winner = None
        status = (
            "GENERATION_FAILED"
            if candidates and all(item.get("status") == "GENERATION_FAILED" for item in candidates)
            else "NO_LVS_SAFE_LAYOUT"
        )
    report = {
        "status": status,
        "planning_architecture": {
            "mode": "FIVE_PAIRED_LOCAL_AND_AI_STRATEGIES",
            "strategy_families": [
                "AREA", "WIRELENGTH", "ROUTABILITY", "ANALOG", "SIGNOFF"
            ],
            "local_candidates": 5,
            "ai_candidates": 5,
            "api_call_policy": "FIVE_SERIAL_CALLS_ONE_PER_STRATEGY",
            "primary_api_calls": 5,
            "maximum_api_calls_with_retry": 10,
            "thinking_mode": "DISABLED",
            "ai_fallback_is_explicit": True,
            "planning_seconds": planning_seconds,
            "diagnostics_directory": str(diagnostic_dir),
        },
        "score_scale": {
            "minimum": 0.0, "maximum": 100.0, "decimals": 4,
            "hard_gate_failures_are_unscored": True,
            "weights": SCORE_WEIGHTS,
            "normalization": "ELIGIBLE_COHORT_MIN_MAX",
            "inactive_metric_policy": "REDISTRIBUTE_WEIGHT_PROPORTIONALLY",
            "lower_is_better": [
                "final_drc", "wirelength", "detour", "via",
                "route_complexity", "aspect_ratio",
            ],
            "higher_is_better": ["utilization"],
        },
        "lvs_repair_policy": {
            "initial_generation_counts_as_attempt": False,
            "max_attempts_per_shortlisted_candidate": config.max_lvs_repair_attempts,
            "max_shortlisted_candidates": config.max_repair_candidates,
        },
        "handoff_gate_policy": {
            "hard_gates": [
                "PLACEMENT_DRC_ZERO",
                "LVS_PASS",
                "PASSIVE_ROUTE_INTRUSION_ZERO",
            ],
            "soft_handoff_drc": [
                "METAL_WIDTH_SPACE",
                "VIA_SIZE_SPACE_ENCLOSURE",
                "ROUTING_END_OF_LINE",
            ],
            "routing_drc_is_scored": True,
            "routing_drc_may_enter_final": True,
        },
        "compact_routing_policy": {
            "release_mode": "STABLE_ROLLBACK_FROM_V0_4_4",
            "mos_guardring_policy": "ONE_GUARDRING_PER_MOS",
            "shared_guardring_enabled": False,
            "mos_terminal_policy": "DIRECTION_AWARE_LOCAL_ARRAY",
            "source_drain_terminal_policy": "LOCAL_FULL_LENGTH_M1_V1_M2_V2_M3_ARRAY",
            "gate_terminal_policy": "LOCAL_FULL_LENGTH_M1_V1_M2_ARRAY",
            "source_drain_horizontal_m3_escape": False,
            "peripheral_ds_dogleg_band_enabled": False,
            "initial_passive_gap": "ADAPTIVE_FROM_ALL_PASSIVE_NETS",
            "passive_pack_modes": ["COLUMN_FOR_MULTIPLE_PASSIVES"],
            "passive_keepout_policy": "HARD_MACRO_OBSTRUCTION",
            "passive_escape_policy": "LOCAL_ESCAPE_THEN_CLUSTER_BYPASS",
            "mim_plus_crossing_policy": "M3_M2_M3_ISOLATION_GATEWAY",
            "signal_pin_x_policy": "CORE_SIDE_OPPOSITE_PASSIVE_CLUSTER",
            "boundary_corridor_grid_policy": "KEEP_EXACT_KEEPOUT_OFFSET",
            "resistor_rotations": [90],
            "resistor_orientation_policy": "ROUTABILITY_LEGALIZED_FOR_OUTWARD_ESCAPE",
            "signal_track_order": "TERMINAL_MEDIAN_Y",
            "exact_duplicate_segments_suppressed": True,
            "repair_versions_use_explicit_safe_gap": True,
        },
        "winner": winner,
        "candidates": candidates,
        "strategy_pair_comparisons": _pairwise_comparisons(candidates),
        "api_usage": usage,
        "handoff": (
            "Run CNPDK AI DRC repair on final/AI_generated_layout.gds"
            if winner else "Review LVS diagnoses and generation logs"
        ),
    }
    _write(run_dir / "layout_report.json", report)
    emit_progress("RUN_FINISHED", status=status, run_directory=str(run_dir), **usage)
    return run_dir
