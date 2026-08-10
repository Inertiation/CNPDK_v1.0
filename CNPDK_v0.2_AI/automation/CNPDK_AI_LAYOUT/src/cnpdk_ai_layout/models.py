"""Shared immutable data models used by the controller."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Point:
    x: float
    y: float


@dataclass(frozen=True)
class Edge:
    start: Point
    end: Point

    @property
    def vertical(self) -> bool:
        return abs(self.start.x - self.end.x) < 1.0e-9

    @property
    def horizontal(self) -> bool:
        return abs(self.start.y - self.end.y) < 1.0e-9


@dataclass(frozen=True)
class DRCMarker:
    category: str
    cell: str
    first: Edge
    second: Edge
    description: str = ""

    @property
    def measured_gap_um(self) -> float:
        if self.first.vertical and self.second.vertical:
            return abs(self.first.start.x - self.second.start.x)
        if self.first.horizontal and self.second.horizontal:
            return abs(self.first.start.y - self.second.start.y)
        return 0.0


@dataclass(frozen=True)
class MarkerGroup:
    group_id: str
    category: str
    cell: str
    markers: tuple[DRCMarker, ...]
    layer: int
    datatype: int
    minimum_um: float
    target_um: float

    @property
    def measured_gap_um(self) -> float:
        return min(marker.measured_gap_um for marker in self.markers)


@dataclass(frozen=True)
class RepairProposal:
    proposal_id: str
    group_id: str
    action: str
    layer: int
    datatype: int
    target_edge_um: float
    delta_um: float
    marker_edges_um: tuple[float, float]
    marker_span_um: tuple[float, float]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProcessResult:
    command: list[str]
    returncode: int
    output: str
    duration_seconds: float


@dataclass
class CandidateResult:
    proposal: RepairProposal
    directory: str
    gds_path: str
    drc_report: str = ""
    drc_count: int | None = None
    lvs_status: str = "NOT_RUN"
    status: str = "CREATED"
    message: str = ""
    modified_shape_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["proposal"] = self.proposal.to_dict()
        return result
