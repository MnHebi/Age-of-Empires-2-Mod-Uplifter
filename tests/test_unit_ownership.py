"""Provenance tests against a real written-and-read-back uplift report.

The report's `unit_ownership` block is what Gate F will consume under I-13, so
it has to reproduce the placement's own decisions, not merely look sensible.
These tests read a report produced by a real `apply` and check the three shapes:
a uniformly RaW-owned slot, a uniformly target-owned slot, and a genuinely mixed
one. They are skipped when no report is present, so a fresh checkout stays
green.

For every entry the physical ownership sets must partition the civilizations:

    raw civs | target civs | empty civs  ==  all civ indices   (disjoint)
    records + len(empty_civs)            ==  civilization count

That catches an exception list dropped, duplicated, or read backwards.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import identity, paths  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift.uplift import raw_owned_records as _raw_owned  # noqa: E402
from aoe2_uplift.uplift import (  # noqa: E402
    note_adoptions, ownership_entries)

REPORT = ROOT / 'test-mods' / 'raw-datamod-uplift-3b.reports' / 'uplift-report.json'
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift-3b' / 'resources' / '_common' / 'dat'
GAME = paths.game_dat_dir()


def split(entry: dict, civ_count: int) -> tuple[set, set, set]:
    """The three ownership sets, reconstructed from the compact entry."""
    empty = set(entry['empty_civs'])
    present = set(range(civ_count)) - empty
    if entry['default_owner'] == 'raw':
        raw = present - set(entry.get('target_owned_civs', []))
        target = present - raw
    else:
        target = present - set(entry.get('raw_owned_civs', []))
        raw = present - target
    return raw, target, empty


@unittest.skipUnless(REPORT.is_file() and BUILD.is_dir(),
                     'no uplift report to test against')
class ReportProvenanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(REPORT.read_text(encoding='utf-8'))
        cls.build = Dataset.load(BUILD).dat
        cls.civ_count = len(cls.build.civs)
        cls.entries = {entry['destination_unit_id']: entry
                       for entry in cls.report['unit_ownership']}

    def test_every_entry_partitions_the_civilizations(self):
        for slot, entry in self.entries.items():
            raw, target, empty = split(entry, self.civ_count)
            self.assertEqual(raw | target | empty, set(range(self.civ_count)),
                             f'slot {slot} does not cover every civilization')
            self.assertFalse(raw & target, f'slot {slot}: raw and target overlap')
            self.assertFalse(raw & empty, f'slot {slot}: raw and empty overlap')
            self.assertFalse(target & empty,
                             f'slot {slot}: target and empty overlap')
            self.assertEqual(entry['records'] + len(empty), self.civ_count,
                             f'slot {slot}: records + empty_civs != civ count')
            self.assertEqual(entry['records'], len(raw) + len(target),
                             f'slot {slot}: records != raw + target')

    def test_a_uniform_raw_slot_has_no_exception_list(self):
        uniform = [entry for entry in self.entries.values()
                   if entry['default_owner'] == 'raw'
                   and not entry.get('target_owned_civs')]
        self.assertTrue(uniform, 'no uniformly RaW-owned slot in the report')
        entry = uniform[0]
        self.assertIsNotNone(entry['source_unit_id'],
                             'a placed slot must record where it came from')
        self.assertNotIn('raw_owned_civs', entry)

    def test_a_uniform_target_slot_has_no_exception_list_or_source(self):
        uniform = [entry for entry in self.entries.values()
                   if entry['default_owner'] == 'target'
                   and not entry.get('raw_owned_civs')]
        self.assertTrue(uniform, 'no uniformly target-owned slot in the report')
        entry = uniform[0]
        self.assertIsNone(entry['source_unit_id'],
                          'the target never placed this slot, so it has no '
                          'source relation')
        self.assertNotIn('target_owned_civs', entry)

    def test_a_raw_slot_whose_bytes_match_the_game_is_still_raw(self):
        """SHEEPG: RaW-owned for every civ, byte-equal to the game's for one.

        Equality is not ownership (I-14). The placement took the mod's record
        for every civilization here, so the provenance must say `raw` with no
        exception list - and the translator must follow the RaW policy for the
        byte-equal record rather than skipping it as the target's.
        """
        slot = self._slot_named('SHEEPG')
        entry = self.entries[slot]
        raw, target, empty = split(entry, self.civ_count)
        self.assertEqual(entry['default_owner'], 'raw')
        self.assertNotIn('target_owned_civs', entry)
        self.assertEqual(target, set(), 'SHEEPG is RaW-owned for every civ')
        self.assertEqual(raw, set(range(self.civ_count)) - empty)
        # The byte-equal civ is the reason this fixture exists: find it and
        # show the two are indeed equal, which is what used to be mistaken for
        # ownership.
        game = Dataset.load(GAME).dat
        equal = [civ for civ in range(self.civ_count)
                 if identity.unit_key(game.civs[civ].units[slot])
                 == identity.unit_key(self.build.civs[civ].units[slot])
                 and game.civs[civ].units[slot]
                 == self.build.civs[civ].units[slot]]
        self.assertTrue(equal,
                        'this fixture is only meaningful while some civ holds a '
                        'byte-equal record')
        for civ_index in equal:
            self.assertIn((civ_index, slot),
                          _raw_owned(self.report['unit_ownership']))

    def test_a_genuinely_mixed_slot_names_both_sides(self):
        mixed = [entry for entry in self.entries.values()
                 if ('target_owned_civs' in entry
                     or 'raw_owned_civs' in entry)]
        if not mixed:
            self.skipTest('no slot in this build has mixed ownership')
        for entry in mixed:
            raw, target, empty = split(entry, self.civ_count)
            self.assertTrue(raw and target)
            self.assertEqual(entry['records'], len(raw) + len(target))

    def _slot_named(self, name: str) -> int:
        for unit in self.build.civs[0].units:
            if unit is not None and unit.name == name:
                return unit.id
        self.skipTest(f'{name} is not in this build')


def slot_state(**overrides) -> dict:
    state = {'slot': 10, 'present': [0, 1, 2], 'empty': [3],
             'placement_raw': [1, 2], 'raw': [1, 2],
             'source_unit_id': 10, 'final_owner_reason': None}
    state.update(overrides)
    return state


class AdoptionLineageTest(unittest.TestCase):
    """Ownership follows the finished artifact, and keeps where it came from.

    A pass that replaces a placement record - `_adopt_map_object_records` takes
    the patch's record for the objects the map scripts place - has to say so at
    the moment it does it (I-15). Otherwise the report describes a record the
    artifact no longer holds, and a validator reading it counts translation work
    that is not there.
    """

    def test_without_an_adoption_the_entry_is_the_placement_decision(self):
        entry, = ownership_entries([slot_state()])
        self.assertEqual(entry['default_owner'], 'raw')
        self.assertEqual(entry['target_owned_civs'], [0])
        self.assertNotIn('placement_raw_civs', entry)
        self.assertNotIn('final_owner_reason', entry)
        self.assertEqual(entry['source_unit_id'], 10)

    def test_an_adopted_record_becomes_the_targets_and_keeps_the_lineage(self):
        state = [slot_state()]
        self.assertEqual(note_adoptions(state, [(2, 10)], 'map_object_adoption'),
                         1)
        entry, = ownership_entries(state)
        self.assertEqual(entry['default_owner'], 'target')
        self.assertEqual(entry['raw_owned_civs'], [1])
        self.assertEqual(entry['adopted_civs'], [2])
        self.assertEqual(entry['placement_raw_civs'], [1, 2])
        self.assertEqual(entry['final_owner_reason'], 'map_object_adoption')
        # The placement really did take the mod's record here: that relation
        # stays in the entry even though the finished artifact holds the
        # patch's record for civ 2.
        self.assertEqual(entry['source_unit_id'], 10)
        self.assertNotIn((2, 10), _raw_owned([entry]))
        self.assertIn((1, 10), _raw_owned([entry]))

    def test_a_slot_adopted_throughout_is_still_explainable(self):
        state = [slot_state()]
        note_adoptions(state, [(1, 10), (2, 10)], 'map_object_adoption')
        entry, = ownership_entries(state)
        self.assertEqual(entry['default_owner'], 'target')
        self.assertNotIn('raw_owned_civs', entry)     # nothing of the mod left
        self.assertEqual(entry['adopted_civs'], [1, 2])
        self.assertEqual(entry['placement_raw_civs'], [1, 2])
        self.assertEqual(entry['final_owner_reason'], 'map_object_adoption')
        self.assertEqual(_raw_owned([entry]), frozenset())

    def test_an_adoption_of_a_slot_the_target_already_owns_changes_nothing(self):
        state = [slot_state(placement_raw=[], raw=[],
                            source_unit_id=None)]
        self.assertEqual(note_adoptions(state, [(1, 10)], 'map_object_adoption'),
                         0)
        entry, = ownership_entries(state)
        self.assertEqual(entry['default_owner'], 'target')
        self.assertNotIn('adopted_civs', entry)


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
