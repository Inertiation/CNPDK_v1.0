from __future__ import annotations

import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.controller import RepairController
from cnpdk_ai_drc.routing_geometry import GeometryQualityResult


def report_xml(marker_count: int) -> str:
    items = "".join("<item/>" for _ in range(marker_count))
    return f"<?xml version='1.0'?><report-database><items>{items}</items></report-database>"


class FinalizationTest(unittest.TestCase):
    def _files(self, root: Path, markers: int):
        gds = root / "input.gds"
        drc = root / "DRC.lyrdb"
        lvs = root / "TOP_LVS.lvsdb"
        gds.write_bytes(b"GDS")
        drc.write_text(report_xml(markers), encoding="utf-8")
        lvs.write_text("LVS", encoding="utf-8")
        return gds, drc, lvs

    def test_failed_run_never_creates_repaired_gds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gds, drc, lvs = self._files(root, 3)
            controller = RepairController.__new__(RepairController)
            controller._finalize(
                root,
                gds,
                drc,
                lvs,
                {"status": "STOPPED_STAGNATION", "iterations": [], "input_sha256": "x"},
            )
            self.assertFalse((root / "final" / "repaired.gds").exists())
            self.assertTrue((root / "best_effort" / "last_verified.gds").exists())

    def test_pass_creates_repaired_gds_only_with_zero_markers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gds, drc, lvs = self._files(root, 0)
            baseline = root / "baseline"
            baseline.mkdir()
            reference = baseline / "input_reference.cir"
            reference.write_text("* reference", encoding="utf-8")
            controller = RepairController.__new__(RepairController)
            controller.config = SimpleNamespace(
                tools=SimpleNamespace(klayout=Path("klayout"), drc_deck=Path("drc"), lvs_deck=Path("lvs")),
                repair=SimpleNamespace(process_timeout_seconds=60),
            )
            controller.geometry_worker = Path("finalize_geometry.py")

            def fake_canonicalize(_klayout, _script, _input, output, directory, _timeout):
                directory.mkdir(exist_ok=True)
                output.write_bytes(b"CANONICAL")
                return GeometryQualityResult(True, "ok", 2, 1, 3), {"status": "PASS", "before_shape_count": 2, "after_shape_count": 1, "merged_layer_count": 3}

            canonical_drc = root / "geometry_finalize" / "DRC.lyrdb"
            canonical_lvs = root / "geometry_finalize" / "TOP_LVS.lvsdb"
            def fake_drc(*_args):
                canonical_drc.write_text(report_xml(0), encoding="utf-8")
                return 0, canonical_drc, None

            def fake_lvs(*_args):
                canonical_lvs.write_text("LVS", encoding="utf-8")
                return "PASS", canonical_lvs, None

            with patch("cnpdk_ai_drc.controller.canonicalize_geometry", side_effect=fake_canonicalize), patch(
                "cnpdk_ai_drc.controller.run_drc",
                side_effect=fake_drc,
            ), patch(
                "cnpdk_ai_drc.controller.run_lvs",
                side_effect=fake_lvs,
            ):
                controller._finalize(
                    root,
                    gds,
                    drc,
                    lvs,
                    {"status": "PASS", "iterations": [], "input_sha256": "x"},
                )
            self.assertTrue((root / "final" / "repaired.gds").exists())


if __name__ == "__main__":
    unittest.main()
