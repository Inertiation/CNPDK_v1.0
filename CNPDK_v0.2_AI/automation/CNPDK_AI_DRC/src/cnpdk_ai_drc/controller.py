"""Transactional DRC-repair orchestration with DRC/LVS hard gates."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from .candidate_generator import (
    SUPPORTED_RULES,
    group_markers,
    normalize_category,
    proposals_for_group,
    repair_priority,
)
from .config import ProjectConfig
from .deck_runner import VerificationError, run_drc, run_lvs
from .deepseek_client import DeepSeekError, DeepSeekPolicy, deterministic_choice
from .geometry_quality import GeometryQualityError, canonicalize_geometry
from .marker_parser import count_markers, parse_lyrdb
from .models import CandidateResult
from .repair_runner import RepairExecutionError, apply_proposal
from .reporting import build_handoff_report
from .runtime_control import emit_progress, safe_checkpoint


class ControllerError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _group_signature(group) -> tuple[str, str]:
    return (group.category, repr(group.markers))


def _category_count(report: Path, category: str) -> int:
    wanted = normalize_category(category)
    return sum(
        normalize_category(marker.category) == wanted
        for marker in parse_lyrdb(report)
    )


def _is_bounded_rule_transition(
    *,
    rule_action: str,
    before_category_count: int,
    after_category_count: int,
    before_total: int,
    after_total: int,
    enabled: bool,
    budget: int,
) -> bool:
    return (
        enabled
        and rule_action in {"MIN_WIDTH", "ENCLOSURE", "VIA_SIZE"}
        and after_category_count < before_category_count
        and after_total <= before_total + budget
    )


def _add_api_usage(total: dict[str, int], usage: dict[str, int]) -> None:
    total["successful_calls"] = total.get("successful_calls", 0) + 1
    for name in (
        "prompt_tokens", "completion_tokens", "total_tokens",
        "prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "reasoning_tokens",
    ):
        total[name] = total.get(name, 0) + int(usage.get(name, 0))


class RepairController:
    def __init__(self, config: ProjectConfig):
        self.config = config
        self.worker = config.project_root / "klayout_scripts" / "apply_repair.py"
        self.geometry_worker = (
            config.project_root / "klayout_scripts" / "finalize_geometry.py"
        )
        if not self.worker.is_file():
            raise ControllerError(f"KLayout repair worker not found: {self.worker}")
        if not self.geometry_worker.is_file():
            raise ControllerError(
                f"KLayout geometry worker not found: {self.geometry_worker}"
            )

    def _new_run(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        directory = self.config.runs_directory / stamp
        suffix = 1
        while directory.exists():
            directory = self.config.runs_directory / f"{stamp}_{suffix}"
            suffix += 1
        directory.mkdir(parents=True)
        return directory

    def run(self) -> Path:
        cfg = self.config
        run_dir = self._new_run()
        baseline_dir = run_dir / "baseline"
        baseline_dir.mkdir()
        baseline_gds = baseline_dir / cfg.input_gds.name
        # The current CNPDK LVS deck resolves the reference by this canonical
        # name. Keep it stable even when candidate GDS filenames change.
        reference = baseline_dir / "TOP_reference.cir"
        shutil.copy2(cfg.input_gds, baseline_gds)
        shutil.copy2(cfg.reference_netlist, reference)

        history: dict = {
            "schema_version": 1,
            "started": datetime.now().isoformat(timespec="seconds"),
            "input_sha256": sha256(baseline_gds),
            "verification_decks": {
                "drc_path": str(cfg.tools.drc_deck),
                "drc_sha256": sha256(cfg.tools.drc_deck),
                "lvs_path": str(cfg.tools.lvs_deck),
                "lvs_sha256": sha256(cfg.tools.lvs_deck),
            },
            "iterations": [],
            "api_usage": {
                "successful_calls": 0,
                "failed_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "prompt_cache_hit_tokens": 0,
                "prompt_cache_miss_tokens": 0,
                "reasoning_tokens": 0,
            },
            "status": "RUNNING",
        }
        history_path = run_dir / "repair_history.json"
        _json(history_path, history)

        baseline_count, current_report, _ = run_drc(
            cfg.tools.klayout,
            cfg.tools.drc_deck,
            baseline_gds,
            baseline_dir,
            cfg.repair.process_timeout_seconds,
        )
        baseline_lvs, baseline_lvsdb, _ = run_lvs(
            cfg.tools.klayout,
            cfg.tools.lvs_deck,
            baseline_gds,
            reference,
            baseline_dir,
            cfg.repair.process_timeout_seconds,
        )
        history["baseline"] = {
            "drc_count": baseline_count,
            "lvs": baseline_lvs,
            "drc_report": str(current_report),
            "lvs_report": str(baseline_lvsdb or ""),
        }
        emit_progress(
            "BASELINE_COMPLETE", drc_count=baseline_count, lvs=baseline_lvs,
            run_directory=str(run_dir), max_iterations=cfg.repair.max_iterations,
        )
        _json(history_path, history)
        if baseline_lvs != "PASS":
            raise ControllerError("Baseline LVS is not PASS; repair is forbidden")
        if baseline_count == 0:
            history["status"] = "PASS"
            return self._finalize(run_dir, baseline_gds, current_report, baseline_lvsdb, history)

        current_gds = baseline_gds
        current_count = baseline_count
        hashes = {sha256(current_gds)}
        stagnation = 0
        accepted_lvsdb = baseline_lvsdb
        group_failures: dict[tuple[str, str], int] = {}
        # Deterministic single-candidate groups must not be executed twice from
        # an unchanged GDS. Multi-candidate route groups may still be retried
        # after another accepted transaction changes their neighborhood.
        max_group_failures = 1

        for iteration in range(1, cfg.repair.max_iterations + 1):
            if safe_checkpoint(
                "BETWEEN_ITERATIONS", iteration=iteration,
                drc_count=current_count, lvs="PASS",
            ):
                history["status"] = "STOPPED_BY_USER"
                history["message"] = "User requested a safe stop between transactions"
                break
            iteration_dir = run_dir / f"iteration_{iteration:02d}"
            iteration_dir.mkdir()
            markers = parse_lyrdb(current_report)
            groups = group_markers(markers, cfg.repair.safety_margin_um)
            executable_groups = [
                group
                for group in groups
                if group_failures.get(_group_signature(group), 0)
                < max_group_failures
            ]
            if not executable_groups:
                history["status"] = "STOPPED_UNSUPPORTED_DRC"
                history["message"] = "All remaining supported groups were attempted without a legal improving candidate"
                break

            # Stabilize primitive dimensions before relational spacing.  Within
            # one priority tier, prefer the transaction covering most markers.
            group = min(
                executable_groups,
                key=lambda item: (repair_priority(item.category), -len(item.markers), item.group_id),
            )
            group_signature = _group_signature(group)
            emit_progress(
                "ITERATION_STARTED", iteration=iteration,
                max_iterations=cfg.repair.max_iterations,
                drc_count=current_count, category=group.category,
                marker_count=len(group.markers), lvs="PASS",
            )
            input_category_count = _category_count(current_report, group.category)
            rule_action = SUPPORTED_RULES[normalize_category(group.category)][3]
            proposals = proposals_for_group(group, cfg.repair.candidates_per_iteration)
            candidates: list[CandidateResult] = []
            for proposal in proposals:
                candidate_dir = iteration_dir / proposal.proposal_id
                candidate_dir.mkdir()
                candidate_gds = candidate_dir / f"candidate_{proposal.proposal_id}.gds"
                result = CandidateResult(
                    proposal=proposal,
                    directory=str(candidate_dir),
                    gds_path=str(candidate_gds),
                )
                if (proposal.layer, proposal.datatype) not in cfg.repair.allowed_layers:
                    result.status = "REJECTED_FORBIDDEN_LAYER"
                    result.message = "Proposal targets a layer outside repair.allowed_layers"
                    candidates.append(result)
                    continue
                try:
                    repair_meta, _ = apply_proposal(
                        cfg.tools.klayout,
                        self.worker,
                        current_gds,
                        candidate_gds,
                        proposal,
                        candidate_dir,
                        cfg.repair.process_timeout_seconds,
                    )
                    result.modified_shape_count = int(
                        repair_meta.get("modified_shape_count", 0)
                    )
                    result.metadata["repair"] = repair_meta
                    count, report, _ = run_drc(
                        cfg.tools.klayout,
                        cfg.tools.drc_deck,
                        candidate_gds,
                        candidate_dir,
                        cfg.repair.process_timeout_seconds,
                    )
                    result.drc_count = count
                    result.drc_report = str(report)
                    result.metadata["target_category_before"] = input_category_count
                    result.metadata["target_category_after"] = _category_count(
                        report, group.category
                    )
                    result.status = "DRC_COMPLETE"
                except (RepairExecutionError, VerificationError, OSError) as error:
                    result.status = "REJECTED_EXECUTION"
                    result.message = str(error)
                candidates.append(result)

            improving = [
                item
                for item in candidates
                if item.status == "DRC_COMPLETE"
                and item.drc_count is not None
                and item.drc_count < current_count
            ]
            transitional = [
                item
                for item in candidates
                if item.status == "DRC_COMPLETE"
                and item.drc_count is not None
                and _is_bounded_rule_transition(
                    rule_action=rule_action,
                    before_category_count=input_category_count,
                    after_category_count=item.metadata.get(
                        "target_category_after", input_category_count
                    ),
                    before_total=current_count,
                    after_total=item.drc_count,
                    enabled=cfg.repair.allow_rule_transition,
                    budget=cfg.repair.temporary_drc_budget,
                )
            ]
            eligible = improving or transitional
            iteration_record = {
                "iteration": iteration,
                "input_sha256": sha256(current_gds),
                "input_drc_count": current_count,
                "group": {
                    "id": group.group_id,
                    "category": group.category,
                    "marker_count": len(group.markers),
                    "measured_gap_um": group.measured_gap_um,
                    "target_um": group.target_um,
                },
                "candidates": [item.to_dict() for item in candidates],
            }
            if not eligible:
                group_failures[group_signature] = (
                    group_failures.get(group_signature, 0) + 1
                )
                stagnation += 1
                iteration_record["decision"] = "NO_IMPROVEMENT"
                history["iterations"].append(iteration_record)
                _json(history_path, history)
                continue

            if len(eligible) == 1:
                selected_id = eligible[0].proposal.proposal_id
                reason = "Only one candidate passed the improvement/transition gate; API call skipped."
                decision_source = "DETERMINISTIC_SINGLE_CANDIDATE"
            else:
                try:
                    policy = DeepSeekPolicy(cfg.api)
                    selected_id, reason = policy.choose(
                        eligible,
                        cfg.repair.plan_strategy,
                        cfg.repair.engineer_prompt,
                    )
                    _add_api_usage(history["api_usage"], policy.last_usage)
                    iteration_record["api_usage"] = policy.last_usage
                    emit_progress("TOKEN_USAGE", **history["api_usage"])
                    decision_source = "DEEPSEEK"
                except DeepSeekError as error:
                    history["api_usage"]["failed_calls"] += 1
                    selected_id, reason = deterministic_choice(
                        eligible, cfg.repair.plan_strategy
                    )
                    decision_source = "AI_FALLBACK"
                    iteration_record["api_error"] = str(error)

            ordered = sorted(
                eligible,
                key=lambda item: (
                    0 if item.proposal.proposal_id == selected_id else 1,
                    item.metadata.get("target_category_after", 10**9),
                    item.drc_count,
                    abs(item.proposal.delta_um),
                ),
            )
            accepted = None
            for candidate in ordered:
                candidate_dir = Path(candidate.directory)
                candidate_gds = Path(candidate.gds_path)
                try:
                    lvs_status, lvsdb, _ = run_lvs(
                        cfg.tools.klayout,
                        cfg.tools.lvs_deck,
                        candidate_gds,
                        reference,
                        candidate_dir,
                        cfg.repair.process_timeout_seconds,
                    )
                    candidate.lvs_status = lvs_status
                    if lvs_status == "PASS":
                        candidate.status = "ACCEPTED"
                        accepted = candidate
                        accepted_lvsdb = lvsdb
                        break
                    candidate.status = "REJECTED_LVS"
                except VerificationError as error:
                    candidate.status = "REJECTED_LVS_ERROR"
                    candidate.message = str(error)

            iteration_record["decision_source"] = decision_source
            iteration_record["decision_reason"] = reason
            iteration_record["selected_candidate"] = (
                accepted.proposal.proposal_id if accepted else None
            )
            iteration_record["candidates"] = [item.to_dict() for item in candidates]
            history["iterations"].append(iteration_record)
            _json(history_path, history)
            emit_progress(
                "ITERATION_COMPLETE", iteration=iteration,
                drc_count=(accepted.drc_count if accepted else current_count),
                category=group.category,
                selected=(accepted.proposal.proposal_id if accepted else "NONE"),
                lvs=(accepted.lvs_status if accepted else "NOT_RUN"),
            )

            if accepted is None:
                # Re-running the same deterministic proposals from an unchanged
                # GDS only wastes API/verification time. Stop at the first full
                # LVS rejection and leave the baseline as best-effort output.
                history["status"] = "STOPPED_LVS_REJECTION"
                history["message"] = (
                    "Every DRC-improving candidate failed the LVS hard gate"
                )
                break

            new_hash = sha256(Path(accepted.gds_path))
            if new_hash in hashes:
                history["status"] = "STOPPED_REPEATED_STATE"
                break
            hashes.add(new_hash)
            current_gds = Path(accepted.gds_path)
            current_report = Path(accepted.drc_report)
            current_count = int(accepted.drc_count)
            stagnation = 0
            group_failures.pop(group_signature, None)
            if current_count == 0:
                history["status"] = "PASS"
                break
        else:
            history["status"] = "STOPPED_MAX_ITERATIONS"

        if current_count == 0:
            history["status"] = "PASS"
        elif history.get("status") == "RUNNING":
            history["status"] = "INCOMPLETE"
        _json(history_path, history)
        return self._finalize(run_dir, current_gds, current_report, accepted_lvsdb, history)

    def _finalize(
        self,
        run_dir: Path,
        gds: Path,
        drc_report: Path,
        lvs_report: Path | None,
        history: dict,
    ) -> Path:
        final_drc_count = count_markers(drc_report)
        passed = history.get("status") == "PASS" and final_drc_count == 0

        # DRC/LVS allow electrically harmless overlapping Path boundaries that
        # look like spurs in the editor.  Canonicalize only after iterative
        # repair, then re-run both sign-off decks.  The canonicalized result is
        # accepted only when it remains DRC=0 and LVS=PASS.
        geometry_record = {"status": "NOT_RUN"}
        if passed:
            geometry_dir = run_dir / "geometry_finalize"
            canonical_gds = geometry_dir / "canonicalized.gds"
            references = sorted((run_dir / "baseline").glob("*_reference.cir"))
            try:
                quality, payload = canonicalize_geometry(
                    self.config.tools.klayout,
                    self.geometry_worker,
                    gds,
                    canonical_gds,
                    geometry_dir,
                    self.config.repair.process_timeout_seconds,
                )
                canonical_count, canonical_drc, _ = run_drc(
                    self.config.tools.klayout,
                    self.config.tools.drc_deck,
                    canonical_gds,
                    geometry_dir,
                    self.config.repair.process_timeout_seconds,
                )
                if not references:
                    raise GeometryQualityError("reference netlist unavailable")
                canonical_lvs, canonical_lvsdb, _ = run_lvs(
                    self.config.tools.klayout,
                    self.config.tools.lvs_deck,
                    canonical_gds,
                    references[0],
                    geometry_dir,
                    self.config.repair.process_timeout_seconds,
                )
                if canonical_count != 0 or canonical_lvs != "PASS":
                    raise GeometryQualityError(
                        f"canonicalized verification failed: DRC={canonical_count}, LVS={canonical_lvs}"
                    )
                gds = canonical_gds
                drc_report = canonical_drc
                lvs_report = canonical_lvsdb
                final_drc_count = canonical_count
                geometry_record = {
                    "status": "PASS",
                    "reason": quality.reason,
                    "verification": {"drc_count": 0, "lvs": "PASS"},
                    "details": payload,
                }
            except (GeometryQualityError, VerificationError, OSError) as error:
                geometry_record = {"status": "FAIL", "reason": str(error)}
                passed = False
                history["status"] = "STOPPED_GEOMETRY_QUALITY_GATE"

        history["geometry_quality_gate"] = geometry_record
        output_dir = run_dir / ("final" if passed else "best_effort")
        output_dir.mkdir(exist_ok=True)
        output_name = "repaired.gds" if passed else "last_verified.gds"
        shutil.copy2(gds, output_dir / output_name)
        shutil.copy2(
            drc_report,
            output_dir / ("final_DRC.lyrdb" if passed else "remaining_DRC.lyrdb"),
        )
        if lvs_report and lvs_report.is_file():
            shutil.copy2(
                lvs_report,
                output_dir / ("final_LVS.lvsdb" if passed else "last_LVS.lvsdb"),
            )
        # Keep the reference beside every accepted GDS so the stock CNPDK LVS
        # deck can be rerun manually without reconstructing the run context.
        references = sorted((run_dir / "baseline").glob("*_reference.cir"))
        if references:
            shutil.copy2(references[0], output_dir / "TOP_reference.cir")
        history["final_drc_count"] = final_drc_count
        history["pass_gate"] = passed
        history["output_kind"] = "REPAIRED" if passed else "BEST_EFFORT_NOT_REPAIRED"
        summary = [
            "CNPDK AI DRC Repair Summary",
            "================================",
            f"Status: {history.get('status')}",
            f"Pass gate: {'PASS' if passed else 'FAIL'}",
            f"Remaining DRC markers: {final_drc_count}",
            f"Geometry quality gate: {geometry_record.get('status')}",
            f"Input SHA256: {history.get('input_sha256')}",
            f"Iterations: {len(history.get('iterations', []))}",
            f"AI API successful calls: {history.get('api_usage', {}).get('successful_calls', 0)}",
            f"AI API failed calls: {history.get('api_usage', {}).get('failed_calls', 0)}",
            f"AI total tokens: {history.get('api_usage', {}).get('total_tokens', 0)}",
            f"Output kind: {history['output_kind']}",
            f"Output: {output_dir / output_name}",
            "",
            "PASS requires DRC=0, LVS=PASS and geometry-quality PASS.",
            "A best_effort output is diagnostic only and must not be called repaired.",
        ]
        (run_dir / "summary.txt").write_text("\n".join(summary), encoding="utf-8")
        history["finished"] = datetime.now().isoformat(timespec="seconds")
        history["output_sha256"] = sha256(output_dir / output_name)
        _json(run_dir / "repair_history.json", history)
        try:
            report_json = build_handoff_report(run_dir, history, drc_report)
            history["handoff_report"] = {
                "ui_report": True, "json": str(report_json)
            }
            _json(run_dir / "repair_history.json", history)
        except (OSError, ValueError) as error:
            history["handoff_report"] = {"status": "ERROR", "message": str(error)}
        emit_progress(
            "RUN_FINISHED", status=history.get("status"),
            drc_count=final_drc_count, lvs=("PASS" if lvs_report else "UNKNOWN"),
            run_directory=str(run_dir),
            **history.get("api_usage", {}),
        )
        return run_dir
