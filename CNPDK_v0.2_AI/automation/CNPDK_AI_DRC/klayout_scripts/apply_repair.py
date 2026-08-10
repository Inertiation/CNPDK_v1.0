# -*- coding: utf-8 -*-
"""KLayout batch worker for one bounded Manhattan-path repair.

Run only through KLayout's Python interpreter:
  klayout_app.exe -b -r apply_repair.py \
    -rd input_gds=... -rd output_gds=... \
    -rd proposal_json=... -rd result_json=...

The worker edits one top-cell Path segment and its minimum-impact connection
neighborhood. Directly attached Via instances follow the moved metal; the
opposite-layer top-level Path is changed only when its connection endpoint must
stretch. Device/PCell contents, remote endpoints and pre-existing branches are
never edited. Port labels attached to the moved route follow that route.
"""

from __future__ import print_function

import json
import traceback

import pya


FORBIDDEN_FIXED_LAYERS = (21, 22, 30, 31, 32, 33, 117)


def required_global(name):
    value = globals().get(name)
    if value is None or str(value).strip() == "":
        raise RuntimeError("Missing -rd parameter: {}".format(name))
    return str(value)


def read_json(path):
    with open(path, "r", encoding="utf-8") as stream:
        return json.load(stream)


def write_json(path, payload):
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)


def overlap_length(a1, a2, b1, b2):
    return max(0, min(max(a1, a2), max(b1, b2)) - max(min(a1, a2), min(b1, b2)))


def path_points(path):
    return [pya.Point(point.x, point.y) for point in path.each_point()]


def shifted_points(points, segment_index, new_coordinate, axis="X"):
    """Move one Manhattan segment and stretch only its existing neighbors."""
    p1 = points[segment_index]
    p2 = points[segment_index + 1]
    if axis == "X" and p1.x != p2.x:
        raise RuntimeError("Selected segment is not vertical")
    if axis == "Y" and p1.y != p2.y:
        raise RuntimeError("Selected segment is not horizontal")

    last_segment = len(points) - 2
    result = [pya.Point(point.x, point.y) for point in points]

    if segment_index == 0:
        if axis == "X":
            result[0] = pya.Point(new_coordinate, result[0].y)
            result[1] = pya.Point(new_coordinate, result[1].y)
        else:
            result[0] = pya.Point(result[0].x, new_coordinate)
            result[1] = pya.Point(result[1].x, new_coordinate)
        return result

    if segment_index == last_segment:
        if axis == "X":
            result[-2] = pya.Point(new_coordinate, result[-2].y)
            result[-1] = pya.Point(new_coordinate, result[-1].y)
        else:
            result[-2] = pya.Point(result[-2].x, new_coordinate)
            result[-1] = pya.Point(result[-1].x, new_coordinate)
        return result

    previous = result[segment_index - 1]
    following = result[segment_index + 2]
    neighbors_are_orthogonal = (
        previous.y == p1.y and following.y == p2.y
        if axis == "X"
        else previous.x == p1.x and following.x == p2.x
    )
    if not neighbors_are_orthogonal:
        raise RuntimeError(
            "Internal vertical segment is not bounded by horizontal Manhattan segments"
        )
    if axis == "X":
        result[segment_index] = pya.Point(new_coordinate, p1.y)
        result[segment_index + 1] = pya.Point(new_coordinate, p2.y)
    else:
        result[segment_index] = pya.Point(p1.x, new_coordinate)
        result[segment_index + 1] = pya.Point(p2.x, new_coordinate)
    return result


def boxes_touch(first, second):
    return not (
        first.right < second.left
        or second.right < first.left
        or first.top < second.bottom
        or second.top < first.bottom
    )


def expanded_box(box, amount):
    return pya.Box(
        box.left - amount, box.bottom - amount,
        box.right + amount, box.top + amount,
    )


def union_box(boxes):
    return pya.Box(
        min(box.left for box in boxes), min(box.bottom for box in boxes),
        max(box.right for box in boxes), max(box.top for box in boxes),
    )


def fixed_object_signature(top, layout):
    """Snapshot device/contact-array anchors and forbidden process layers.

    Via PCell instances are intentionally excluded because route transactions
    may relocate them.  MOS, resistor, capacitor, guardring and Contact-array
    instances remain part of the signature and therefore cannot move.
    """
    via_indices = [
        layout.layer(pya.LayerInfo(layer, 0)) for layer in (35, 38)
    ]
    instances = []
    for instance in top.each_inst():
        is_via_instance = any(not instance.bbox(index).empty() for index in via_indices)
        if is_via_instance:
            continue
        instances.append((instance.cell.name, str(instance), str(instance.bbox())))
    fixed_shapes = []
    for gds_layer in FORBIDDEN_FIXED_LAYERS:
        index = layout.layer(pya.LayerInfo(gds_layer, 0))
        for shape in top.shapes(index).each():
            fixed_shapes.append((gds_layer, str(shape.bbox()), str(shape)))
    return sorted(instances), sorted(fixed_shapes)


def assert_fixed_objects_unchanged(before, top, layout):
    after = fixed_object_signature(top, layout)
    if after != before:
        raise RuntimeError("Fixed device/contact/process geometry changed during repair")
    return {
        "fixed_objects_unchanged": True,
        "anchored_instance_count": len(before[0]),
        "forbidden_top_shape_count": len(before[1]),
    }


def endpoint_box(point, half_width):
    return pya.Box(
        point.x - half_width,
        point.y - half_width,
        point.x + half_width,
        point.y + half_width,
    )


def remap_anchor_offset(offset, old_half_width, new_half_width, tolerance=3):
    """Preserve center/edge/interior anchoring when route width changes."""
    if abs(offset) <= tolerance:
        return 0, "CENTER"
    if abs(abs(offset) - old_half_width) <= tolerance:
        sign = -1 if offset < 0 else 1
        return sign * new_half_width, "NEGATIVE_EDGE" if sign < 0 else "POSITIVE_EDGE"
    # An intentional interior overlap remains an interior overlap.  Do not
    # silently reinterpret it as a centerline connection.
    return offset, "INTERIOR_OFFSET"


def unique_endpoint_at(shape, junction):
    points = path_points(shape.path)
    hits = []
    for point_index in (0, len(points) - 1):
        point = points[point_index]
        if (
            junction.left <= point.x <= junction.right
            and junction.bottom <= point.y <= junction.top
        ):
            hits.append(point_index)
    if len(hits) != 1:
        raise RuntimeError("Connection is not a unique Path endpoint")
    point_index = hits[0]
    neighbor_index = 1 if point_index == 0 else len(points) - 2
    return point_index, points[point_index], points[neighbor_index]


def rebuild_width_endpoints(top, layer_index, target_shape, points, old_width, new_width):
    """Rebuild unique orthogonal connections after a Path-width change.

    Edge-anchored branches follow the new metal edge, center-anchored branches
    remain centered and intentional interior offsets are preserved.  Multiple
    candidates at one endpoint are a T/cross node and are rejected.
    """
    old_half = old_width // 2
    new_half = new_width // 2
    rebuilt = []
    for target_index, neighbor_index in ((0, 1), (len(points) - 1, len(points) - 2)):
        target_point = points[target_index]
        target_neighbor = points[neighbor_index]
        connections = directly_connected_same_layer_paths(
            top, layer_index, target_shape, target_point, old_half,
            reject_ambiguous=False,
        )
        if len(connections) > 1:
            # Widening cannot disconnect an existing T/cross node. Keep its
            # branches anchored and let the full DRC/LVS gates judge the wider
            # trunk. Only a unique orthogonal endpoint needs remapping.
            continue
        if not connections:
            continue
        connected = connections[0]
        old_junction = endpoint_box(target_point, max(old_half, connected.path.width // 2))
        _index, endpoint, neighbor = unique_endpoint_at(connected, old_junction)
        target_horizontal = target_point.y == target_neighbor.y
        connected_vertical = endpoint.x == neighbor.x
        if target_horizontal == connected_vertical:
            axis = "Y" if target_horizontal else "X"
        else:
            # Collinear continuation needs no endpoint displacement.  Its
            # width transition remains centered and is legal DRC geometry.
            continue
        center = target_point.y if axis == "Y" else target_point.x
        coordinate = endpoint.y if axis == "Y" else endpoint.x
        new_offset, anchor_kind = remap_anchor_offset(
            coordinate - center, old_half, new_half
        )
        desired = center + new_offset
        adjustment = stretch_connected_endpoint(
            layer_index,
            top,
            connected,
            old_junction,
            endpoint_box(target_point, max(new_half, connected.path.width // 2)),
            desired - coordinate,
            axis,
        )
        if adjustment is None:
            raise RuntimeError("Width-junction endpoint was not rebuilt")
        adjustment.update({
            "target_endpoint_index": target_index,
            "anchor_kind": anchor_kind,
            "old_anchor_offset_dbu": coordinate - center,
            "new_anchor_offset_dbu": new_offset,
            "width_junction_rebuilt": True,
        })
        rebuilt.append(adjustment)
    return rebuilt


def connection_stacks(route_layer):
    """Return (via layer, opposite metal layer) pairs for CNPDK routing."""
    return {
        34: ((35, 36),),
        36: ((35, 34), (38, 42)),
        42: ((38, 36),),
    }.get(route_layer, ())


def directly_attached_vias(top, layout, route_layer, endpoints, half_width):
    """Locate single Via PCell instances touching the moved segment endpoints."""
    route_index = layout.layer(pya.LayerInfo(route_layer, 0))
    result = []
    seen = set()
    for instance in top.each_inst():
        if len(instance) != 1:
            continue
        for via_layer, opposite_layer in connection_stacks(route_layer):
            via_index = layout.layer(pya.LayerInfo(via_layer, 0))
            opposite_index = layout.layer(pya.LayerInfo(opposite_layer, 0))
            route_box = instance.bbox(route_index)
            via_box = instance.bbox(via_index)
            opposite_box = instance.bbox(opposite_index)
            if route_box.empty() or via_box.empty() or opposite_box.empty():
                continue
            for endpoint_index, point in endpoints:
                if not boxes_touch(route_box, endpoint_box(point, half_width)):
                    continue
                identity = (str(instance), endpoint_index, via_layer)
                if identity in seen:
                    continue
                seen.add(identity)
                result.append(
                    {
                        "instance": instance,
                        "endpoint_index": endpoint_index,
                        "via_layer": via_layer,
                        "opposite_layer": opposite_layer,
                        "route_box": route_box,
                        "via_box": via_box,
                        "opposite_box": opposite_box,
                    }
                )
    return result


def connected_opposite_paths(top, layout, connection):
    layer_index = layout.layer(pya.LayerInfo(connection["opposite_layer"], 0))
    result = []
    for shape in top.shapes(layer_index).each():
        if shape.is_path() and boxes_touch(shape.bbox(), connection["opposite_box"]):
            result.append((layer_index, shape))
    return result


def directly_connected_same_layer_paths(
    top, layer_index, moved_shape, point, half_width, reject_ambiguous=True
):
    """Find top-level same-layer Paths whose unique endpoint forms this corner.

    A route endpoint may be connected to an orthogonal Path without a Via.  In
    that case the orthogonal endpoint must stretch with the moved route.  A
    mid-Path/T-junction is deliberately rejected because moving it would need a
    new branch rather than a simple endpoint update.
    """
    junction = endpoint_box(point, half_width)
    result = []
    for candidate in top.shapes(layer_index).each():
        if candidate == moved_shape or not candidate.is_path():
            continue
        if not boxes_touch(candidate.bbox(), junction):
            continue
        points = path_points(candidate.path)
        endpoint_hits = []
        for point_index in (0, len(points) - 1):
            endpoint = points[point_index]
            if (
                junction.left <= endpoint.x <= junction.right
                and junction.bottom <= endpoint.y <= junction.top
            ):
                endpoint_hits.append(point_index)
        if len(endpoint_hits) == 1:
            result.append(candidate)
        elif reject_ambiguous and boxes_touch(candidate.bbox(), junction):
            raise RuntimeError(
                "Same-layer junction is not a unique Path endpoint; branch reconstruction required"
            )
    return result


def stretch_connected_endpoint(layer_index, top, shape, old_box, new_box, delta, axis="X"):
    """Synchronize a unique connection endpoint; never add a branch.

    Coverage alone is insufficient: when the Via originally belongs to a Path
    endpoint, that endpoint follows the Via even if the old Path would still
    overlap the moved Via. This preserves the original junction relationship
    and prevents a residual protruding metal stub. A true mid-Path connection
    stays unchanged while it continues to cover the moved Via.
    """
    path = shape.path
    points = path_points(path)
    endpoint_candidates = []
    for point_index in (0, len(points) - 1):
        point = points[point_index]
        if old_box.left <= point.x <= old_box.right and old_box.bottom <= point.y <= old_box.top:
            endpoint_candidates.append(point_index)
    if not endpoint_candidates and boxes_touch(shape.bbox(), new_box):
        return None
    if len(endpoint_candidates) != 1:
        raise RuntimeError(
            "Opposite-layer connection is not a unique top-level Path endpoint"
        )

    point_index = endpoint_candidates[0]
    neighbor_index = 1 if point_index == 0 else len(points) - 2
    point = points[point_index]
    neighbor = points[neighbor_index]
    if axis == "X" and point.y != neighbor.y:
        raise RuntimeError(
            "Opposite-layer endpoint cannot follow an X-only move without a new jog"
        )
    if axis == "Y" and point.x != neighbor.x:
        raise RuntimeError(
            "Opposite-layer endpoint cannot follow a Y-only move without a new jog"
        )
    old_coordinate = point.x if axis == "X" else point.y
    neighbor_coordinate = neighbor.x if axis == "X" else neighbor.y
    moved_coordinate = old_coordinate + delta
    old_side = old_coordinate - neighbor_coordinate
    new_side = moved_coordinate - neighbor_coordinate
    # Path point order is not a geometric direction: a horizontal Path may be
    # stored left-to-right or right-to-left. Crossing is detected by a change
    # of side relative to the fixed neighboring point, independent of order.
    if old_side == 0 or old_side * new_side <= 0:
        raise RuntimeError("Endpoint stretch would cross the remote Path endpoint")
    points[point_index] = (
        pya.Point(moved_coordinate, point.y)
        if axis == "X" else pya.Point(point.x, moved_coordinate)
    )
    replacement = pya.Path(
        points, path.width, path.bgn_ext, path.end_ext, path.round
    )
    top.shapes(layer_index).insert(replacement)
    shape.delete()
    if not boxes_touch(replacement.bbox(), new_box):
        raise RuntimeError("Stretched opposite-layer Path does not cover the moved Via")
    return {
        "layer": connection_layer_name(layer_index),
        "endpoint_index": point_index,
        "old_position_dbu": [point.x, point.y],
        "new_position_dbu": [
            moved_coordinate if axis == "X" else point.x,
            point.y if axis == "X" else moved_coordinate,
        ],
    }


def connection_layer_name(layer_index):
    # Layer indices are layout-internal; the actual GDS layer is recorded by
    # the caller as well. Keep this helper string-only for audit readability.
    return str(layer_index)


def attached_labels(top, layout, route_layer, old_coordinate, first_along, second_along, half_width, axis="X"):
    """Find top-level pin labels attached to the movable interior of a route.

    Labels exactly at a segment endpoint are excluded because the endpoint is a
    fixed electrical anchor. Only the known CNPDK metal-label pairs are used;
    arbitrary text on drawing or annotation layers is never moved.
    """
    label_layers = {34: (34, 10), 36: (36, 10), 42: (42, 10)}
    label_info = label_layers.get(route_layer)
    if label_info is None:
        return []

    label_index = layout.layer(pya.LayerInfo(label_info[0], label_info[1]))
    low, high = sorted((first_along, second_along))
    result = []
    for label_shape in top.shapes(label_index).each():
        if not label_shape.is_text():
            continue
        # Text.position is a method (not a Python property) in KLayout 0.30.9.
        position = label_shape.text.position()
        across = position.x if axis == "X" else position.y
        along = position.y if axis == "X" else position.x
        if abs(across - old_coordinate) <= half_width and low < along < high:
            result.append((label_index, label_shape))
    return result


def marker_box_dbu(proposal, dbu):
    xs = proposal.get("marker_edges_um", [0.0, 0.0])
    ys = proposal.get("marker_span_um", [0.0, 0.0])
    return pya.Box(
        int(round(min(xs) / dbu)), int(round(min(ys) / dbu)),
        int(round(max(xs) / dbu)), int(round(max(ys) / dbu)),
    )


def box_distance(first, second):
    dx = max(first.left - second.right, second.left - first.right, 0)
    dy = max(first.bottom - second.top, second.bottom - first.top, 0)
    return dx + dy


def nearest_top_shape(top, layer_index, marker_box, accepted_kinds):
    matches = []
    for shape in top.shapes(layer_index).each():
        kind = "path" if shape.is_path() else "box" if shape.is_box() else "polygon" if shape.is_polygon() else "other"
        if kind in accepted_kinds:
            matches.append((box_distance(shape.bbox(), marker_box), shape))
    if not matches:
        raise RuntimeError("No editable top-level shape found near the marker")
    matches.sort(key=lambda item: item[0])
    return matches[0][1]


def replace_with_box(top, layer_index, shape, box):
    top.shapes(layer_index).insert(box)
    shape.delete()


def apply_local_rule(input_path, output_path, result_path, proposal):
    """Execute one local width/Via/enclosure edit in the top cell only.

    These edits never descend into PCells. DRC reduction and LVS equivalence
    remain mandatory transaction gates in the external controller.
    """
    layout = pya.Layout()
    layout.read(input_path)
    top = layout.top_cell()
    if top is None:
        raise RuntimeError("GDS has no top cell")
    fixed_before = fixed_object_signature(top, layout)
    dbu = layout.dbu
    action = proposal.get("action")
    layer = int(proposal["layer"])
    datatype = int(proposal.get("datatype", 0))
    layer_index = layout.layer(pya.LayerInfo(layer, datatype))
    marker_box = marker_box_dbu(proposal, dbu)
    margin = max(0, int(round(float(proposal.get("delta_um", 0.0)) / dbu)))
    details = {"action": action, "layer": [layer, datatype]}

    if action == "INCREASE_PATH_WIDTH":
        minimum_by_layer = {34: 0.23, 36: 0.28, 42: 0.28}
        minimum_dbu = int(round(minimum_by_layer[layer] / dbu))
        width_matches = []
        for candidate in top.shapes(layer_index).each():
            if not candidate.is_path() or candidate.path.width >= minimum_dbu:
                continue
            width_matches.append(
                (box_distance(candidate.bbox(), marker_box), candidate)
            )
        if not width_matches:
            raise RuntimeError(
                "No top-level sub-minimum-width Path found at the width marker"
            )
        width_matches.sort(key=lambda item: item[0])
        shape = width_matches[0][1]
        path = shape.path
        original_points = path_points(path)
        new_width = path.width + margin
        rebuilt_endpoints = rebuild_width_endpoints(
            top, layer_index, shape, original_points, path.width, new_width
        )
        replacement = pya.Path(
            original_points, new_width, path.bgn_ext, path.end_ext, path.round
        )
        top.shapes(layer_index).insert(replacement)
        shape.delete()
        details.update({
            "old_width_dbu": path.width,
            "new_width_dbu": new_width,
            "rebuilt_width_endpoints": rebuilt_endpoints,
            "junction_rebuild_complete": True,
            "modified_shape_count": 1 + len(rebuilt_endpoints),
        })

    elif action == "INCREASE_VIA_SIZE":
        minimum_cut = int(round(0.26 / dbu))
        via_matches = []
        for candidate in top.shapes(layer_index).each():
            if not (candidate.is_box() or candidate.is_polygon()):
                continue
            candidate_box = candidate.bbox()
            if min(candidate_box.width(), candidate_box.height()) >= minimum_cut:
                continue
            via_matches.append(
                (box_distance(candidate_box, marker_box), candidate)
            )
        if not via_matches:
            raise RuntimeError(
                "No top-level sub-minimum-size Via found at the size marker"
            )
        via_matches.sort(key=lambda item: item[0])
        shape = via_matches[0][1]
        old = shape.bbox()
        minimum = min(old.width(), old.height()) + margin
        target_w = max(old.width(), minimum)
        target_h = max(old.height(), minimum)
        cx, cy = (old.left + old.right) // 2, (old.bottom + old.top) // 2
        new_box = pya.Box(cx - target_w // 2, cy - target_h // 2, cx + (target_w + 1) // 2, cy + (target_h + 1) // 2)
        replace_with_box(top, layer_index, shape, new_box)
        # A cut-size repair is one atomic stack transaction. Expand both
        # connected landing metals locally so the larger cut cannot create new
        # enclosure errors. Device/PCell child cells remain untouched.
        metal_layers = (34, 36) if layer == 35 else (36, 42)
        enclosure = int(round(0.06 / dbu))
        landing_patches = []
        for metal_layer in metal_layers:
            metal_index = layout.layer(pya.LayerInfo(metal_layer, 0))
            touching = [
                candidate
                for candidate in top.shapes(metal_index).each()
                if (candidate.is_path() or candidate.is_box() or candidate.is_polygon())
                and boxes_touch(candidate.bbox(), old)
            ]
            if not touching:
                raise RuntimeError(
                    "Via size repair has no top-level landing on Metal{}".format(
                        {34: 1, 36: 2, 42: 3}[metal_layer]
                    )
                )
            patch = pya.Box(
                new_box.left - enclosure,
                new_box.bottom - enclosure,
                new_box.right + enclosure,
                new_box.top + enclosure,
            )
            top.shapes(metal_index).insert(patch)
            landing_patches.append(
                {"metal_layer": metal_layer, "patch_box": str(patch)}
            )
        details.update({
            "old_box": str(old),
            "new_box": str(new_box),
            "landing_patches": landing_patches,
            "modified_shape_count": 3,
        })

    elif action in ("MOVE_VIA_X_WITHIN_LANDING", "MOVE_VIA_Y_WITHIN_LANDING"):
        axis = "X" if "_X_" in action else "Y"
        delta = int(round(float(proposal["delta_um"]) / dbu))
        target_edge = int(round(float(proposal["target_edge_um"]) / dbu))
        via_matches = []
        for candidate in top.shapes(layer_index).each():
            if not (candidate.is_box() or candidate.is_polygon()):
                continue
            candidate_box = candidate.bbox()
            candidate_edges = (
                (candidate_box.left, candidate_box.right)
                if axis == "X" else (candidate_box.bottom, candidate_box.top)
            )
            via_matches.append(
                (min(abs(edge - target_edge) for edge in candidate_edges), candidate)
            )
        if not via_matches:
            raise RuntimeError("No editable top-level Via found near spacing marker")
        via_matches.sort(key=lambda item: item[0])
        shape = via_matches[0][1]
        old = shape.bbox()
        dx, dy = (delta, 0) if axis == "X" else (0, delta)
        new_box = old.moved(dx, dy)
        replace_with_box(top, layer_index, shape, new_box)
        details.update({"axis": axis, "delta_dbu": delta, "old_box": str(old), "new_box": str(new_box)})

    elif action == "ADD_METAL_VIA_ENCLOSURE":
        via_layer = 35 if "VIA1" in str(proposal.get("reason", "")) else 38
        via_index = layout.layer(pya.LayerInfo(via_layer, 0))
        via_shape = nearest_top_shape(top, via_index, marker_box, {"box", "polygon"})
        via_box = via_shape.bbox()
        enclosure = int(round(0.06 / dbu)) + margin
        patch = pya.Box(
            via_box.left - enclosure, via_box.bottom - enclosure,
            via_box.right + enclosure, via_box.top + enclosure,
        )
        top.shapes(layer_index).insert(patch)
        details.update({"via_layer": via_layer, "via_box": str(via_box), "metal_patch": str(patch)})
    else:
        raise RuntimeError("Unsupported action: {}".format(action))

    details.update(assert_fixed_objects_unchanged(fixed_before, top, layout))
    layout.write(output_path)
    details.update({
        "status": "PASS",
        "top_cell": top.name,
        "dbu": dbu,
        "modified_shape_count": details.get("modified_shape_count", 1),
        "top_cell_only": True,
        "child_cells_unchanged": True,
        "destructive_edit": False,
    })
    write_json(result_path, details)


def main():
    input_path = required_global("input_gds")
    output_path = required_global("output_gds")
    proposal_path = required_global("proposal_json")
    result_path = required_global("result_json")
    proposal = read_json(proposal_path)

    action = proposal.get("action")
    route_actions = {
        "MOVE_VERTICAL_ROUTE_WITH_JUNCTIONS": "X",
        "MOVE_HORIZONTAL_ROUTE_WITH_JUNCTIONS": "Y",
    }
    if action not in route_actions:
        return apply_local_rule(input_path, output_path, result_path, proposal)
    axis = route_actions[action]

    layout = pya.Layout()
    layout.read(input_path)
    top = layout.top_cell()
    if top is None:
        raise RuntimeError("GDS has no top cell")
    fixed_before = fixed_object_signature(top, layout)

    dbu = layout.dbu
    layer = int(proposal["layer"])
    datatype = int(proposal.get("datatype", 0))
    layer_index = layout.layer(pya.LayerInfo(layer, datatype))
    target_edge = int(round(float(proposal["target_edge_um"]) / dbu))
    delta = int(round(float(proposal["delta_um"]) / dbu))
    span = proposal["marker_span_um"]
    span_low = int(round(float(span[0]) / dbu))
    span_high = int(round(float(span[1]) / dbu))

    # Locate the top-level Path edge that generated the marker. Device/PCell
    # child cells are deliberately not traversed.
    matches = []
    for shape in top.shapes(layer_index).each():
        if not shape.is_path():
            continue
        path = shape.path
        points = path_points(path)
        half_width = path.width // 2
        for index in range(len(points) - 1):
            first, second = points[index], points[index + 1]
            is_target_orientation = (
                first.x == second.x if axis == "X" else first.y == second.y
            )
            if not is_target_orientation:
                continue
            center = first.x if axis == "X" else first.y
            edge_low = center - half_width
            edge_high = center + half_width
            edge_distance = min(abs(edge_low - target_edge), abs(edge_high - target_edge))
            first_along = first.y if axis == "X" else first.x
            second_along = second.y if axis == "X" else second.x
            overlap = overlap_length(first_along, second_along, span_low, span_high)
            if overlap <= 0:
                continue
            # Prefer an exact marker edge; tolerate a few DBU of rounding.
            matches.append((edge_distance, -overlap, shape, path, points, index))

    if not matches:
        raise RuntimeError(
            "No matching movable top-level Manhattan Path overlaps the DRC marker; "
            "the selected edge may belong to an anchored device/contact instance"
        )
    matches.sort(key=lambda item: (item[0], item[1]))
    edge_distance, _negative_overlap, shape, old_path, points, index = matches[0]
    tolerance_dbu = max(3, int(round(0.005 / dbu)))
    if edge_distance > tolerance_dbu:
        raise RuntimeError(
            "Nearest Path edge is {} DBU from marker, tolerance is {} DBU".format(
                edge_distance, tolerance_dbu
            )
        )

    old_coordinate = points[index].x if axis == "X" else points[index].y
    new_coordinate = old_coordinate + delta
    half_width = old_path.width // 2
    labels_to_move = attached_labels(
        top,
        layout,
        layer,
        old_coordinate,
        points[index].y if axis == "X" else points[index].x,
        points[index + 1].y if axis == "X" else points[index + 1].x,
        half_width,
        axis,
    )
    segment_endpoints = (
        (index, points[index]),
        (index + 1, points[index + 1]),
    )
    via_connections = directly_attached_vias(
        top, layout, layer, segment_endpoints, half_width
    )
    same_layer_connections = {}
    for endpoint_index, endpoint in segment_endpoints:
        same_layer_connections[endpoint_index] = directly_connected_same_layer_paths(
            top, layer_index, shape, endpoint, half_width
        )
    connections_by_endpoint = {}
    for connection in via_connections:
        connections_by_endpoint.setdefault(connection["endpoint_index"], []).append(
            connection
        )

    # A whole-Path endpoint cannot be relocated safely unless its direct
    # cross-layer junction is known and can follow it. Internal vertices are
    # already handled by stretching the existing neighboring Path segment.
    if (
        index == 0
        and not connections_by_endpoint.get(index)
        and not same_layer_connections.get(index)
    ):
        raise RuntimeError(
            "Movable Path start has no directly attached Via or same-layer endpoint junction"
        )
    if (
        index + 1 == len(points) - 1
        and not connections_by_endpoint.get(index + 1)
        and not same_layer_connections.get(index + 1)
    ):
        raise RuntimeError(
            "Movable Path end has no directly attached Via or same-layer endpoint junction"
        )

    for connection in via_connections:
        connection["opposite_paths"] = connected_opposite_paths(
            top, layout, connection
        )
        if not connection["opposite_paths"]:
            raise RuntimeError(
                "Attached Via has no top-level opposite-metal Path; moving it is unsafe"
            )

    new_points = shifted_points(points, index, new_coordinate, axis)
    new_path = pya.Path(
        new_points,
        old_path.width,
        old_path.bgn_ext,
        old_path.end_ext,
        old_path.round,
    )
    top.shapes(layer_index).insert(new_path)
    shape.delete()

    moved_vias = []
    adjusted_opposite_paths = []
    adjusted_same_layer_paths = []
    for connection in via_connections:
        old_route_box = connection["route_box"]
        old_via_box = connection["via_box"]
        old_opposite_box = connection["opposite_box"]
        old_instance = connection["instance"]
        cell_name = old_instance.cell.name
        moved_instance = top.transform(
            old_instance, pya.Trans(delta, 0) if axis == "X" else pya.Trans(0, delta)
        )
        route_index = layout.layer(pya.LayerInfo(layer, 0))
        opposite_index = layout.layer(
            pya.LayerInfo(connection["opposite_layer"], 0)
        )
        new_route_box = moved_instance.bbox(route_index)
        new_via_box = moved_instance.bbox(
            layout.layer(pya.LayerInfo(connection["via_layer"], 0))
        )
        new_opposite_box = moved_instance.bbox(opposite_index)
        moved_endpoint = new_points[connection["endpoint_index"]]
        if not boxes_touch(
            new_route_box, endpoint_box(moved_endpoint, half_width)
        ):
            raise RuntimeError("Moved Via no longer covers the moved route endpoint")

        path_adjusted = False
        for opposite_layer_index, opposite_shape in connection["opposite_paths"]:
            adjustment = stretch_connected_endpoint(
                opposite_layer_index,
                top,
                opposite_shape,
                old_opposite_box,
                new_opposite_box,
                delta,
                axis,
            )
            if adjustment is not None:
                adjustment["gds_layer"] = connection["opposite_layer"]
                adjusted_opposite_paths.append(adjustment)
                path_adjusted = True

        moved_vias.append(
            {
                "cell": cell_name,
                "via_layer": connection["via_layer"],
                "opposite_metal_layer": connection["opposite_layer"],
                "endpoint_index": connection["endpoint_index"],
                "old_center_dbu": [
                    (old_via_box.left + old_via_box.right) // 2,
                    (old_via_box.bottom + old_via_box.top) // 2,
                ],
                "new_center_dbu": [
                    (new_via_box.left + new_via_box.right) // 2,
                    (new_via_box.bottom + new_via_box.top) // 2,
                ],
                "opposite_path_adjusted": path_adjusted,
                "internal_metal_enclosure_preserved": True,
            }
        )

    # Keep same-layer orthogonal corners electrically and geometrically whole.
    # Only the directly connected endpoint moves; the remote endpoint and point
    # count remain unchanged, so no compensation stub is created.
    for endpoint_index, connected_paths in same_layer_connections.items():
        if not connected_paths:
            continue
        old_endpoint = points[endpoint_index]
        new_endpoint = new_points[endpoint_index]
        for connected_shape in connected_paths:
            connected_half_width = connected_shape.path.width // 2
            junction_half_width = max(half_width, connected_half_width)
            connected_points = path_points(connected_shape.path)
            endpoint_candidates = []
            old_junction = endpoint_box(old_endpoint, junction_half_width)
            for connected_endpoint_index in (0, len(connected_points) - 1):
                connected_endpoint = connected_points[connected_endpoint_index]
                if (
                    old_junction.left <= connected_endpoint.x <= old_junction.right
                    and old_junction.bottom <= connected_endpoint.y <= old_junction.top
                ):
                    endpoint_candidates.append(connected_endpoint)
            if len(endpoint_candidates) != 1:
                raise RuntimeError(
                    "Same-layer corner endpoint became ambiguous during alignment"
                )
            connected_endpoint = endpoint_candidates[0]
            # Preserve the original anchor relationship.  A branch ending on
            # the lower/upper/left/right edge must follow that edge; forcing
            # every branch to the centerline creates a real protrusion after
            # movement, especially when the two Path widths differ.
            anchor_offset = (
                connected_endpoint.x - old_endpoint.x
                if axis == "X"
                else connected_endpoint.y - old_endpoint.y
            )
            desired_coordinate = (
                new_endpoint.x + anchor_offset
                if axis == "X"
                else new_endpoint.y + anchor_offset
            )
            corner_delta = (
                desired_coordinate - connected_endpoint.x
                if axis == "X" else desired_coordinate - connected_endpoint.y
            )
            adjustment = stretch_connected_endpoint(
                layer_index,
                top,
                connected_shape,
                old_junction,
                endpoint_box(new_endpoint, junction_half_width),
                corner_delta,
                axis,
            )
            if adjustment is None:
                raise RuntimeError(
                    "Same-layer corner remained at the old junction after route move"
                )
            adjustment["gds_layer"] = layer
            adjustment["junction_endpoint_index"] = endpoint_index
            adjustment["anchor_offset_dbu"] = anchor_offset
            adjustment["anchor_preserved"] = True
            adjustment["exact_centerline_alignment"] = anchor_offset == 0
            adjusted_same_layer_paths.append(adjustment)

    moved_labels = []
    for label_index, label_shape in labels_to_move:
        old_text = label_shape.text
        old_position = old_text.position()
        dx, dy = (delta, 0) if axis == "X" else (0, delta)
        top.shapes(label_index).insert(old_text.moved(dx, dy))
        moved_labels.append(
            {
                "text": old_text.string,
                "old_position_dbu": [old_position.x, old_position.y],
                "new_position_dbu": [old_position.x + dx, old_position.y + dy],
            }
        )
        label_shape.delete()

    fixed_audit = assert_fixed_objects_unchanged(fixed_before, top, layout)
    layout.write(output_path)
    write_json(
        result_path,
        {
            "status": "PASS",
            "top_cell": top.name,
            "layer": [layer, datatype],
            "segment_index": index,
            "move_axis": axis,
            "old_coordinate_dbu": old_coordinate,
            "new_coordinate_dbu": new_coordinate,
            "delta_dbu": delta,
            "dbu": dbu,
            "modified_shape_count": (
                1
                + len(moved_labels)
                + len(moved_vias)
                + len(adjusted_opposite_paths)
                + len(adjusted_same_layer_paths)
            ),
            "moved_labels": moved_labels,
            "moved_vias": moved_vias,
            "adjusted_opposite_paths": adjusted_opposite_paths,
            "adjusted_same_layer_paths": adjusted_same_layer_paths,
            "junctions_relocated": (
                len(moved_vias) > 0 or len(adjusted_same_layer_paths) > 0
            ),
            "same_layer_corners_relocated": len(adjusted_same_layer_paths) > 0,
            "original_path_point_count": len(points),
            "new_path_point_count": len(new_points),
            "no_unplanned_stubs": len(points) == len(new_points),
            "remote_endpoints_preserved": True,
            **fixed_audit,
        },
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        result = globals().get("result_json")
        if result:
            write_json(
                str(result),
                {
                    "status": "ERROR",
                    "error": str(error),
                    "traceback": traceback.format_exc(),
                },
            )
        raise
