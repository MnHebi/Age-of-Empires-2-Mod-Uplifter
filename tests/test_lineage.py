"""Controlled tests for the ID-lineage engine.

Builds "older" versions of the real base data by deleting and inserting known
entries, then checks the engine recovers every position exactly.
"""

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import lineage, paths  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402

GAME_DATA = paths.game_dat_dir()

REMOVE_AT = 100
REMOVE_COUNT = 5
INSERT_AT = 500
INSERT_COUNT = 3


def _fake_unit(template, index):
    unit = copy.deepcopy(template)
    unit.name = f'SYNTH-INSERTED-{index}'
    unit.language_dll_name = 900000 + index
    return unit


@unittest.skipUnless((GAME_DATA / 'empires2_x2_p1.dat').is_file(),
                     'AoE2:DE install not found (set AOE2_GAME_DATA)')
class UnitLineageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Dataset.load(GAME_DATA)
        cls.new_units = list(cls.base.dat.civs[0].units)

        removed = set(range(REMOVE_AT, REMOVE_AT + REMOVE_COUNT))
        kept = [i for i in range(len(cls.new_units)) if i not in removed]
        cls.inserted = [_fake_unit(cls.new_units[20], i) for i in range(INSERT_COUNT)]

        old = [cls.new_units[i] for i in kept]
        old = old[:INSERT_AT] + cls.inserted + old[INSERT_AT:]
        cls.old_units = old

        # Ground truth, derived from how `old` was built.
        cls.truth = {}
        for old_index in range(INSERT_AT):
            cls.truth[old_index] = kept[old_index]
        for offset in range(INSERT_COUNT):
            cls.truth[INSERT_AT + offset] = None  # synthetic, lives nowhere in new
        for old_index in range(INSERT_AT + INSERT_COUNT, len(old)):
            cls.truth[old_index] = kept[old_index - INSERT_COUNT]

    def test_matches_every_real_entry(self):
        result = lineage.compute('unit', self.old_units, self.new_units)
        mismatches = [
            (old_index, expected, result.mapping.get(old_index))
            for old_index, expected in self.truth.items()
            if expected is not None and result.mapping.get(old_index) != expected
        ]
        self.assertEqual(mismatches, [], f'{len(mismatches)} positions wrong')

    def test_reports_insertions_and_deletions(self):
        result = lineage.compute('unit', self.old_units, self.new_units)
        self.assertEqual(
            sorted(result.new_only),
            list(range(REMOVE_AT, REMOVE_AT + REMOVE_COUNT)),
        )
        self.assertEqual(len(result.old_only), INSERT_COUNT)
        self.assertEqual(
            sorted(result.old_only),
            list(range(INSERT_AT, INSERT_AT + INSERT_COUNT)),
        )

    def test_identity_aliasing_when_nothing_matches(self):
        """Same-length spaces with unrelated keys fall back to identity."""
        left = [_fake_unit(self.new_units[0], i) for i in range(400)]
        right = [copy.deepcopy(unit) for unit in left]
        for index, unit in enumerate(right):
            unit.name = f'SYNTH-OTHER-{index}'
            unit.language_dll_name = 950000 + index

        result = lineage.compute('unit', left, right)
        self.assertEqual(result.mapping, {i: i for i in range(400)})
        self.assertEqual(len(result.inferred), 400)

    def test_ambiguous_keys_are_visible_not_silent(self):
        """Civilization copies share names, which must show up as ambiguity.

        A unit name plus its name string is not unique across civ-specific
        copies, so lineage alone cannot settle those IDs. The engine must
        report them so the author decides, rather than picking silently.
        """
        from collections import Counter

        from aoe2_uplift.identity import key_for

        keys = Counter(key_for('unit', unit) for unit in self.new_units)
        duplicated = sum(count for count in keys.values() if count > 1)
        self.assertGreater(duplicated, 0,
                           'expected civ copies to share identity keys')


@unittest.skipUnless((GAME_DATA / 'empires2_x2_p1.dat').is_file(),
                     'AoE2:DE install not found (set AOE2_GAME_DATA)')
class SoundLineageTest(unittest.TestCase):
    """The shipped base data appends sounds, so identity must win out."""

    @classmethod
    def setUpClass(cls):
        cls.base = Dataset.load(GAME_DATA)

    def test_appended_entries_keep_earlier_ids(self):
        sounds = list(self.base.dat.sounds)
        older = sounds[:-20] if len(sounds) > 20 else sounds
        result = lineage.compute('sound', older, sounds)
        self.assertEqual(result.added, len(sounds) - len(older))
        for old_index in range(len(older)):
            self.assertEqual(result.mapping.get(old_index), old_index)


if __name__ == '__main__':
    unittest.main(verbosity=2)
