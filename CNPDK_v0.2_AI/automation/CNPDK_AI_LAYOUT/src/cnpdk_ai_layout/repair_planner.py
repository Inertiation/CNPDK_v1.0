"""Deterministic whole-layout regeneration plans for LVS closure."""

from __future__ import annotations


def build_repair_plan(original: dict, diagnosis: dict, attempt: int) -> dict:
    if attempt not in {1, 2, 3}:
        raise ValueError("LVS repair attempt must be 1, 2 or 3")
    plan = dict(original)
    plan["repair_attempt"] = attempt
    plan["repair_classification"] = diagnosis.get("classification", "UNKNOWN")
    plan["repair_short_nets"] = diagnosis.get("shorts", [])
    plan["repair_open_nets"] = diagnosis.get("opens", [])
    plan["passive_order_policy"] = "RES_NEAR_CORE"
    plan["passive_escape_policy"] = "OUTWARD"
    # Initial candidates use route-demand compaction. A topology repair must
    # honor its deliberately enlarged corridor instead of compacting it away.
    plan["adaptive_passive_gap"] = False

    if attempt == 1:
        plan["repair_strategy"] = "短路拆线并向外重布"
        plan["passive_region_gap_um"] = max(
            6.0, float(plan.get("passive_region_gap_um", 6.0)) + 1.0
        )
        plan["passive_track_offset_um"] = 0.70
    elif attempt == 2:
        plan["repair_strategy"] = "镜像无源区并更换逃逸侧"
        plan["passive_side"] = (
            "LEFT" if str(original.get("passive_side", "RIGHT")).upper() == "RIGHT" else "RIGHT"
        )
        plan["passive_region_gap_um"] = max(
            7.0, float(original.get("passive_region_gap_um", 6.0)) + 2.0
        )
        plan["channel_scale"] = min(
            1.40, float(original.get("channel_scale", 1.0)) + 0.15
        )
        plan["passive_track_offset_um"] = 1.40
    else:
        plan["repair_strategy"] = "扩大通道并完全重新布线"
        plan["passive_side"] = str(original.get("passive_side", "RIGHT")).upper()
        plan["passive_region_gap_um"] = min(
            10.0, float(original.get("passive_region_gap_um", 6.0)) + 3.0
        )
        plan["outer_margin_um"] = min(
            5.0, float(original.get("outer_margin_um", 2.0)) + 1.0
        )
        plan["channel_scale"] = min(
            1.40, float(original.get("channel_scale", 1.0)) + 0.30
        )
        plan["passive_track_offset_um"] = 2.10
    plan["display_name"] = "{}·LVS修复{}".format(
        original.get("display_name", original.get("name", "候选")), attempt
    )
    return plan
