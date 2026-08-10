"""Hard gates and lexicographic scoring for independent repair plans."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class PlanScore:
    plan_id: str
    strategy: str
    eligible: bool
    fixed_objects_unchanged: bool
    topology_preserved: bool
    lvs_pass: bool
    drc_zero: bool
    new_drc_categories: int
    remaining_drc: int
    modified_shapes: int
    total_displacement_um: float
    requested_margin_um: float
    disqualification: str = ""

    def rank_key(self) -> tuple[Any, ...]:
        """Lower is better; hard-gate failures can never win."""
        return (
            0 if self.eligible else 1,
            0 if self.drc_zero else 1,
            self.new_drc_categories,
            self.remaining_drc,
            self.modified_shapes,
            round(self.total_displacement_um, 9),
            self.plan_id,
        )

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["rank_key"] = list(self.rank_key())
        return payload


def score_plan(
    plan_id: str,
    strategy: str,
    history: dict[str, Any],
    baseline_categories: set[str],
    final_categories: set[str],
    requested_margin_um: float,
) -> PlanScore:
    accepted = [
        candidate
        for iteration in history.get("iterations", [])
        for candidate in iteration.get("candidates", [])
        if candidate.get("status") == "ACCEPTED"
    ]
    route_actions = {
        "MOVE_VERTICAL_ROUTE_WITH_JUNCTIONS",
        "MOVE_HORIZONTAL_ROUTE_WITH_JUNCTIONS",
    }
    local_actions = {
        "INCREASE_PATH_WIDTH",
        "INCREASE_VIA_SIZE",
        "MOVE_VIA_X_WITHIN_LANDING",
        "MOVE_VIA_Y_WITHIN_LANDING",
        "ADD_METAL_VIA_ENCLOSURE",
    }

    def contract_passes(item: dict[str, Any]) -> bool:
        action = item.get("proposal", {}).get("action")
        metadata = item.get("metadata", {}).get("repair", {})
        if action in route_actions:
            return (
                metadata.get("no_unplanned_stubs") is True
                and metadata.get("junctions_relocated") is True
                and metadata.get("remote_endpoints_preserved") is True
            )
        if action in local_actions:
            return (
                metadata.get("top_cell_only") is True
                and metadata.get("child_cells_unchanged") is True
                and metadata.get("destructive_edit") is False
            )
        return False

    fixed_objects_unchanged = all(contract_passes(item) for item in accepted)
    topology_preserved = all(item.get("lvs_status") == "PASS" for item in accepted)
    lvs_pass = bool(history.get("pass_gate")) and topology_preserved
    remaining = int(history.get("final_drc_count", 10**9))
    drc_zero = remaining == 0
    eligible = fixed_objects_unchanged and topology_preserved and lvs_pass and drc_zero
    reasons = []
    if not fixed_objects_unchanged:
        reasons.append("fixed-object execution contract failed")
    if not topology_preserved or not lvs_pass:
        reasons.append("LVS/topology hard gate failed")
    if not drc_zero:
        reasons.append("DRC is not zero")
    modified = sum(int(item.get("modified_shape_count", 0)) for item in accepted)
    displacement = sum(
        abs(float(item.get("proposal", {}).get("delta_um", 0.0)))
        for item in accepted
    )
    return PlanScore(
        plan_id=plan_id,
        strategy=strategy,
        eligible=eligible,
        fixed_objects_unchanged=fixed_objects_unchanged,
        topology_preserved=topology_preserved,
        lvs_pass=lvs_pass,
        drc_zero=drc_zero,
        new_drc_categories=len(final_categories - baseline_categories),
        remaining_drc=remaining,
        modified_shapes=modified,
        total_displacement_um=displacement,
        requested_margin_um=requested_margin_um,
        disqualification="; ".join(reasons),
    )
