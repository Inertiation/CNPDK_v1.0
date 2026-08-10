from __future__ import annotations

import struct
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GDS = (
    ROOT
    / "tests"
    / "AIDRC_001_M2_MIN_SPACE"
    / "input"
    / "LVS_test_AIDRC.gds"
)


def top_m2_vertical_edges(path: Path) -> set[int]:
    """Small independent GDS reader used only to validate the fixture."""
    data = path.read_bytes()
    offset = 0
    cell = ""
    element = None
    edges: set[int] = set()
    while offset < len(data):
        length, record, _dtype = struct.unpack(">HBB", data[offset : offset + 4])
        payload = data[offset + 4 : offset + length]
        if record == 6:  # STRNAME
            cell = payload.rstrip(b"\0").decode("ascii")
        elif record == 9:  # PATH
            element = {"cell": cell}
        elif element is not None:
            if record == 13:
                element["layer"] = struct.unpack(">h", payload)[0]
            elif record == 15:
                element["width"] = struct.unpack(">i", payload)[0]
            elif record == 16:
                values = struct.unpack(">" + "i" * (len(payload) // 4), payload)
                element["points"] = list(zip(values[::2], values[1::2]))
            elif record == 17:
                if element.get("cell") == "TOP" and element.get("layer") == 36:
                    width = element.get("width", 0)
                    points = element.get("points", [])
                    for first, second in zip(points, points[1:]):
                        if first[0] == second[0]:
                            edges.add(first[0] - width // 2)
                            edges.add(first[0] + width // 2)
                element = None
        offset += length
    return edges


def top_labels(path: Path) -> set[tuple[int, int, str, int, int]]:
    """Return (layer, texttype, text, x, y) for top-cell GDS labels."""
    data = path.read_bytes()
    offset = 0
    cell = ""
    element = None
    labels: set[tuple[int, int, str, int, int]] = set()
    while offset < len(data):
        length, record, _dtype = struct.unpack(">HBB", data[offset : offset + 4])
        payload = data[offset + 4 : offset + length]
        if record == 6:  # STRNAME
            cell = payload.rstrip(b"\0").decode("ascii")
        elif record == 12:  # TEXT
            element = {"cell": cell}
        elif element is not None:
            if record == 13:
                element["layer"] = struct.unpack(">h", payload)[0]
            elif record == 22:  # TEXTTYPE
                element["texttype"] = struct.unpack(">h", payload)[0]
            elif record == 16:
                element["x"], element["y"] = struct.unpack(">ii", payload[:8])
            elif record == 25:  # STRING
                element["text"] = payload.rstrip(b"\0").decode("ascii")
            elif record == 17:
                if element.get("cell") == "TOP":
                    labels.add(
                        (
                            element.get("layer", -1),
                            element.get("texttype", -1),
                            element.get("text", ""),
                            element.get("x", 0),
                            element.get("y", 0),
                        )
                    )
                element = None
        offset += length
    return labels


def top_via2_instance_centers(path: Path) -> set[tuple[int, int]]:
    """Resolve top SREFs whose child cell contains M2/Via2/M3 shapes."""
    data = path.read_bytes()
    offset = 0
    cell = ""
    element = None
    cell_layers: dict[str, set[int]] = {}
    top_refs: list[tuple[str, int, int]] = []
    while offset < len(data):
        length, record, _dtype = struct.unpack(">HBB", data[offset : offset + 4])
        payload = data[offset + 4 : offset + length]
        if record == 6:
            cell = payload.rstrip(b"\0").decode("ascii")
        elif record in (8, 9, 10, 12, 45):
            element = {"cell": cell, "record": record}
        elif element is not None:
            if record == 13:
                element["layer"] = struct.unpack(">h", payload)[0]
            elif record == 18:
                element["sname"] = payload.rstrip(b"\0").decode("ascii")
            elif record == 16:
                values = struct.unpack(">" + "i" * (len(payload) // 4), payload)
                element["xy"] = list(zip(values[::2], values[1::2]))
            elif record == 17:
                if "layer" in element:
                    cell_layers.setdefault(element["cell"], set()).add(element["layer"])
                if element["cell"] == "TOP" and element["record"] == 10:
                    x, y = element["xy"][0]
                    top_refs.append((element["sname"], x, y))
                element = None
        offset += length
    via_cells = {
        name for name, layers in cell_layers.items() if {36, 38, 42} <= layers
    }
    return {(x, y) for name, x, y in top_refs if name in via_cells}


class FixtureGeometryTest(unittest.TestCase):
    def test_right_marker_edge_is_a_real_top_m2_path_edge(self):
        # Marker -2.622 um corresponds to -2622 DBU at dbu=0.001 um.
        self.assertIn(-2622, top_m2_vertical_edges(GDS))

    def test_in_port_label_is_attached_to_the_movable_m2_segment(self):
        # The original worker left this port behind and caused an LVS mismatch.
        self.assertIn((36, 10, "IN", -2432, -217), top_labels(GDS))

    def test_movable_m2_has_two_direct_via2_junctions(self):
        centers = top_via2_instance_centers(GDS)
        self.assertIn((-2432, -5984), centers)
        self.assertIn((-2432, 5915), centers)


if __name__ == "__main__":
    unittest.main()
