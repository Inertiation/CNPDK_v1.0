from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
WORKER = ROOT / "klayout_scripts" / "apply_repair.py"


class Point:
    def __init__(self, x: int, y: int):
        self.x = x
        self.y = y


class Box:
    def __init__(self, left, bottom, right, top):
        self.left = left
        self.bottom = bottom
        self.right = right
        self.top = top


class RoutePath:
    def __init__(self, points, width, bgn_ext=0, end_ext=0, round=False):
        self.points = points
        self.width = width
        self.bgn_ext = bgn_ext
        self.end_ext = end_ext
        self.round = round

    def each_point(self):
        return iter(self.points)

    def bbox(self):
        return Box(
            min(point.x for point in self.points),
            min(point.y for point in self.points) - self.width // 2,
            max(point.x for point in self.points),
            max(point.y for point in self.points) + self.width // 2,
        )


class RouteShape:
    def __init__(self, path):
        self.path = path
        self.deleted = False

    def bbox(self):
        return self.path.bbox()

    def is_path(self):
        return True

    def delete(self):
        self.deleted = True


class InsertSink:
    def __init__(self):
        self.inserted = []

    def insert(self, value):
        self.inserted.append(value)


class Text:
    def __init__(self, x: int, y: int):
        self._position = Point(x, y)

    def position(self):
        return self._position


class Shape:
    def __init__(self, x: int, y: int):
        self.text = Text(x, y)

    def is_text(self):
        return True


class Shapes:
    def __init__(self, values):
        self.values = values

    def each(self):
        return iter(self.values)


class WorkerLabelFollowTest(unittest.TestCase):
    def test_anchor_offset_is_preserved_or_remapped_to_new_edge(self):
        fake_pya = types.ModuleType("pya")
        previous = sys.modules.get("pya")
        sys.modules["pya"] = fake_pya
        try:
            spec = importlib.util.spec_from_file_location("apply_repair_anchor_test", WORKER)
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(module)
            self.assertEqual(module.remap_anchor_offset(0, 90, 125), (0, "CENTER"))
            self.assertEqual(module.remap_anchor_offset(-90, 90, 125), (-125, "NEGATIVE_EDGE"))
            self.assertEqual(module.remap_anchor_offset(90, 90, 125), (125, "POSITIVE_EDGE"))
            self.assertEqual(module.remap_anchor_offset(-40, 90, 125), (-40, "INTERIOR_OFFSET"))
        finally:
            if previous is None:
                sys.modules.pop("pya", None)
            else:
                sys.modules["pya"] = previous

    def test_same_layer_corner_endpoint_is_detected_and_can_follow(self):
        fake_pya = types.ModuleType("pya")
        fake_pya.Point = Point
        fake_pya.Box = Box
        fake_pya.Path = RoutePath
        previous = sys.modules.get("pya")
        sys.modules["pya"] = fake_pya
        try:
            spec = importlib.util.spec_from_file_location(
                "apply_repair_corner_test", WORKER
            )
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(module)
            moved = RouteShape(RoutePath([Point(100, 0), Point(100, 1000)], 200))
            connected = RouteShape(RoutePath([Point(-1000, 0), Point(100, 0)], 200))
            top = types.SimpleNamespace(shapes=lambda _index: Shapes([moved, connected]))
            found = module.directly_connected_same_layer_paths(
                top, 34, moved, Point(100, 0), 100
            )
            self.assertEqual(found, [connected])

            sink = InsertSink()
            top_for_edit = types.SimpleNamespace(shapes=lambda _index: sink)
            result = module.stretch_connected_endpoint(
                34,
                top_for_edit,
                connected,
                Box(0, -100, 200, 100),
                Box(200, -100, 400, 100),
                200,
                "X",
            )
            self.assertIsNotNone(result)
            self.assertEqual(sink.inserted[0].points[-1].x, 300)
            self.assertEqual(sink.inserted[0].points[0].x, -1000)
        finally:
            if previous is None:
                sys.modules.pop("pya", None)
            else:
                sys.modules["pya"] = previous

    def test_klayout_0309_position_method_is_called(self):
        fake_pya = types.ModuleType("pya")
        fake_pya.LayerInfo = lambda layer, datatype: (layer, datatype)
        fake_pya.Point = Point
        previous = sys.modules.get("pya")
        sys.modules["pya"] = fake_pya
        try:
            spec = importlib.util.spec_from_file_location("apply_repair_test", WORKER)
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(module)
            attached = Shape(-2432, -217)
            detached = Shape(-1000, -217)
            top = types.SimpleNamespace(
                shapes=lambda _index: Shapes([attached, detached])
            )
            layout = types.SimpleNamespace(layer=lambda info: info)
            result = module.attached_labels(
                top, layout, 36, -2432, -6174, 6105, 190
            )
            self.assertEqual([item[1] for item in result], [attached])
        finally:
            if previous is None:
                sys.modules.pop("pya", None)
            else:
                sys.modules["pya"] = previous

    def test_single_segment_move_adds_no_compensation_stub(self):
        fake_pya = types.ModuleType("pya")
        fake_pya.LayerInfo = lambda layer, datatype: (layer, datatype)
        fake_pya.Point = Point
        previous = sys.modules.get("pya")
        sys.modules["pya"] = fake_pya
        try:
            spec = importlib.util.spec_from_file_location("apply_repair_stub_test", WORKER)
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(module)
            original = [Point(-2432, -6174), Point(-2432, 6105)]
            moved = module.shifted_points(original, 0, -2234)
            self.assertEqual(len(moved), 2)
            self.assertEqual([(p.x, p.y) for p in moved], [(-2234, -6174), (-2234, 6105)])
        finally:
            if previous is None:
                sys.modules.pop("pya", None)
            else:
                sys.modules["pya"] = previous

    def test_unique_m3_endpoint_follows_via_even_when_overlap_remains(self):
        fake_pya = types.ModuleType("pya")
        fake_pya.Point = Point
        fake_pya.Path = RoutePath
        previous = sys.modules.get("pya")
        sys.modules["pya"] = fake_pya
        try:
            spec = importlib.util.spec_from_file_location("apply_repair_m3_test", WORKER)
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(module)
            route = RouteShape(
                RoutePath([Point(-2622, 5915), Point(731, 5915)], 380)
            )
            sink = InsertSink()
            top = types.SimpleNamespace(shapes=lambda _index: sink)
            old_via_m3 = Box(-2622, 5725, -2242, 6105)
            new_via_m3 = Box(-2424, 5725, -2044, 6105)
            result = module.stretch_connected_endpoint(
                42, top, route, old_via_m3, new_via_m3, 198
            )
            self.assertIsNotNone(result)
            self.assertTrue(route.deleted)
            self.assertEqual(sink.inserted[0].points[0].x, -2424)
            self.assertEqual(sink.inserted[0].points[1].x, 731)
        finally:
            if previous is None:
                sys.modules.pop("pya", None)
            else:
                sys.modules["pya"] = previous

    def test_reversed_m3_path_order_is_not_mistaken_for_crossing(self):
        fake_pya = types.ModuleType("pya")
        fake_pya.Point = Point
        fake_pya.Path = RoutePath
        previous = sys.modules.get("pya")
        sys.modules["pya"] = fake_pya
        try:
            spec = importlib.util.spec_from_file_location("apply_repair_reverse_test", WORKER)
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(module)
            # Bottom M3 in the Golden GDS is stored right-to-left. Its last
            # point is the Via endpoint and may legally move right by 198 DBU.
            route = RouteShape(
                RoutePath([Point(233, -5984), Point(-2622, -5984)], 380)
            )
            sink = InsertSink()
            top = types.SimpleNamespace(shapes=lambda _index: sink)
            old_via_m3 = Box(-2622, -6174, -2242, -5794)
            new_via_m3 = Box(-2424, -6174, -2044, -5794)
            result = module.stretch_connected_endpoint(
                42, top, route, old_via_m3, new_via_m3, 198
            )
            self.assertIsNotNone(result)
            self.assertEqual(sink.inserted[0].points[0].x, 233)
            self.assertEqual(sink.inserted[0].points[1].x, -2424)
        finally:
            if previous is None:
                sys.modules.pop("pya", None)
            else:
                sys.modules["pya"] = previous


if __name__ == "__main__":
    unittest.main()
