"""Space rules that exist because getting them wrong desyncs a written file."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import spaces  # noqa: E402


class SpaceShapeTest(unittest.TestCase):
    def test_only_pointer_backed_spaces_may_hold_empty_slots(self):
        empty_ok = {name for name, space in spaces.SPACES.items()
                    if space.allows_empty}
        self.assertEqual(empty_ok, {'unit', 'graphic'})

    def test_terrain_restrictions_may_not_be_mixed(self):
        """`terrains_used` is read from the first entry and covers them all.

        Mixing a mod entry (118 terrains) into a patch array (200 terrains)
        desyncs every byte after it, so unmapped entries must not be kept.
        """
        self.assertFalse(spaces.get('terrain_restriction').allows_mixed)

    def test_unit_commands_are_a_fixed_legacy_table(self):
        self.assertEqual(spaces.get('unit_header').fixed_length, 1701)

    def test_self_index_fields_are_declared_for_the_expected_spaces(self):
        self.assertEqual(sorted(spaces.SELF_INDEX_FIELDS),
                         ['graphic', 'sound', 'unit'])
        self.assertIn('base_id', spaces.SELF_INDEX_FIELDS['unit'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
