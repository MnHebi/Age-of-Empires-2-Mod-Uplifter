"""Every restriction row is widened together, with recorded evidence.

The reader sizes every row from one global count taken from the header and the
writer emits it from row 0, so a partially widened table desynchronises the
file. `widen_restriction_coverage` therefore moves every row, taking the mod's
own value where the mod has a row of its own and the manifest's calibrated
policy where only the patch does.
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.uplift import widen_restriction_coverage  # noqa: E402


def graphic(identifier: int) -> SimpleNamespace:
    return SimpleNamespace(exit_tile_sprite_id=identifier,
                           enter_tile_sprite_id=identifier,
                           walk_tile_sprite_id=identifier,
                           walk_sprite_rate=0)


def row(values) -> SimpleNamespace:
    return SimpleNamespace(passable_buildable_dmg_multiplier=list(values),
                           terrain_pass_graphics=[graphic(index)
                                                  for index in values])


def plan(proxy_column: int = 2, policy: str = 'behavioral_proxy',
         source_backed: bool = True) -> dict:
    patch_only = ({'policy': 'behavioral_proxy', 'proxy_column': proxy_column,
                   'runtime_sensitive': False}
                  if policy == 'behavioral_proxy' else
                  {'policy': 'composite', 'runtime_sensitive': True,
                   'multiplier_policy': {'proxy_column': proxy_column},
                   'pass_graphic_policy': {'policy': 'source_invariant',
                                           'value': [-1, -1, -1, 0]}})
    return {
        'restrictions': ([{'source_restriction': 0,
                           'resolution': 'equivalent_destination',
                           'destination_restriction': 0}]
                         if source_backed else []),
        'raw_owned_carried': {
            'terrains': [{'source_position': 1, 'source_terrain': 'Ice',
                          'destination_position': 4,
                          'patch_only_rows': patch_only}]},
    }


class WideningTest(unittest.TestCase):
    def test_every_row_is_widened_and_source_rows_take_the_source_value(self):
        # Row 0 is source-backed (source row 0); row 1 is patch-only.
        dat = SimpleNamespace(
            terrain_restrictions=[row([0, 1, 1, 0]), row([1, 1, 0, 0])],
            terrain_block=SimpleNamespace(terrains_used_2=4),
        )
        source = SimpleNamespace(terrain_restrictions=[row([0, 0, 1, 1])])
        report = widen_restriction_coverage(dat, source, plan(),
                                            {0: 0})
        self.assertEqual([len(item.passable_buildable_dmg_multiplier)
                          for item in dat.terrain_restrictions], [5, 5])
        self.assertEqual([len(item.terrain_pass_graphics)
                          for item in dat.terrain_restrictions], [5, 5])
        self.assertEqual(dat.terrain_block.terrains_used_2, 5)
        # source-backed row: source row 0's value at position 1
        self.assertEqual(dat.terrain_restrictions[0]
                         .passable_buildable_dmg_multiplier[-1], 0)
        self.assertEqual(dat.terrain_restrictions[0]
                         .terrain_pass_graphics[-1].walk_tile_sprite_id, 0)
        # patch-only row: its own value at the proxy column
        self.assertEqual(dat.terrain_restrictions[1]
                         .passable_buildable_dmg_multiplier[-1], 0)
        self.assertEqual(dat.terrain_restrictions[1]
                         .terrain_pass_graphics[-1].walk_tile_sprite_id, 0)
        self.assertEqual(report[0]['patch_only_policy'], 'behavioral_proxy')

    def test_a_composite_policy_uses_the_invariant_pass_graphic(self):
        dat = SimpleNamespace(terrain_restrictions=[row([0, 1, 1, 0])])
        source = SimpleNamespace(terrain_restrictions=[row([0, 0, 1, 1])])
        widen_restriction_coverage(dat, source, plan(proxy_column=1,
                                                     policy='composite',
                                                     source_backed=False),
                                   {})
        # patch-only row (no source counterpart): multiplier from column 1,
        # pass graphic from the recorded invariant
        self.assertEqual(dat.terrain_restrictions[0]
                         .passable_buildable_dmg_multiplier[-1], 1)
        self.assertEqual(dat.terrain_restrictions[0]
                         .terrain_pass_graphics[-1].exit_tile_sprite_id, -1)

    def test_a_manifest_without_a_defensible_policy_is_refused(self):
        dat = SimpleNamespace(terrain_restrictions=[row([0, 1, 1, 0])])
        source = SimpleNamespace(terrain_restrictions=[row([0, 0, 1, 1])])
        document = plan(proxy_column=1, policy='composite',
                        source_backed=False)
        document['raw_owned_carried']['terrains'][0]['patch_only_rows'][
            'pass_graphic_policy'] = {'policy': 'none established',
                                      'evidence': 'varies by row'}
        with self.assertRaises(SystemExit):
            widen_restriction_coverage(dat, source, document, {})

    def test_no_plan_means_no_change(self):
        dat = SimpleNamespace(terrain_restrictions=[row([0, 1, 1, 0])])
        source = SimpleNamespace(terrain_restrictions=[row([0, 0, 1, 1])])
        self.assertEqual(widen_restriction_coverage(dat, source, {}, {}), [])
        self.assertEqual(
            len(dat.terrain_restrictions[0].passable_buildable_dmg_multiplier),
            4)

    def test_verify_flags_desynchronised_terrains_used_2(self):
        from aoe2_uplift import verify

        dat = SimpleNamespace(
            civs=[], graphics=[], sounds=[], techs=[], effects=[],
            player_colours=[], unit_headers=[],
            terrain_restrictions=[row([0, 1, 1, 0, 1])],
            terrain_block=SimpleNamespace(terrains=[], terrains_used_2=4),
        )
        report = verify.verify_dat(dat)
        self.assertFalse(report.ok)
        self.assertIn('terrains_used_1 (5) != terrain_block.terrains_used_2 (4)',
                      report.terrain_count_mismatch or '')
        self.assertIn('terrain count mismatch', report.summary())


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
