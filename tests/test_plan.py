"""Plan defaults, overrides and collision reporting."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.lineage import SpaceLineage  # noqa: E402
from aoe2_uplift.plan import DROP, KEEP, Plan  # noqa: E402


def fake_lineage(space: str, mapping: dict, inferred=(), new_length=10) -> SpaceLineage:
    return SpaceLineage(
        space=space, old_length=len(mapping), new_length=new_length,
        matches=[(old, new) for old, new in mapping.items()
                 if old not in inferred],
        old_only=[old for old in inferred],
        new_only=[],
        mapping=dict(mapping),
        inferred=set(inferred),
    )


class PlanDefaultsTest(unittest.TestCase):
    def test_default_policies(self):
        plan = Plan.blank('mod', 'base')
        self.assertEqual(plan.space('unit').policy, 'follow')
        # A data mod defines its own civilization line-up.
        self.assertEqual(plan.space('civ').policy, 'source')

    def test_process_override_wins_over_lineage(self):
        plan = Plan.blank('mod', 'base')
        plan.drop('unit', 3)
        plan.keep('unit', 4)
        plan.pin('unit', 5, 99)
        resolved = plan.resolve({'unit': fake_lineage('unit', {3: 30, 4: 40, 5: 50})})
        unit = resolved['unit']
        self.assertNotIn(3, unit.mapping)
        self.assertIn(3, unit.dropped)
        self.assertEqual(unit.mapping[4], 4)
        self.assertEqual(unit.mapping[5], 99)
        self.assertEqual(unit.pinned, {3, 4, 5})

    def test_source_policy_uses_no_lineage(self):
        plan = Plan.blank('mod', 'base')
        plan.space('graphic').policy = 'source'
        resolved = plan.resolve({'graphic': fake_lineage('graphic', {1: 7})})
        self.assertEqual(resolved['graphic'].mapping, {})

    def test_target_policy_uses_no_lineage(self):
        plan = Plan.blank('mod', 'base')
        plan.space('unit').policy = 'target'
        resolved = plan.resolve({'unit': fake_lineage('unit', {1: 7})})
        self.assertEqual(resolved['unit'].mapping, {})

    def test_collisions_are_reported(self):
        plan = Plan.blank('mod', 'base')
        plan.pin('unit', 1, 7)
        resolved = plan.resolve({'unit': fake_lineage('unit', {0: 7, 1: 8})})
        self.assertEqual(resolved['unit'].unresolved, [7])

    def test_invalid_override_is_rejected(self):
        plan = Plan.blank('mod', 'base')
        plan.space('unit').overrides[0] = 'somewhere'
        with self.assertRaises(ValueError):
            plan.validate()

    def test_json_round_trip(self):
        plan = Plan.blank('mod', 'base')
        plan.pin('unit', 12, 34)
        plan.drop('effect', 5)
        plan.keep('tech', 6)
        plan.notes = 'reviewed by hand'
        restored = Plan.from_json(plan.to_json())
        self.assertEqual(restored.space('unit').overrides, {12: 34})
        self.assertEqual(restored.space('effect').overrides, {5: DROP})
        self.assertEqual(restored.space('tech').overrides, {6: KEEP})
        self.assertEqual(restored.notes, 'reviewed by hand')
        self.assertEqual(restored.space('civ').policy, 'source')


if __name__ == '__main__':
    unittest.main(verbosity=2)
