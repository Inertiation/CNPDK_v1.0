"""KLayout report database (.lyrdb) parser."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .models import DRCMarker, Edge, Point


EDGE_PAIR = re.compile(
    r"edge-pair:\s*"
    r"\(([-+0-9.eE]+),([-+0-9.eE]+);([-+0-9.eE]+),([-+0-9.eE]+)\)"
    r"(?:\||/)"
    r"\(([-+0-9.eE]+),([-+0-9.eE]+);([-+0-9.eE]+),([-+0-9.eE]+)\)"
)


def _clean(value: str | None) -> str:
    return (value or "").strip().strip("'")


def _edge_pair(text: str) -> tuple[Edge, Edge]:
    match = EDGE_PAIR.search(text)
    if match is None:
        raise ValueError(f"Unsupported marker geometry: {text}")
    values = [float(item) for item in match.groups()]
    return (
        Edge(Point(values[0], values[1]), Point(values[2], values[3])),
        Edge(Point(values[4], values[5]), Point(values[6], values[7])),
    )


def parse_lyrdb(path: str | Path) -> list[DRCMarker]:
    report = Path(path)
    root = ET.parse(report).getroot()
    descriptions: dict[str, str] = {}
    for category in root.findall("./categories/category"):
        name = _clean(category.findtext("name"))
        descriptions[name] = _clean(category.findtext("description"))

    markers: list[DRCMarker] = []
    for item in root.findall("./items/item"):
        category = _clean(item.findtext("category"))
        cell = _clean(item.findtext("cell"))
        values = item.findall("./values/value")
        geometry = next(
            (_clean(value.text) for value in values if "edge-pair:" in _clean(value.text)),
            "",
        )
        if not geometry:
            continue
        first, second = _edge_pair(geometry)
        markers.append(
            DRCMarker(
                category=category,
                cell=cell,
                first=first,
                second=second,
                description=descriptions.get(category, ""),
            )
        )
    return markers


def count_markers(path: str | Path) -> int:
    root = ET.parse(Path(path)).getroot()
    return len(root.findall("./items/item"))


def marker_categories(path: str | Path) -> list[tuple[str, str]]:
    """Read every marker category, including box/polygon markers without edge pairs."""
    root = ET.parse(Path(path)).getroot()
    descriptions: dict[str, str] = {}
    for category in root.findall("./categories/category"):
        name = _clean(category.findtext("name"))
        descriptions[name] = _clean(category.findtext("description"))
    return [
        (name, descriptions.get(name, ""))
        for item in root.findall("./items/item")
        if (name := _clean(item.findtext("category")))
    ]
