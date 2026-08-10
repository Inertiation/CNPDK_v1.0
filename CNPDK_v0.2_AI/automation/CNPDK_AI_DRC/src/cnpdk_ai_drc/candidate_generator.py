"""Turn supported DRC markers into bounded repair proposals."""

from __future__ import annotations

import re
from collections import defaultdict

from .models import DRCMarker, MarkerGroup, RepairProposal


SUPPORTED_RULES = {
    "7.1_M1.MIN_WIDTH": (34, 0, 0.23, "MIN_WIDTH"),
    "7.2_M1.MIN_SPACE": (34, 0, 0.23, "MIN_SPACE"),
    "7.4_M1.ENC.VIA1": (34, 0, 0.06, "ENCLOSURE"),
    "8.1_VIA1.MIN_SIZE": (35, 0, 0.26, "VIA_SIZE"),
    "8.2_VIA1.MIN_SPACE": (35, 0, 0.26, "VIA_SPACE"),
    "9.1_M2.MIN_WIDTH": (36, 0, 0.28, "MIN_WIDTH"),
    "9.2_M2.MIN_SPACE": (36, 0, 0.28, "MIN_SPACE"),
    "9.3_M2.ENC.VIA1": (36, 0, 0.06, "ENCLOSURE"),
    "9.4_M2.ENC.NORMAL_VIA2": (36, 0, 0.06, "ENCLOSURE"),
    "10.1_VIA2.MIN_SIZE": (38, 0, 0.26, "VIA_SIZE"),
    "10.2_VIA2.MIN_SPACE": (38, 0, 0.26, "VIA_SPACE"),
    "11.1_M3.MIN_WIDTH": (42, 0, 0.28, "MIN_WIDTH"),
    "11.2_M3.MIN_SPACE": (42, 0, 0.28, "MIN_SPACE"),
    "11.3_M3.ENC.NORMAL_VIA2": (42, 0, 0.06, "ENCLOSURE"),
}

# Lower value repairs first.  Geometry-defining rules precede spacing so a
# later width/cut expansion cannot recreate a spacing error already repaired.
RULE_PRIORITY = {
    "MIN_WIDTH": 10,
    "ENCLOSURE": 20,
    "VIA_SIZE": 30,
    "VIA_SPACE": 40,
    "MIN_SPACE": 50,
}


def repair_priority(category: str) -> int:
    normalized = normalize_category(category)
    return RULE_PRIORITY[SUPPORTED_RULES[normalized][3]]


def normalize_category(category: str) -> str:
    return re.sub(r"^'+|'+$", "", category.strip())


def group_markers(markers: list[DRCMarker], safety_margin_um: float) -> list[MarkerGroup]:
    """Group identical physical violations while retaining every supported rule."""
    buckets: dict[tuple[str, str, float, float], list[DRCMarker]] = defaultdict(list)
    for marker in markers:
        category = normalize_category(marker.category)
        if category not in SUPPORTED_RULES:
            continue
        layer, datatype, minimum, action = SUPPORTED_RULES[category]
        coordinates = sorted(
            (
                round(point.x, 6),
                round(point.y, 6),
            )
            for edge in (marker.first, marker.second)
            for point in (edge.start, edge.end)
        )
        # Spacing markers along the same pair of long collinear routes are one
        # transaction. Other rules are kept local to their reported geometry.
        if action == "MIN_SPACE" and marker.first.vertical and marker.second.vertical:
            edges = sorted((marker.first.start.x, marker.second.start.x))
            key = (category, marker.cell, "V", round(edges[0], 6), round(edges[1], 6))
        elif action == "MIN_SPACE" and marker.first.horizontal and marker.second.horizontal:
            edges = sorted((marker.first.start.y, marker.second.start.y))
            key = (category, marker.cell, "H", round(edges[0], 6), round(edges[1], 6))
        else:
            key = (category, marker.cell, action, tuple(coordinates))
        buckets[key].append(marker)

    result: list[MarkerGroup] = []
    for index, (key, items) in enumerate(sorted(buckets.items()), 1):
        category, cell = key[0], key[1]
        layer, datatype, minimum, _action = SUPPORTED_RULES[category]
        result.append(
            MarkerGroup(
                group_id=f"G{index:03d}",
                category=category,
                cell=cell,
                markers=tuple(items),
                layer=layer,
                datatype=datatype,
                minimum_um=minimum,
                target_um=minimum + safety_margin_um,
            )
        )
    return result


def proposals_for_group(group: MarkerGroup, limit: int = 3) -> list[RepairProposal]:
    first = group.markers[0]
    required = max(0.0, group.target_um - group.measured_gap_um)
    all_x = [
        point.x for marker in group.markers for edge in (marker.first, marker.second)
        for point in (edge.start, edge.end)
    ]
    y_values = [
        point.y
        for marker in group.markers
        for edge in (marker.first, marker.second)
        for point in (edge.start, edge.end)
    ]
    x_span = (min(all_x), max(all_x))
    y_span = (min(y_values), max(y_values))
    _layer, _datatype, _minimum, rule_action = SUPPORTED_RULES[group.category]

    if rule_action in ("MIN_SPACE", "VIA_SPACE") and first.first.vertical and first.second.vertical:
        low, high = sorted((first.first.start.x, first.second.start.x))
        action = (
            "MOVE_VERTICAL_ROUTE_WITH_JUNCTIONS"
            if rule_action == "MIN_SPACE" else "MOVE_VIA_X_WITHIN_LANDING"
        )
        span = y_span
    elif rule_action in ("MIN_SPACE", "VIA_SPACE") and first.first.horizontal and first.second.horizontal:
        low, high = sorted((first.first.start.y, first.second.start.y))
        action = (
            "MOVE_HORIZONTAL_ROUTE_WITH_JUNCTIONS"
            if rule_action == "MIN_SPACE" else "MOVE_VIA_Y_WITHIN_LANDING"
        )
        span = x_span
    else:
        low, high = x_span
        span = y_span
        action = {
            "MIN_WIDTH": "INCREASE_PATH_WIDTH",
            "VIA_SIZE": "INCREASE_VIA_SIZE",
            "ENCLOSURE": "ADD_METAL_VIA_ENCLOSURE",
        }[rule_action]

    if rule_action not in ("MIN_SPACE", "VIA_SPACE"):
        variants = (0.0, 0.01, 0.02)
        return [
            RepairProposal(
                proposal_id=f"{group.group_id}_MARGIN_{index}",
                group_id=group.group_id,
                action=action,
                layer=group.layer,
                datatype=group.datatype,
                target_edge_um=low,
                delta_um=required + extra,
                marker_edges_um=(low, high),
                marker_span_um=span,
                reason=f"Repair {group.category} with {extra:.2f} um extra margin.",
            )
            for index, extra in enumerate(variants, 1)
        ][: max(1, limit)]

    candidates = [
        RepairProposal(
            proposal_id=f"{group.group_id}_LEFT",
            group_id=group.group_id,
            action=action,
            layer=group.layer,
            datatype=group.datatype,
            target_edge_um=low,
            delta_um=-required,
            marker_edges_um=(low, high),
            marker_span_um=span,
            reason="Move the left route and relocate its direct junctions.",
        ),
        RepairProposal(
            proposal_id=f"{group.group_id}_RIGHT",
            group_id=group.group_id,
            action=action,
            layer=group.layer,
            datatype=group.datatype,
            target_edge_um=high,
            delta_um=required,
            marker_edges_um=(low, high),
            marker_span_um=span,
            reason="Move the right route and relocate its direct junctions.",
        ),
        RepairProposal(
            proposal_id=f"{group.group_id}_RIGHT_MARGIN",
            group_id=group.group_id,
            action=action,
            layer=group.layer,
            datatype=group.datatype,
            target_edge_um=high,
            delta_um=required + 0.02,
            marker_edges_um=(low, high),
            marker_span_um=span,
            reason="Move the right routing edge with an additional 0.02 um robustness margin.",
        ),
    ]
    return candidates[: max(1, limit)]
