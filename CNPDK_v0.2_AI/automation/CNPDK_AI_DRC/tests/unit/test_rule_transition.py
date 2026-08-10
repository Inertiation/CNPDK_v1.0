from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_drc.controller import _is_bounded_rule_transition


class RuleTransitionTest(unittest.TestCase):
    def test_width_can_temporarily_become_spacing(self):
        self.assertTrue(
            _is_bounded_rule_transition(
                rule_action="MIN_WIDTH",
                before_category_count=5,
                after_category_count=4,
                before_total=20,
                after_total=22,
                enabled=True,
                budget=50,
            )
        )

    def test_spacing_cannot_use_transition_gate(self):
        self.assertFalse(
            _is_bounded_rule_transition(
                rule_action="MIN_SPACE",
                before_category_count=5,
                after_category_count=4,
                before_total=20,
                after_total=22,
                enabled=True,
                budget=50,
            )
        )

    def test_transition_must_reduce_original_category_and_stay_in_budget(self):
        common = dict(
            rule_action="VIA_SIZE",
            before_category_count=5,
            before_total=20,
            enabled=True,
            budget=3,
        )
        self.assertFalse(
            _is_bounded_rule_transition(
                after_category_count=5, after_total=21, **common
            )
        )
        self.assertFalse(
            _is_bounded_rule_transition(
                after_category_count=4, after_total=24, **common
            )
        )


if __name__ == "__main__":
    unittest.main()
