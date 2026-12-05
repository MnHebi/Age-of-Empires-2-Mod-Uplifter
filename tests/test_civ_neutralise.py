"""Neutralising patch-inherited technologies that name a missing civilization.

A technology's `civ` is not a "no civilization" flag: -1 there means *not
civ-specific*, i.e. every civilization can research it (the base data uses it
for all 601 common technologies). A patch technology that names a civilization
the mod does not ship is unreachable, so neutralising it has to leave it
unreachable: `civ` parked on a civilization nobody can play, *and* no research
location.

Writing -1 and dropping the location is **not** enough, and shipping that was a
real defect. A patch *bonus* technology carries no prerequisites, so once it is
scoped to every civilization the engine grants it to every player at match
start. Measured in game (`diag-gold-v31-razing-bounty`): `C-Bonus, Razing
Bounty`, the Danes' razing bounty, written to `civ = -1` fired for every
player, filled resource 291, and the mod's own Town Center payout row
`(action_type 151, resource_out 3, resource_multiplier 291)` turned that into
unbounded gold from the first second of the match.
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.jsondata import TechTreeMap  # noqa: E402
from aoe2_uplift.uplift import (  # noqa: E402
    UNPLAYABLE_CIV, _neutralise_foreign_civ_refs)


def tech(name: str, civ: int, locations: tuple[int, ...] = (-1,)) -> SimpleNamespace:
    return SimpleNamespace(
        name=name, civ=civ,
        research_locations=[SimpleNamespace(location_id=location,
                                            research_time=0, button_id=0,
                                            hot_key_id=-1)
                            for location in locations])


def locations(tech: SimpleNamespace) -> list[int]:
    return [location.location_id for location in tech.research_locations]


def tree_map(named=frozenset(), mentions=None, game_civs=4) -> TechTreeMap:
    return TechTreeMap(named_by_mod=frozenset(named),
                       mentioned_by_game=dict(mentions or {}),
                       units_named_by_mod=frozenset(),
                       units_mentioned_by_game={},
                       game_civs=game_civs)


class NeutraliseTest(unittest.TestCase):
    def build_dat(self, techs, civs=2):
        return SimpleNamespace(
            techs=techs,
            civs=[SimpleNamespace(name=f'civ{i}') for i in range(civs)],
            effects=[SimpleNamespace(name='New Research', effect_commands=[]),
                     SimpleNamespace(name='Tyrian Dye', effect_commands=[
                         SimpleNamespace(type=1, a=291, b=0, c=-1, d=1.25)])])

    def test_inherited_foreign_reference_is_made_unreachable(self):
        dat = self.build_dat([tech('ok', 1), tech('Elite Leitis', 7, (82,))])
        resolution = SimpleNamespace(mapping={0: 0})   # tech 0 came from the mod
        outcome = SimpleNamespace(kept_in_place=[])
        changed = _neutralise_foreign_civ_refs(dat, resolution, outcome)
        self.assertEqual(dat.techs[0].civ, 1)          # mod's own, untouched
        # Neutralised means unreachable for everyone, so it must not be left
        # at -1 (which is "every civilization").
        self.assertEqual(dat.techs[1].civ, UNPLAYABLE_CIV)
        self.assertNotEqual(dat.techs[1].civ, -1)
        self.assertEqual(locations(dat.techs[1]), [-1])
        self.assertEqual([entry['tech_id'] for entry in changed], [1])
        self.assertEqual(changed[0]['was_civ'], 7)
        self.assertEqual(changed[0]['was_locations'], [82])

    def test_a_neutralised_bonus_tech_is_not_granted_to_every_civilization(self):
        """The v31 gold bug: -1 on a bonus technology reached every player.

        `C-Bonus, Razing Bounty` (Danes) carries no prerequisites and no
        research building, so `civ` alone decides who receives it. Written to
        -1 it was granted to every player at match start, filling resource 291,
        which the mod's Town Center payout row pays out as gold. Parking it on
        an unplayable civilization is what keeps it inert.
        """
        dat = self.build_dat([tech('C-Bonus, Razing Bounty', 7)])
        changed = _neutralise_foreign_civ_refs(
            dat, SimpleNamespace(mapping={}),
            SimpleNamespace(kept_in_place=[]))
        self.assertEqual([entry['tech_id'] for entry in changed], [0])
        self.assertEqual(dat.techs[0].civ, UNPLAYABLE_CIV)
        self.assertNotEqual(dat.techs[0].civ, -1)

    def test_a_neutralised_reference_is_left_carrying_nothing(self):
        """A parked record that keeps its commands still runs them.

        Shipped as `2026-09-30.38`: `C-Bonus, Razing Bounty` parked its civ on
        0 and went on filling resource 291 for every player, because parking
        `civ` does not take the effect away. The base data's own unreachable
        records all carry an empty effect, so a retired record is pointed at
        the same empty effect.
        """
        dat = self.build_dat([tech('Elite Obuch', 7, (82, 84))])
        dat.techs[0].effect_id = 1
        changed = _neutralise_foreign_civ_refs(
            dat, SimpleNamespace(mapping={}), SimpleNamespace(kept_in_place=[]))
        self.assertEqual(dat.techs[0].effect_id, 0)
        self.assertEqual(dat.effects[0].effect_commands, [])
        self.assertEqual(changed[0]['was_effect'], 1)
        self.assertEqual(locations(dat.techs[0]), [-1, -1])
        self.assertEqual(changed[0]['was_locations'], [82, 84])

    def test_a_mod_tech_kept_in_place_is_left_alone(self):
        """The mod's own out-of-range records already were that way."""
        dat = self.build_dat([tech('mod own', 7, (82,))])
        resolution = SimpleNamespace(mapping={})
        outcome = SimpleNamespace(kept_in_place=[0])
        changed = _neutralise_foreign_civ_refs(dat, resolution, outcome)
        self.assertEqual(dat.techs[0].civ, 7)
        self.assertEqual(locations(dat.techs[0]), [82])
        self.assertEqual(changed, [])

    def test_in_range_references_are_never_touched(self):
        dat = self.build_dat([tech('fine', 1, (82,)), tech('also fine', 0)])
        changed = _neutralise_foreign_civ_refs(
            dat, SimpleNamespace(mapping={}), SimpleNamespace(kept_in_place=[]))
        self.assertEqual([t.civ for t in dat.techs], [1, 0])
        self.assertEqual(locations(dat.techs[0]), [82])
        self.assertEqual(changed, [])

    def test_negative_civ_is_left_alone(self):
        dat = self.build_dat([tech('generic', -1, (109,))])
        changed = _neutralise_foreign_civ_refs(
            dat, SimpleNamespace(mapping={}), SimpleNamespace(kept_in_place=[]))
        self.assertEqual(dat.techs[0].civ, -1)
        self.assertEqual(locations(dat.techs[0]), [109])   # still Loom-able
        self.assertEqual(changed, [])

    def test_owned_references_can_be_neutralised_on_request(self):
        """`include_owned` is the plan's opt-in for one consistent rule."""
        dat = self.build_dat([tech('mod own', 7, (101,)), tech('inherited', 9)])
        resolution = SimpleNamespace(mapping={})
        outcome = SimpleNamespace(kept_in_place=[0])
        changed = _neutralise_foreign_civ_refs(dat, resolution, outcome,
                                              include_owned=True)
        self.assertEqual([t.civ for t in dat.techs],
                         [UNPLAYABLE_CIV, UNPLAYABLE_CIV])
        self.assertEqual([locations(t) for t in dat.techs], [[-1], [-1]])
        self.assertEqual([entry['tech_id'] for entry in changed], [0, 1])

    def test_owned_references_in_range_are_untouched_even_when_included(self):
        dat = self.build_dat([tech('mod own', 1)])
        changed = _neutralise_foreign_civ_refs(
            dat, SimpleNamespace(mapping={1: 1}),
            SimpleNamespace(kept_in_place=[]), include_owned=True)
        self.assertEqual(dat.techs[0].civ, 1)
        self.assertEqual(changed, [])


class TreeLeakTest(unittest.TestCase):
    """`civ` is not the whole story: the civ trees gate content too."""

    def build_dat(self, techs, civs=6):
        return SimpleNamespace(techs=techs,
                               civs=[SimpleNamespace(name=f'civ{i}')
                                     for i in range(civs)])

    def retire(self, dat, tree, civs=6):
        return _neutralise_foreign_civ_refs(
            dat, SimpleNamespace(mapping={}),
            SimpleNamespace(kept_in_place=[]), tree_map=tree)

    def test_region_gated_tech_no_mod_tree_names_is_retired(self):
        """'Heavy Rocket Cart': civ=-1, a real building, 4 of 62 civs."""
        dat = self.build_dat([tech('Heavy Rocket Cart', -1, (49,))])
        tree = tree_map(mentions={0: 4}, game_civs=62)
        changed = self.retire(dat, tree)
        self.assertEqual(dat.techs[0].civ, UNPLAYABLE_CIV)
        self.assertEqual(locations(dat.techs[0]), [-1])
        self.assertEqual([entry['tech_id'] for entry in changed], [0])
        self.assertIn('only some civilizations', changed[0]['why'][0])

    def test_a_tech_the_game_gives_to_everyone_is_left_alone(self):
        """`Cartography`-shaped only when every civ has it."""
        dat = self.build_dat([tech('Loom', -1, (109,))])
        changed = self.retire(dat, tree_map(mentions={0: 62}, game_civs=62))
        self.assertEqual(locations(dat.techs[0]), [109])
        self.assertEqual(changed, [])

    def test_a_tech_a_mod_tree_names_is_left_alone(self):
        """The mod's own trees are what says the mod has the technology."""
        dat = self.build_dat([tech('Advanced Weaponry', -1, (84,))])
        tree = tree_map(named={0}, mentions={0: 0}, game_civs=62)
        self.assertEqual(self.retire(dat, tree), [])
        self.assertEqual(locations(dat.techs[0]), [84])

    def test_a_tech_naming_a_mod_civ_is_retired(self):
        """'Elite Plumed Archer' lands on whichever mod civ took that index."""
        dat = self.build_dat([tech('Elite Plumed Archer', 2, (82,))])
        tree = tree_map(mentions={0: 62}, game_civs=62)
        changed = self.retire(dat, tree)
        self.assertEqual([entry['tech_id'] for entry in changed], [0])
        self.assertEqual(dat.techs[0].civ, UNPLAYABLE_CIV)
        self.assertEqual(locations(dat.techs[0]), [-1])
        self.assertIn('index the mod uses for another', changed[0]['why'][0])

    def test_mod_owned_content_is_never_retired_by_a_tree_rule(self):
        """'Quinquereme' lives at a Dock id the game gives to a regional ship."""
        dat = self.build_dat([tech('Quinquereme', 1, (45,))])
        resolution = SimpleNamespace(mapping={0: 0})
        changed = _neutralise_foreign_civ_refs(
            dat, resolution, SimpleNamespace(kept_in_place=[]),
            tree_map=tree_map(mentions={0: 0}, game_civs=62))
        self.assertEqual(changed, [])
        self.assertEqual(locations(dat.techs[0]), [45])

    def test_the_dummy_location_slot_is_not_a_building(self):
        dat = self.build_dat([tech('Enable sheep', -1, (0,))])
        changed = self.retire(dat, tree_map(mentions={0: 0}, game_civs=62))
        self.assertEqual(changed, [])
        self.assertEqual(locations(dat.techs[0]), [0])


def enable_tech(name: str, civ: int, unit_id: int,
                mode: int = 1) -> SimpleNamespace:
    """A "make avail" technology: an enable command, no research location."""
    return SimpleNamespace(
        name=name, civ=civ, effect_id=0,
        research_locations=[SimpleNamespace(location_id=-1, research_time=0,
                                            button_id=0, hot_key_id=-1)],
        effect_commands=[SimpleNamespace(type=2, a=unit_id, b=mode, c=-1, d=0.0)])


class UnitLeakTest(unittest.TestCase):
    """A patch "make avail" technology hands its unit to whoever `civ` covers.

    The patch gates regional units with records that carry no research
    location: the unit reaches a civilization because that civilization's tree
    names the technology's trigger. Copied into a build whose line-up is the
    mod's, `civ = -1` hands the unit to every mod civilization - the shape
    reported from the game as Varangian Guard / Mounted Crossbowman / Champi
    scouts turning up everywhere.
    """

    def build_dat(self, techs, civs=6):
        dat = SimpleNamespace(
            techs=techs,
            civs=[SimpleNamespace(name=f'civ{i}') for i in range(civs)],
            effects=[SimpleNamespace(name='effect',
                                     effect_commands=list(techs[0].effect_commands))])
        return dat

    def retire(self, dat, tree):
        return _neutralise_foreign_civ_refs(
            dat, SimpleNamespace(mapping={}),
            SimpleNamespace(kept_in_place=[]), tree_map=tree)

    def tree(self, named_units=frozenset(), mentions=None, game_civs=62):
        return TechTreeMap(named_by_mod=frozenset(),
                           mentioned_by_game={},
                           units_named_by_mod=frozenset(named_units),
                           units_mentioned_by_game=dict(mentions or {}),
                           game_civs=game_civs)

    def test_a_make_avail_tech_handing_out_regional_content_is_retired(self):
        dat = self.build_dat([enable_tech('Varangian Guard (make avail)', -1, 2703)])
        #: 5 of the game's 62 trees name the Varangian Guard; none of the mod's.
        changed = self.retire(dat, self.tree(mentions={2703: 5}))
        self.assertEqual([entry['tech_id'] for entry in changed], [0])
        self.assertEqual(dat.techs[0].civ, UNPLAYABLE_CIV)
        self.assertIn('only to enable units', changed[0]['why'][0])

    def test_a_make_avail_tech_for_content_a_mod_tree_names_is_left_alone(self):
        dat = self.build_dat([enable_tech('Woad Raider (make avail)', -1, 232)])
        changed = self.retire(dat, self.tree(named_units={232}, mentions={232: 1}))
        self.assertEqual(changed, [])
        self.assertEqual(dat.techs[0].civ, -1)

    def test_a_make_avail_tech_the_whole_game_has_is_left_alone(self):
        dat = self.build_dat([enable_tech('Trebuchet (make avail)', -1, 331)])
        changed = self.retire(dat, self.tree(mentions={331: 62}))
        self.assertEqual(changed, [])

    def test_a_make_avail_tech_naming_a_mod_slot_is_retired(self):
        """`civ = 3` is one of the game's civilizations, i.e. one of the mod's."""
        dat = self.build_dat([enable_tech('Xianbei Raider (make avail)', 3, 1952)])
        changed = self.retire(dat, self.tree(mentions={1952: 1}))
        self.assertEqual([entry['tech_id'] for entry in changed], [0])
        self.assertIn('index the mod uses for another', ' '.join(changed[0]['why']))

    def test_a_mixed_enabler_that_also_grants_mod_content_is_left_alone(self):
        """Only a technology that enables *nothing but* leaked units goes."""
        tech = enable_tech('Two units (make avail)', -1, 2703)
        tech.effect_commands.append(SimpleNamespace(type=2, a=232, b=1, c=-1, d=0.0))
        dat = self.build_dat([tech])
        dat.effects[0].effect_commands = list(tech.effect_commands)
        changed = self.retire(dat, self.tree(named_units={232}, mentions={2703: 5}))
        self.assertEqual(changed, [])


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
