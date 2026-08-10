"""Routing-junction models used by the geometry-quality policy.

This module intentionally has no KLayout dependency.  Geometry execution stays
inside the batch worker, while these types make classification and gate results
unit-testable with the normal Python interpreter.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class JunctionKind(str, Enum):
    STRAIGHT = "STRAIGHT"
    CORNER = "CORNER"
    T_BRANCH = "T_BRANCH"
    CROSS = "CROSS"
    VIA = "VIA"
    AMBIGUOUS = "AMBIGUOUS"


@dataclass(frozen=True)
class JunctionObservation:
    horizontal_arms: int = 0
    vertical_arms: int = 0
    via_count: int = 0
    unique_endpoints: bool = True


class JunctionClassifier:
    """Classify a local Manhattan routing node conservatively."""

    @staticmethod
    def classify(item: JunctionObservation) -> JunctionKind:
        if item.via_count:
            return JunctionKind.VIA
        if not item.unique_endpoints:
            return JunctionKind.AMBIGUOUS
        arms = item.horizontal_arms + item.vertical_arms
        if arms >= 4:
            return JunctionKind.CROSS
        if arms == 3:
            return JunctionKind.T_BRANCH
        if item.horizontal_arms == 1 and item.vertical_arms == 1:
            return JunctionKind.CORNER
        if arms == 2:
            return JunctionKind.STRAIGHT
        return JunctionKind.AMBIGUOUS


@dataclass(frozen=True)
class RoutingNode:
    node_id: str
    observation: JunctionObservation


class RoutingGraph:
    """Small transaction-local graph; it never expands to unrelated nets."""

    def __init__(self, nodes: list[RoutingNode]):
        self.nodes = {node.node_id: node for node in nodes}

    def kinds(self) -> dict[str, JunctionKind]:
        return {
            key: JunctionClassifier.classify(node.observation)
            for key, node in self.nodes.items()
        }


class JunctionRebuilder:
    """Policy boundary for junctions that the deterministic worker may edit."""

    SUPPORTED = {JunctionKind.STRAIGHT, JunctionKind.CORNER, JunctionKind.VIA}

    @classmethod
    def supports(cls, kind: JunctionKind) -> bool:
        return kind in cls.SUPPORTED


@dataclass(frozen=True)
class GeometryQualityResult:
    passed: bool
    reason: str
    before_shape_count: int
    after_shape_count: int
    merged_layer_count: int


class GeometryQualityGate:
    """Validate the deterministic finalization report before sign-off."""

    @staticmethod
    def evaluate(payload: dict) -> GeometryQualityResult:
        required = {
            "status",
            "before_shape_count",
            "after_shape_count",
            "merged_layer_count",
        }
        missing = sorted(required - payload.keys())
        if missing:
            return GeometryQualityResult(False, f"missing fields: {missing}", 0, 0, 0)
        before = int(payload["before_shape_count"])
        after = int(payload["after_shape_count"])
        layers = int(payload["merged_layer_count"])
        passed = payload["status"] == "PASS" and before >= after and layers == 3
        reason = "top-level routing geometry canonicalized" if passed else "invalid canonicalization result"
        return GeometryQualityResult(passed, reason, before, after, layers)
