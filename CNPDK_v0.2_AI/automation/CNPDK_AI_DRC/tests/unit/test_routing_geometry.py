import unittest

from cnpdk_ai_drc.routing_geometry import (
    GeometryQualityGate,
    JunctionClassifier,
    JunctionKind,
    JunctionObservation,
    JunctionRebuilder,
    RoutingGraph,
    RoutingNode,
)


class RoutingGeometryTest(unittest.TestCase):
    def test_junction_classifier_is_conservative(self):
        self.assertEqual(JunctionClassifier.classify(JunctionObservation(1, 1)), JunctionKind.CORNER)
        self.assertEqual(JunctionClassifier.classify(JunctionObservation(2, 1)), JunctionKind.T_BRANCH)
        self.assertEqual(JunctionClassifier.classify(JunctionObservation(2, 2)), JunctionKind.CROSS)
        self.assertEqual(JunctionClassifier.classify(JunctionObservation(1, 1, via_count=1)), JunctionKind.VIA)
        self.assertEqual(JunctionClassifier.classify(JunctionObservation(1, 1, unique_endpoints=False)), JunctionKind.AMBIGUOUS)
        graph = RoutingGraph([RoutingNode("J1", JunctionObservation(1, 1))])
        self.assertEqual(graph.kinds()["J1"], JunctionKind.CORNER)
        self.assertTrue(JunctionRebuilder.supports(JunctionKind.CORNER))
        self.assertFalse(JunctionRebuilder.supports(JunctionKind.T_BRANCH))

    def test_geometry_gate_requires_all_three_metal_layers(self):
        accepted = GeometryQualityGate.evaluate({
            "status": "PASS",
            "before_shape_count": 12,
            "after_shape_count": 7,
            "merged_layer_count": 3,
        })
        self.assertTrue(accepted.passed)
        rejected = GeometryQualityGate.evaluate({
            "status": "PASS",
            "before_shape_count": 12,
            "after_shape_count": 7,
            "merged_layer_count": 2,
        })
        self.assertFalse(rejected.passed)


if __name__ == "__main__":
    unittest.main()
