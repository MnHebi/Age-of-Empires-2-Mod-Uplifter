"""RaW-owned terrain placement, and the fixed-cardinality terrain table.

`TerrainBlock.from_bytes` reads `TERRAIN_COUNT` (200) records and
`TerrainBlock.to_bytes` writes no length, so the terrain table is fixed
cardinality on the read side: appending desynchronises every field after the
block and the reader then honours a garbage length. Measured consequence of
appending three ordinary terrain records: save stayed at 4.6 s and the re-read
ran for 13+ minutes.

So a mod-added terrain *replaces* an unclaimed placeholder record, starting at
the first slot beyond the restriction-vector coverage (invariant I-12), and the
count never moves.
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import identity  # noqa: E402
from aoe2_uplift.uplift import (  # noqa: E402
    _unclaimed_placeholder, carry_raw_owned_terrains)

TERRAIN_COUNT = 200
VECTOR_LENGTH = 134


def placeholder(index: int):
    return SimpleNamespace(name='', name_2='g_grs', slp=-1,
                           overlay_mask_name='',
                           terrain_unit_id=[0] * 30, index=index)


def named(index: int, name: str):
    terrain = placeholder(index)
    terrain.name = name
    terrain.name_2 = 'o_custom'
    terrain.slp = 15002
    return terrain


def dat_with(terrains, restriction_rows=1, vector_length=VECTOR_LENGTH):
    row = SimpleNamespace(passable_buildable_dmg_multiplier=[0.0] * vector_length)
    return SimpleNamespace(
        terrain_block=SimpleNamespace(terrains=terrains),
        terrain_restrictions=[row] * restriction_rows,
        float_ptr_terrain_tables=[1] * restriction_rows,
        terrain_pass_graphic_pointers=[1] * restriction_rows)


def source_with(*terrains):
    return SimpleNamespace(terrain_block=SimpleNamespace(terrains=list(terrains)))


def source_with_additions(*pairs):
    """A source table shaped like the real one: 200 slides, these ones named."""
    terrains = [placeholder(i) for i in range(TERRAIN_COUNT)]
    for index, name in pairs:
        terrains[index] = named(index, name)
    return source_with(*terrains)


class PlaceholderTest(unittest.TestCase):
    def test_an_unnamed_artless_slot_is_unclaimed(self):
        dat = dat_with([placeholder(i) for i in range(TERRAIN_COUNT)])
        self.assertTrue(_unclaimed_placeholder(dat, 134))

    def test_a_named_slot_is_not_unclaimed(self):
        terrains = [placeholder(i) for i in range(TERRAIN_COUNT)]
        terrains[134] = named(134, 'Somebody Else')
        self.assertFalse(_unclaimed_placeholder(dat_with(terrains), 134))


class AllocationTest(unittest.TestCase):
    def setUp(self):
        self.terrains = [placeholder(i) for i in range(TERRAIN_COUNT)]
        self.dat = dat_with(self.terrains)

    def test_added_terrains_take_the_earliest_slots_beyond_coverage(self):
        source = source_with_additions((26, 'Ice Navigable'),
                                       (37, 'Ice, Beach'),
                                       (117, 'Water, Shallow - Walkable'))
        carried = carry_raw_owned_terrains(self.dat, source)
        self.assertEqual([entry['destination_terrain'] for entry in carried],
                         [134, 135, 136])
        self.assertEqual([entry['source_terrain'] for entry in carried],
                         [26, 37, 117])
        self.assertEqual(self.terrains[134].name, 'Ice Navigable')
        self.assertEqual(self.terrains[136].name, 'Water, Shallow - Walkable')

    def test_the_terrain_count_never_changes(self):
        """Appending is what made the reader honour a garbage length."""
        source = source_with_additions((26, 'Ice Navigable'),
                                       (37, 'Ice, Beach'))
        carry_raw_owned_terrains(self.dat, source)
        self.assertEqual(len(self.terrains), TERRAIN_COUNT)

    def test_an_occupied_slot_is_skipped_not_overwritten(self):
        """A future version that fills 134 must push the run to 135-137."""
        self.terrains[134] = named(134, 'A Later Patch Terrain')
        source = source_with_additions((26, 'Ice Navigable'),
                                       (37, 'Ice, Beach'),
                                       (117, 'Water, Shallow - Walkable'))
        carried = carry_raw_owned_terrains(self.dat, source)
        self.assertEqual([entry['destination_terrain'] for entry in carried],
                         [135, 136, 137])
        self.assertEqual(self.terrains[134].name, 'A Later Patch Terrain')
        self.assertEqual(self.terrains[135].name, 'Ice Navigable')

    def test_allocation_fails_when_no_unclaimed_slot_is_left(self):
        self.dat.terrain_block.terrains = [
            named(i, f'Terrain {i}') for i in range(TERRAIN_COUNT)]
        source = source_with_additions((26, 'Ice Navigable'))
        with self.assertRaises(SystemExit):
            carry_raw_owned_terrains(self.dat, source)

    def test_a_terrain_the_destination_already_has_is_not_moved(self):
        self.terrains[50] = named(50, 'Grass')
        source = source_with_additions((50, 'Grass'))
        self.assertEqual(carry_raw_owned_terrains(self.dat, source), [])
        self.assertEqual(self.terrains[50].name, 'Grass')


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
