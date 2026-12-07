"""Cross-version `Type50.garrison_firepower` migration tests (VER <8.4 -> >=8.4).

AoE2:DE VER 8.4 replaced hardcoded class-based garrison arrow calculations with
the data-driven `Type50.garrison_firepower` field. When uplifting a VER 7.8 mod
onto VER 8.9, mod-owned units parsed from VER 7.8 default to `0.0`, which stops
all Town Centers (and extra garrison arrows on Towers, Castles, and Docks) from
firing when garrisoned.
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.uplift import (  # noqa: E402
    CLASS_GARRISON_FIREPOWER,
    parse_dat_version,
    populate_garrison_firepower,
)


def make_unit(name: str, kind: int = 70, cls: int = 0,
              garrison_firepower: float = 0.0, with_type50: bool = True):
    t50 = SimpleNamespace(garrison_firepower=garrison_firepower) if with_type50 else None
    return SimpleNamespace(name=name, type=kind, class_=cls, type_50=t50)


class GarrisonFirepowerTest(unittest.TestCase):
    def test_parse_dat_version_handles_strings_and_enums(self):
        self.assertEqual(parse_dat_version('VER 7.8'), (7, 8))
        self.assertEqual(parse_dat_version('VER 8.4'), (8, 4))
        self.assertEqual(parse_dat_version('VER 8.10'), (8, 10))
        self.assertGreater(parse_dat_version('VER 8.10'), parse_dat_version('VER 8.9'))
        self.assertIsNone(parse_dat_version(None))
        self.assertIsNone(parse_dat_version('UNDEFINED'))

    def test_inherits_target_firepower_for_matching_identity_slots(self):
        """Inherited villagers, archers, special units, and projectiles take target values."""
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[
                SimpleNamespace(name='Gaia', units=[
                    make_unit('VMBAS', 70, 4, 0.0),
                    make_unit('ARCHR', 70, 0, 0.0),
                    make_unit('CHUKN', 70, 0, 0.0),
                    make_unit('Projectile VOL', 60, 11, 0.0),
                    make_unit('FSHSP', 70, 21, 0.0),
                ]),
                SimpleNamespace(name='Huns', units=[
                    make_unit('VMBAS', 70, 4, 0.0),
                    make_unit('ARCHR', 70, 0, 0.0),
                    make_unit('CHUKN', 70, 0, 0.0),
                    make_unit('Projectile VOL', 60, 11, 0.0),
                    make_unit('FSHSP', 70, 21, 0.0),
                ]),
            ],
        )
        target_units = [[
            make_unit('VMBAS', 70, 4, -2.5),
            make_unit('ARCHR', 70, 0, 1.0),
            make_unit('CHUKN', 70, 0, 2.0),
            make_unit('Projectile VOL', 60, 11, 0.8),
            make_unit('FSHSP', 70, 21, -1.0),
        ]]
        result = populate_garrison_firepower(
            dat, target_units, source_version='VER 7.8')
        self.assertEqual(result['units'], 5)
        self.assertEqual(result['records'], 10)
        self.assertEqual(result['from_target'], 5)
        self.assertEqual(result['from_class_default'], 0)
        huns = dat.civs[1].units
        self.assertEqual(huns[0].type_50.garrison_firepower, -2.5)
        self.assertEqual(huns[1].type_50.garrison_firepower, 1.0)
        self.assertEqual(huns[2].type_50.garrison_firepower, 2.0)
        self.assertAlmostEqual(huns[3].type_50.garrison_firepower, 0.8)
        self.assertEqual(huns[4].type_50.garrison_firepower, -1.0)

    def test_mod_added_units_use_pre_84_class_defaults(self):
        """Mod-exclusive villagers, ranged units, and fishing ships get class defaults."""
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[SimpleNamespace(name='Huns', units=[
                make_unit('Custom Villager', 70, 4, 0.0),
                make_unit('Archer of the Eyes', 70, 0, 0.0),
                make_unit('Chariot Archer', 70, 36, 0.0),
                make_unit('Balearic Slinger', 70, 44, 0.0),
                make_unit('CretanFishingShip', 70, 21, 0.0),
                # Non-garrison-firing classes must remain 0.0:
                make_unit('Hoplite', 70, 6, 0.0),
                make_unit('Cataphract', 70, 12, 0.0),
                make_unit('Horse', 70, 61, 0.0),
                make_unit('RTWC', 80, 3, 0.0),
                make_unit('Custom Arrow', 60, 11, 0.0),
            ])],
        )
        result = populate_garrison_firepower(
            dat, [[]], source_version='VER 7.8')
        self.assertEqual(result['units'], 5)
        self.assertEqual(result['from_target'], 0)
        self.assertEqual(result['from_class_default'], 5)
        u = dat.civs[0].units
        self.assertEqual(u[0].type_50.garrison_firepower, CLASS_GARRISON_FIREPOWER[4])
        self.assertEqual(u[1].type_50.garrison_firepower, CLASS_GARRISON_FIREPOWER[0])
        self.assertEqual(u[2].type_50.garrison_firepower, CLASS_GARRISON_FIREPOWER[36])
        self.assertEqual(u[3].type_50.garrison_firepower, CLASS_GARRISON_FIREPOWER[44])
        self.assertEqual(u[4].type_50.garrison_firepower, CLASS_GARRISON_FIREPOWER[21])
        for idx in (5, 6, 7, 8, 9):
            self.assertEqual(u[idx].type_50.garrison_firepower, 0.0)

    def test_ver_84_plus_source_is_left_untouched(self):
        """A mod authored on VER 8.4+ explicitly owns its garrison_firepower values."""
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[SimpleNamespace(name='Huns', units=[
                make_unit('VMBAS', 70, 4, 0.0),
            ])],
        )
        target_units = [[make_unit('VMBAS', 70, 4, -2.5)]]
        result = populate_garrison_firepower(
            dat, target_units, source_version='VER 8.4')
        self.assertEqual(result['records'], 0)
        self.assertEqual(dat.civs[0].units[0].type_50.garrison_firepower, 0.0)

    def test_mismatched_target_identity_falls_back_to_class_not_target(self):
        """Never inherit target firepower from a different unit sitting at the same slot."""
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[SimpleNamespace(name='Huns', units=[
                make_unit('Custom Hoplite', 70, 6, 0.0),
            ])],
        )
        target_units = [[make_unit('VMBAS', 70, 4, -2.5)]]
        result = populate_garrison_firepower(
            dat, target_units, source_version='VER 7.8')
        self.assertEqual(result['records'], 0)
        self.assertEqual(dat.civs[0].units[0].type_50.garrison_firepower, 0.0)


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
