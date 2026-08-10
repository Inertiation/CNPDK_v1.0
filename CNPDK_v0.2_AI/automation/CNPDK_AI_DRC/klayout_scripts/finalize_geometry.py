# -*- coding: utf-8 -*-
"""Canonicalize top-cell routing metal after all repair transactions.

Only top-level M1/M2/M3 drawing geometry is merged.  Labels, Via/Contact cuts,
instances and every child cell remain untouched.  Running this only at final
sign-off avoids losing editable Path structure during iterative repair.
"""

from __future__ import print_function

import json
import traceback

import pya


def required(name):
    value = globals().get(name)
    if value is None or str(value).strip() == "":
        raise RuntimeError("Missing -rd parameter: {}".format(name))
    return str(value)


def write_json(path, payload):
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)


def shape_polygon(shape):
    if shape.is_path():
        return shape.path.polygon()
    if shape.is_box():
        return pya.Polygon(shape.box)
    if shape.is_polygon():
        return shape.polygon
    return None


def main():
    source = required("input_gds")
    target = required("output_gds")
    report = required("result_json")
    layout = pya.Layout()
    layout.read(source)
    top = layout.top_cell()
    if top is None:
        raise RuntimeError("GDS has no top cell")

    before = 0
    after = 0
    layer_reports = []
    for gds_layer in (34, 36, 42):
        layer_index = layout.layer(pya.LayerInfo(gds_layer, 0))
        editable = []
        region = pya.Region()
        for shape in top.shapes(layer_index).each():
            polygon = shape_polygon(shape)
            if polygon is None:
                continue
            editable.append(shape)
            region.insert(polygon)
        before += len(editable)
        region.merge()
        polygons = list(region.each())
        # Delete only after the Region owns copies of all source polygons.
        for shape in editable:
            shape.delete()
        for polygon in polygons:
            top.shapes(layer_index).insert(polygon)
        after += len(polygons)
        layer_reports.append({
            "layer": gds_layer,
            "before_shape_count": len(editable),
            "after_shape_count": len(polygons),
        })

    layout.write(target)
    write_json(report, {
        "status": "PASS",
        "top_cell": top.name,
        "before_shape_count": before,
        "after_shape_count": after,
        "merged_layer_count": 3,
        "layers": layer_reports,
        "labels_unchanged": True,
        "vias_contacts_unchanged": True,
        "instances_unchanged": True,
        "child_cells_unchanged": True,
    })


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        result = globals().get("result_json")
        if result:
            write_json(str(result), {
                "status": "ERROR",
                "error": str(error),
                "traceback": traceback.format_exc(),
            })
        raise
