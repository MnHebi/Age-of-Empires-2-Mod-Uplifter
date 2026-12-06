"""Map objects the patch scatters by number take the patch's record.

A total conversion inherits the whole patch it was built on, so its copy of a
sheep, a forage bush or a boar is simply the older patch's record. The current
map generator scatters those objects by id and validates them against current
data, so a stale record is a record it can refuse to place - reported from the
game as no herdables, no forage bushes and no boars on random maps, with
campaigns (which place by scenario) unaffected.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.uplift import _adopt_map_object_records, map_object_ids  # noqa: E402


def unit(name: str, kind: int = 70, hit_points: int = 7,
         train_at: tuple[int, ...] = (), standing_graphic=None):
    creatable = None
    if train_at:
        creatable = SimpleNamespace(
            train_locations=[SimpleNamespace(unit_id=location, button_id=1,
                                             hot_key_id=-1, train_time=0)
                             for location in train_at])
    return SimpleNamespace(name=name, type=kind, hit_points=hit_points,
                           creatable=creatable,
                           standing_graphic=standing_graphic)


def build(unit_record, target_record, placed_by_map=True):
    """One civilization, one slot; returns the record the build ends up with."""
    dat = SimpleNamespace(civs=[SimpleNamespace(name='Gaia',
                                                units=[unit_record])])
    ids = frozenset({0}) if placed_by_map else frozenset()
    adopted = _adopt_map_object_records(dat, [[target_record]], ids)
    return dat.civs[0].units[0], adopted


class MapObjectTest(unittest.TestCase):
    def test_a_map_object_is_replaced_by_the_patchs_record(self):
        """The mod's sheep is the older patch's sheep; the patch's wins."""
        mine = unit('SHEEPG', hit_points=7)
        theirs = unit('SHEEPG', hit_points=7)
        theirs.patch_only = True
        chosen, adopted = build(mine, theirs)
        self.assertTrue(getattr(chosen, 'patch_only', False))
        self.assertEqual([entry['name'] for entry in adopted], ['SHEEPG'])
        self.assertEqual(adopted[0]['unit_id'], 0)

    def test_scenery_the_map_scripts_do_not_place_is_left_alone(self):
        """Only the ids the scripts address are taken from the patch."""
        mine = unit('Olive Tree', hit_points=20)
        theirs = unit('Olive Tree', hit_points=1)
        chosen, adopted = build(mine, theirs, placed_by_map=False)
        self.assertEqual(chosen.hit_points, 20)
        self.assertEqual(adopted, [])

    def test_a_herdable_is_taken_even_though_a_town_centre_trains_it(self):
        """The game gives herdables a Town Center train location.

        So "somebody can train it" is not a test for scenery - treating it as
        one is what left the sheep on the older patch's record.
        """
        mine = unit('SHEEPG', train_at=(109,))
        theirs = unit('SHEEPG', hit_points=99, train_at=(109,))
        chosen, adopted = build(mine, theirs)
        self.assertEqual(chosen.hit_points, 99)
        self.assertEqual([entry['name'] for entry in adopted], ['SHEEPG'])

    def test_a_slot_the_patch_gives_other_content_is_left_alone(self):
        """Taking the patch's record must not change what the id *means*."""
        mine = unit('SHEEPG')
        theirs = unit('Projectile Mounted Trebuchet')
        chosen, adopted = build(mine, theirs)
        self.assertEqual(chosen.name, 'SHEEPG')
        self.assertEqual(adopted, [])

    def test_buildings_and_projectiles_are_never_adopted_as_map_objects(self):
        """A false-positive RMS id must never overwrite buildings or projectiles."""
        for kind, name in ((80, 'Barracks Age4'), (60, 'BOLTX')):
            mine = unit(name, kind=kind, hit_points=2100)
            theirs = unit(name, kind=kind, hit_points=9999)
            chosen, adopted = build(mine, theirs, placed_by_map=True)
            self.assertEqual(chosen.hit_points, 2100)
            self.assertEqual(adopted, [])

    def test_civ_varying_target_graphics_block_map_object_adoption(self):
        """Units whose vanilla graphics vary by civ index cannot be adopted."""
        dat = SimpleNamespace(civs=[
            SimpleNamespace(name='Gaia', units=[unit('CUSTOM', kind=70, standing_graphic=(10, -1))]),
            SimpleNamespace(name='Germani', units=[unit('CUSTOM', kind=70, standing_graphic=(102, -1))]),
            SimpleNamespace(name='Gauls', units=[unit('CUSTOM', kind=70, standing_graphic=(105, -1))]),
        ])
        target_units = [
            [unit('CUSTOM', kind=70, standing_graphic=(10, -1))],
            [unit('CUSTOM', kind=70, standing_graphic=(104, -1))],
            [unit('CUSTOM', kind=70, standing_graphic=(108, -1))],
        ]
        adopted = _adopt_map_object_records(dat, target_units, frozenset({0}))
        self.assertEqual(adopted, [])
        self.assertEqual(dat.civs[1].units[0].standing_graphic, (102, -1))
        self.assertEqual(dat.civs[2].units[0].standing_graphic, (105, -1))

    def test_map_object_ids_excludes_terrains_resources_comments_and_zero(self):
        """Non-object RMS constants must not collide with unit ids."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dat_dir = root / 'resources' / '_common' / 'dat'
            rms_dir = root / 'resources' / '_common' / 'drs' / 'gamedata_x2'
            dat_dir.mkdir(parents=True)
            (rms_dir / 'includes').mkdir(parents=True)
            (rms_dir / 'includes' / 'constants.inc').write_text(
                '\n'.join([
                    '#const WILD_ANIMAL 0 /* Nothing */',
                    '#const FOREST_OAK_BUSH 20',
                    '#const FOREST_BUSH 89',
                    '#const CUSTOM_SHRUB_BUSH 77',
                    '#const AMOUNT_WORKSHOP_TRICKLE_STONE 244',
                    '#const AMOUNT_WORKSHOP_TRICKLE_GOLD 245',
                    '/* #const FAKE_BERRY_BUSH 12 */',
                    '#const BERRY_BUSH 59',
                    '#const GOLD_MINE 66',
                    '#const STONE_MINE 102',
                    '#const SHEEP 594',
                    '#const GOAT 1060',
                ]),
                encoding='utf-8',
            )
            (rms_dir / 'sample.rms').write_text(
                'create_terrain CUSTOM_SHRUB_BUSH { land_percent 5 }\n'
                'create_object BERRY_BUSH { number_of_objects 6 }\n',
                encoding='utf-8',
            )
            found = map_object_ids(dat_dir)
            self.assertEqual(found, frozenset({59, 66, 102, 594, 1060}))

    def test_the_object_ids_come_from_the_map_scripts(self):
        """`#const SHEEP 594` is where the rule's scope comes from."""
        from aoe2_uplift import paths
        game_dat = paths.game_dat_dir()
        if not (game_dat.parent / 'drs' / 'gamedata_x2').is_dir():
            self.skipTest('AoE2:DE map scripts not found (set AOE2_GAME_DATA)')
        found = map_object_ids(game_dat)
        for real_id in (48, 59, 66, 102, 594, 1060):
            self.assertIn(real_id, found)
        # Non-object RMS constants that previously collided with real units:
        # 0 (WILD_ANIMAL nothing), 20 (FOREST_OAK_BUSH -> Barracks Age4),
        # 89 (FOREST_BUSH -> DWOLF), 244/245 (AMOUNT_WORKSHOP_TRICKLE_*).
        for false_positive in (0, 20, 89, 244, 245):
            self.assertNotIn(false_positive, found)


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
