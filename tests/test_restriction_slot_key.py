"""Ownership is keyed by destination slot, not by the record's own id.

`resolve_restriction_references` is handed the placement's provenance as a set
of `(civ, destination slot)` pairs, but it used to query it with `unit.id`.
Those are different spaces: until `_enforce_self_index` runs, a record the
placement *moved* still carries the id it had in the mod, so `unit.id` names
some other slot entirely. On the full build that silently skipped 105
RaW-owned records (three displaced ships per civilization) whose source ids
land on target-owned slots - preserved as `test-mods/replica-wide-current`.

The fixture below is the smallest case that fails both ways at once: a
target-owned record whose `unit.id` names a RaW-owned slot, and a RaW-owned
record whose `unit.id` names a target-owned slot.
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import verify  # noqa: E402
from aoe2_uplift.uplift import (  # noqa: E402
    normalise_negative_restrictions,
    resolve_restriction_references,
)

TRANSLATION = {'restrictions': [{'source_restriction': 15,
                                 'resolution': 'equivalent_destination',
                                 'destination_restriction': 3}]}


def unit(name: str, identifier: int, row: int,
         unit_type: int = 80) -> SimpleNamespace:
    return SimpleNamespace(name=name, id=identifier, copy_id=identifier,
                           type=unit_type, terrain_restriction=row)


def dat_with(*units: object) -> SimpleNamespace:
    civ = SimpleNamespace(units=list(units))
    return SimpleNamespace(civs=[civ], terrain_restrictions=[],
                           float_ptr_terrain_tables=[],
                           terrain_pass_graphic_pointers=[])


class OwnershipKeyTest(unittest.TestCase):
    def test_a_moved_record_follows_its_destination_slot(self):
        # Slot 3 holds a RaW record the placement moved there; its own id is
        # still 1, the slot the target owns.
        moved = unit('STWR', 1, 15)
        dat = dat_with(None, unit('PLACEHOLDER', 1, 15), None, moved)
        resolve_restriction_references(dat, frozenset({(0, 3)}), TRANSLATION)
        self.assertEqual(moved.terrain_restriction, 3,
                         'a RaW-owned record was skipped because its stale id '
                         'named the target\'s slot')

    def test_a_target_record_whose_id_names_a_raw_slot_is_left_alone(self):
        # Slot 1 is the target's; its id field happens to name slot 3, which
        # the placement took from the mod.
        theirs = unit('TARGET', 3, 15)
        dat = dat_with(None, theirs, None, unit('STWR', 1, 15))
        resolve_restriction_references(dat, frozenset({(0, 3)}), TRANSLATION)
        self.assertEqual(theirs.terrain_restriction, 15,
                         'a target-owned record was translated because its id '
                         'pointed at a RaW-owned slot')

    def test_a_record_the_manifest_cannot_place_is_left_alone(self):
        other = unit('XPORT', 2, 20)
        dat = dat_with(other)
        resolve_restriction_references(dat, frozenset({(0, 0)}), TRANSLATION)
        self.assertEqual(other.terrain_restriction, 20)

    def test_negative_restriction_on_building_is_normalised_to_zero(self):
        refund = unit('Judean Sea Tower Refund', 0, -1, unit_type=80)
        trail = unit('Trail Smoke', 1, -1, unit_type=20)
        target_bldg = unit('Target Building', 2, -1, unit_type=80)
        dat = dat_with(refund, trail, target_bldg)
        dat.terrain_restrictions = [SimpleNamespace(
            passable_buildable_dmg_multiplier=[1.0],
            terrain_pass_graphics=[],
        )]
        normalised = normalise_negative_restrictions(
            dat, frozenset({(0, 0), (0, 1)}))
        self.assertEqual(refund.terrain_restriction, 0)
        self.assertEqual(trail.terrain_restriction, -1)
        self.assertEqual(target_bldg.terrain_restriction, -1)
        self.assertEqual(len(normalised), 1)
        self.assertEqual(normalised[0]['slot'], 0)
        self.assertEqual(normalised[0]['destination_restriction'], 0)

    def test_verify_flags_negative_restriction_on_non_animated_unit(self):
        bad = SimpleNamespace(
            civs=[SimpleNamespace(units=[
                unit('Judean Sea Tower Refund', 0, -1, unit_type=80),
                unit('Trail Smoke', 1, -1, unit_type=20),
            ])],
            graphics=[], sounds=[], techs=[], effects=[],
            player_colours=[], unit_headers=[],
            terrain_restrictions=[],
            terrain_block=SimpleNamespace(terrains=[], terrains_used_2=0),
        )
        report = verify.verify_dat(bad)
        self.assertFalse(report.ok)
        self.assertEqual(len(report.negative_restrictions), 1)
        self.assertEqual(report.negative_restrictions[0]['slot'], 0)
        self.assertIn('negative terrain restrictions on non-Animated units',
                      report.summary())

        good = SimpleNamespace(
            civs=[SimpleNamespace(units=[
                unit('Judean Sea Tower Refund', 0, 0, unit_type=80),
                unit('Trail Smoke', 1, -1, unit_type=20),
            ])],
            graphics=[], sounds=[], techs=[], effects=[],
            player_colours=[], unit_headers=[],
            terrain_restrictions=[],
            terrain_block=SimpleNamespace(terrains=[], terrains_used_2=0),
        )
        self.assertTrue(verify.verify_dat(good).ok)


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
