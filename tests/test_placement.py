"""Placement rules: moving entries must never duplicate or lose them."""

import sys
import unittest
import dataclasses
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.uplift import (  # noqa: E402
    _displacement_slots, _permute_owned, _place_onto_target, free_slots,
    capture_string_ids, inherit_string_ids, inherit_worker_tasks,
    introduced_by_patch, resolve_placement, resolved_maps, worker_rows)
from aoe2_uplift import lineage, plan as plan_module  # noqa: E402
from aoe2_uplift import jsondata  # noqa: E402
from aoe2_uplift import refs  # noqa: E402
from aoe2_uplift import verify  # noqa: E402
from types import SimpleNamespace  # noqa: E402


class PermuteOwnedTest(unittest.TestCase):
    def test_moved_entry_is_not_left_behind(self):
        """Regression: a space the mod owns used to duplicate every moved entry.

        Source and destination are the same list, so writing entry X to its new
        slot while X still sits at its old slot left it in two places, and the
        self-index pass then wrote the wrong id onto the shared object.
        """
        container = ['a', 'b', 'c', 'd', 'e', 'f']
        placed, collisions, overflowing, kept, unplaced = _permute_owned(
            container, {1: 3, 3: 1}, allows_empty=True)
        self.assertEqual(container, ['a', 'd', 'c', 'b', 'e', 'f'])
        self.assertEqual(collisions, [])
        self.assertEqual(overflowing, [])
        self.assertEqual(len(placed), 2)
        self.assertEqual(kept, [0, 2, 4, 5])
        self.assertEqual(unplaced, [])

    def test_shift_grows_the_array_without_duplicates(self):
        container = [0, 1, 2, 3]
        mapping = {index: index + 2 for index in range(4)}
        placed, _, overflowing, _, unplaced = _permute_owned(
            container, mapping, allows_empty=True)
        self.assertEqual(container, [None, None, 0, 1, 2, 3])
        self.assertEqual(len(placed), 4)
        self.assertEqual(overflowing, [])
        self.assertEqual(unplaced, [])

    def test_array_that_cannot_hold_empty_slots_is_not_grown(self):
        container = ['a', 'b']
        placed, _, overflowing, _, _ = _permute_owned(
            container, {0: 0, 1: 5}, allows_empty=False)
        self.assertEqual(container, ['a', 'b'])
        self.assertEqual(overflowing, [1])
        self.assertEqual(len(placed), 1)

    def test_collision_keeps_the_first_claim(self):
        container = ['a', 'b', 'c']
        placed, collisions, _, _, unplaced = _permute_owned(
            container, {0: 2, 1: 2}, allows_empty=True)
        self.assertEqual(collisions, [2])
        self.assertEqual(container[2], 'a')
        self.assertIn(1, unplaced)


class PlaceOntoTargetTest(unittest.TestCase):
    def test_unclaimed_slots_keep_the_patch_entries(self):
        destination = ['patch0', 'patch1', 'patch2', 'patch3']
        source = ['mod0', None]
        placed, collisions, overflowing, kept, unplaced, _ = _place_onto_target(
            destination, source, {0: 1}, allows_empty=True)
        self.assertEqual(destination, ['patch0', 'mod0', 'patch2', 'patch3'])
        self.assertEqual(collisions, [])
        self.assertEqual(overflowing, [])
        self.assertEqual(len(placed), 1)
        self.assertEqual(kept, [])
        self.assertEqual(unplaced, [])

    def test_unmapped_mod_entries_are_kept_rather_than_dropped(self):
        """A mod's own content must survive a lift, not vanish silently."""
        destination = ['patch0', 'patch1', 'patch2', 'patch3']
        source = ['mod0', 'mod1', 'mod2', 'mod3']
        placed, _, _, kept, unplaced, _ = _place_onto_target(
            destination, source, {0: 0}, allows_empty=True)
        self.assertEqual(destination, ['mod0', 'mod1', 'mod2', 'mod3'])
        self.assertEqual(kept, [1, 2, 3])
        self.assertEqual(unplaced, [])

    def test_dropped_entries_are_not_resurrected(self):
        destination = ['patch0', 'patch1']
        source = ['mod0', 'mod1']
        placed, _, _, kept, unplaced, _ = _place_onto_target(
            destination, source, {0: 0}, allows_empty=True,
            dropped=frozenset({1}))
        self.assertEqual(destination, ['mod0', 'patch1'])
        self.assertEqual(kept, [])
        self.assertEqual(unplaced, [])
        self.assertEqual(len(placed), 1)

    def test_overflow_is_reported_not_silently_dropped(self):
        destination = ['patch0']
        destination[0] = 'patch0'
        placed, _, overflowing, _, unplaced, _ = _place_onto_target(
            destination, ['mod0'], {0: 5}, allows_empty=False)
        self.assertEqual(overflowing, [0])
        self.assertEqual(placed, [])
        self.assertEqual(unplaced, [])

    def test_missing_source_entries_are_skipped(self):
        destination = ['patch0', 'patch1']
        placed, _, overflowing, _, _, _ = _place_onto_target(
            destination, [None], {0: 0}, allows_empty=True)
        self.assertEqual(placed, [])
        self.assertEqual(overflowing, [])
        self.assertEqual(destination[0], 'patch0')

    def test_a_pinned_target_beats_the_lineage_to_the_slot(self):
        """The author's decision is not outvoted by an inferred placement.

        Both entries want slot 1; the plan pinned the second one there, so it
        must land there and the other entry is the one reported as displaced.
        """
        destination = ['patch0', 'patch1']
        placed, collisions, _, _, unplaced, _ = _place_onto_target(
            destination, ['inferred', 'pinned'], {0: 1, 1: 1},
            allows_empty=False, priority=frozenset({1}))
        self.assertEqual(destination[1], 'pinned')
        self.assertEqual([entry for entry, _ in placed], ['pinned'])
        self.assertEqual(collisions, [1])
        self.assertEqual(unplaced, [0])

    def test_a_pin_that_cannot_be_honoured_is_reported(self):
        destination = ['patch0']
        placed, _, overflowing, _, _, _ = _place_onto_target(
            destination, ['mod0'], {0: 9}, allows_empty=False,
            priority=frozenset({0}))
        self.assertEqual(overflowing, [0])
        self.assertEqual(placed, [])


class PatchContentTest(unittest.TestCase):
    """The patch's own additions keep their IDs; guesses move out of the way."""

    def test_a_guess_does_not_take_a_patch_introduced_slot(self):
        """Regression: Rome at War's own units sat on the Three Kingdoms units.

        The mod was written before those units existed, so the lineage only
        guessed at the IDs; taking them turned the trees and neutral animals a
        map places by ID into whatever the mod happened to have there.
        """
        destination = ['patch0', 'patch1', 'patch2', None]
        source = ['mod0']
        mapping = {0: 1}
        protected = frozenset({1})
        slots = _displacement_slots([destination], [source], mapping, protected)
        self.assertEqual(slots, {0: 3})
        placed, _, _, _, unplaced, displaced = _place_onto_target(
            destination, source, mapping, allows_empty=True, slots=slots)
        self.assertEqual(destination, ['patch0', 'patch1', 'patch2', 'mod0'])
        self.assertEqual(displaced, [0])
        self.assertEqual(unplaced, [])
        self.assertEqual([slot for _, slot in placed], [3])

    def test_an_unmapped_entry_is_moved_off_a_patch_introduced_slot(self):
        destination = ['patch0', 'patch1', None]
        source = ['mod0', 'mod1']
        protected = frozenset({1})
        slots = _displacement_slots([destination], [source], {}, protected)
        self.assertEqual(slots, {1: 2})
        placed, _, _, kept, _, displaced = _place_onto_target(
            destination, source, {}, allows_empty=True, slots=slots)
        self.assertEqual(destination, ['mod0', 'patch1', 'mod1'])
        self.assertEqual(kept, [0])
        self.assertEqual(displaced, [1])

    def test_a_pin_still_outranks_the_patch_introduced_slot(self):
        destination = ['patch0', 'patch1', None]
        source = ['mod0']
        placed, _, _, _, _, displaced = _place_onto_target(
            destination, source, {0: 1}, allows_empty=True,
            priority=frozenset({0}))
        self.assertEqual(destination[1], 'mod0')
        self.assertEqual(displaced, [])
        self.assertEqual([slot for _, slot in placed], [1])

    def test_only_slots_empty_in_every_table_are_free(self):
        """One ID space across several tables: a hole has to be a hole in all."""
        tables = [['a', None, 'c'], [None, 'b', 'c']]
        self.assertEqual(free_slots(tables), [])
        tables = [['a', None, 'c'], ['x', None, 'c']]
        self.assertEqual(free_slots(tables), [1])

    def test_entries_beyond_every_table_are_free_too(self):
        tables = [['a', 'b'], ['a', 'b']]
        slots = _displacement_slots(tables, [['x', 'y']], {}, frozenset({1}))
        self.assertEqual(slots, {1: 2})

    def test_what_the_patch_introduced_is_what_the_base_never_had(self):
        def unit(name):
            return SimpleNamespace(name=name, type=1)

        class Fake:
            def __init__(self, entries):
                self._entries = entries

            def entries(self, space):
                return self._entries if space == 'unit' else []

        context = SimpleNamespace(
            base=Fake([unit('ARCHR'), unit('KNGHT')]),
            target=Fake([unit('ARCHR'), unit('TREEOAK'), unit('KNGHT')]))
        self.assertEqual(introduced_by_patch(context, 'unit'), frozenset({1}))


class ResolvePlacementTest(unittest.TestCase):
    """The displacement has to be in the resolution, not only in the arrays.

    The reference rewrite and the side-data remap read the *mapping*: a mod's
    own reference to an entry it had to move has to end up pointing at where
    that entry went, not at the patch's entry that pushed it out of the way.
    """

    def _unit(self, name):
        return SimpleNamespace(name=name, type=1)

    def _dat(self, units):
        civs = [SimpleNamespace(units=list(units), name='Civ')]
        dat = SimpleNamespace(
            civs=civs,
            graphics=[], sounds=[], techs=[], effects=[],
            terrain_restrictions=[], player_colours=[], unit_headers=[],
            terrain_block=SimpleNamespace(terrains=[]))
        dat.entries = lambda space: (civs[0].units if space == 'unit'
                                     else civs if space == 'civ' else [])
        return dat

    def _context(self):
        # The base has a unit the patch dropped; the mod reworked it. The
        # lineage can only place it by inference, and the slot it lands on is
        # one the patch gave to a tree.
        base_units = [self._unit('ARCHR'), self._unit('GHOST'),
                      self._unit('KNGHT')]
        target_units = [self._unit('ARCHR'), self._unit('TREEOAK'),
                        self._unit('KNGHT'), None]
        source_units = [self._unit('ARCHR'), self._unit('MYLEGION'),
                        self._unit('KNGHT')]

        def dataset(units):
            dat = self._dat(units)
            return SimpleNamespace(dat=dat, entries=dat.entries)

        target = dataset(target_units)
        return SimpleNamespace(
            base=dataset(base_units),
            target=target,
            source=dataset(source_units),
            lineages={'unit': lineage.compute('unit', base_units, target_units)},
            target_length=len(target_units))

    def test_the_mapping_sends_a_displaced_entry_to_where_it_went(self):
        context = self._context()
        plan = plan_module.Plan.blank('source', 'target')
        resolved = resolve_placement(context, plan)
        # The mod's second unit has no anchor: guessed at slot 1, which holds a
        # tree the patch added, so it moves to the first free slot (3).
        self.assertEqual(resolved['unit'].mapping[1], 3)
        self.assertEqual(resolved['unit'].displaced, {1: 3})
        # The same table is what rewrites references and side data.
        self.assertEqual(resolved_maps(context, plan)['unit'][1], 3)


class CivEffectIndexTest(unittest.TestCase):
    """`Civ.tech_tree_id` and `team_bonus_id` index effects, not technologies.

    Regression: remapping them through the tech table left the ids in range
    often enough to pass every other check, while the civ pointed at an
    unrelated effect - or, in the uplifted Han's case, past the end of the
    effects table altogether.
    """

    def test_the_reference_table_says_effect(self):
        self.assertEqual(refs.FIELD_REFS[('Civ', 'tech_tree_id')], 'effect')
        self.assertEqual(refs.FIELD_REFS[('Civ', 'team_bonus_id')], 'effect')

    def _dat(self, effects, civs):
        return SimpleNamespace(effects=effects, civs=civs)

    def _civ(self, name, tech_tree_id, team_bonus_id=-1, player_type=1):
        return SimpleNamespace(name=name, tech_tree_id=tech_tree_id,
                               team_bonus_id=team_bonus_id,
                               player_type=player_type)

    def _effect(self, name, commands):
        return SimpleNamespace(name=name,
                               effect_commands=[object()] * commands)

    def test_a_tree_effect_past_the_end_the_table_is_named(self):
        dat = self._dat([self._effect('Gaia Tech Tree', 0)],
                        [self._civ('Han', 1771)])
        problems = verify.civ_effect_indexes(dat)
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0]['civ'], 'Han')
        self.assertEqual(problems[0]['field'], 'tech_tree_id')
        self.assertIn('past the end', problems[0]['problem'])
        self.assertIn('1 entries', problems[0]['problem'])

    def test_a_degenerate_tree_effect_is_named(self):
        dat = self._dat([self._effect('Somebody Else', 1),
                         self._effect('Own Tree', 52)],
                        [self._civ('Gupta', 0, team_bonus_id=1)])
        problems = verify.civ_effect_indexes(dat)
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0]['civ'], 'Gupta')
        self.assertIn('1 command(s)', problems[0]['problem'])

    def test_a_nature_civilization_with_no_tree_is_not_reported(self):
        dat = self._dat([self._effect('Gaia Tech Tree', 0)],
                        [self._civ('Gaia', 0, player_type=2)])
        self.assertEqual(verify.civ_effect_indexes(dat), [])

    def test_a_small_team_bonus_is_not_reported(self):
        # Measured: the game ships team-bonus effects with no commands at all
        # (Berbers, Incas, Italians, Slavs), so size says nothing there.
        dat = self._dat([self._effect('Own Tree', 52),
                         self._effect('Team bonus', 0)],
                        [self._civ('Dacians', 0, team_bonus_id=1)])
        self.assertEqual(verify.civ_effect_indexes(dat), [])


class EraDataTest(unittest.TestCase):
    """The era file names technologies; the uplift may have replaced them."""

    def _document(self):
        return [
            {'Name': 'base', 'Ages': [{'NameId': 4201}]},
            {'Name': 'antiquity',
             'Ages': [{'NameId': 407084}],
             'EraExclusiveTechs': [1136, 1137, 1138],
             'TechDisplayOverrides': [
                 {'TechId': 1136, 'NameId': 407070},
                 {'TechId': 1332, 'NameId': 405160}]},
        ]

    def test_a_civ_set_the_mod_uses_loses_its_era_exclusive_list(self):
        document = self._document()
        removed, notes = jsondata.prune_eras(document,
                                             {'antiquity'}, {1332})
        self.assertEqual(removed, 4)
        antiquity = document[1]
        self.assertNotIn('EraExclusiveTechs', antiquity)
        self.assertEqual([entry['TechId'] for entry in
                          antiquity['TechDisplayOverrides']], [1136])
        self.assertEqual(len(notes), 2)
        # The game's own era set is untouched: nothing of the mod uses it.
        self.assertEqual(document[0], {'Name': 'base',
                                       'Ages': [{'NameId': 4201}]})

    def test_nothing_is_pruned_when_nothing_was_replaced(self):
        document = self._document()
        removed, notes = jsondata.prune_eras(document, set(), set())
        self.assertEqual((removed, notes), (0, []))
        self.assertIn('EraExclusiveTechs', document[1])

    def test_object_replacements_naming_a_replaced_unit_are_dropped(self):
        document = {'objects': [
            {'name': 'Villager', 'object_id': 83,
             'object_override': {'replacement_object': 293}},
            {'name': 'Dock', 'object_id': 45,
             'object_override': {'replacement_object': 2172}},
        ]}
        removed, notes = jsondata.prune_replacements(document, {2172})
        self.assertEqual(removed, 1)
        self.assertEqual([entry['name'] for entry in document['objects']],
                         ['Villager'])
        self.assertEqual(len(notes), 1)

    def test_a_unit_prerequisite_follows_the_unit_map(self):
        # An upgrade node requires its base *unit*; the key-based schema names
        # one space for `Prerequisite IDs`, and the types list says which.
        document = {'civ_techs_units': [
            {'Name': 'Elite Mounted Skirmisher', 'Node ID': 2468,
             'Prerequisite IDs': [2466, 0, 0, 0, 0],
             'Prerequisite Types': ['Unit', 'None', 'None', 'None', 'None']},
            {'Name': 'Marksmanship', 'Node ID': 473,
             'Prerequisite IDs': [437],
             'Prerequisite Types': ['Tech']},
        ]}
        changed = jsondata.remap_prerequisite_ids(
            document, {'unit': {2466: 3274}, 'tech': {437: 1104}})
        self.assertEqual(changed, 2)
        groups = document['civ_techs_units']
        self.assertEqual(groups[0]['Prerequisite IDs'][0], 3274)
        self.assertEqual(groups[1]['Prerequisite IDs'], [1104])


class WorkerTaskTest(unittest.TestCase):
    """Worker capabilities are task rows; the patch's new content needs them."""

    def _task(self, action, unit_id, resource=0):
        return SimpleNamespace(action_type=action, unit_id=unit_id,
                               resource_in=resource, resource_out=0,
                               class_id=-1, task_type=1)

    def _unit(self, index, name, tasks):
        return SimpleNamespace(
            id=index, name=name, bird=SimpleNamespace(tasks=list(tasks)))

    def test_the_patchs_row_is_added_where_the_worker_lacks_it(self):
        # The mod's villager hunts; the patch added unit 2592 to the game's
        # villager. The row is inherited, and only because the villager already
        # does that kind of action.
        villager = self._unit(83, 'VMBAS', [self._task(110, 126)])
        deer = self._unit(65, 'DEER', [self._task(7, -1)])
        dat = SimpleNamespace(civs=[SimpleNamespace(units=[villager, deer])])
        # Rows are keyed by the ID the unit occupies - the slot, not `id`.
        rows = {0: [self._task(110, 2592), self._task(5, 999)],
                1: [self._task(110, 2592)]}
        report = inherit_worker_tasks(dat, rows)
        self.assertEqual(report['rows'], 1)
        self.assertEqual([task.unit_id for task in villager.bird.tasks],
                         [126, 2592])
        self.assertEqual([task.unit_id for task in deer.bird.tasks], [-1])

    def test_a_row_the_worker_already_has_is_not_added_twice(self):
        villager = self._unit(83, 'VMBAS', [self._task(110, 2592)])
        dat = SimpleNamespace(civs=[SimpleNamespace(units=[villager])])
        report = inherit_worker_tasks(dat, {0: [self._task(110, 2592)]})
        self.assertEqual(report['rows'], 0)
        self.assertEqual(len(villager.bird.tasks), 1)

    def test_a_class_row_is_judged_separately_from_a_unit_row(self):
        # A class-wide gathering row (unit -1, class 65) is not the same row as
        # a unit-specific one, so the worker keeps both.
        class_row = SimpleNamespace(action_type=110, unit_id=-1, class_id=65,
                                    resource_in=3, resource_out=3, task_type=1)
        villager = self._unit(83, 'VMBAS', [self._task(110, 2592)])
        dat = SimpleNamespace(civs=[SimpleNamespace(units=[villager])])
        report = inherit_worker_tasks(dat, {0: [class_row]})
        self.assertEqual(report['rows'], 1)
        self.assertEqual([task.class_id for task in villager.bird.tasks],
                         [-1, 65])

    def test_a_worker_the_lineage_moved_is_recognised_by_its_slot(self):
        # Regression: a placed entry still carries the id it had in the mod until
        # the self-index pass runs, so matching on `id` skipped every worker the
        # lineage moved - 315 rows on the Rome at War build.
        moved = self._unit(1890, 'VFHER', [self._task(5, 2769)])
        dat = SimpleNamespace(civs=[SimpleNamespace(units=[None, moved])])
        report = inherit_worker_tasks(dat, {1: [self._task(5, 1893)]})
        self.assertEqual(report['rows'], 1)
        self.assertEqual([task.unit_id for task in moved.bird.tasks],
                         [2769, 1893])

    def test_collected_rows_are_snapshots_not_references(self):
        # Regression: the collected rows were the game's own task objects, and
        # the reference rewrite mutates those in place once the entries are
        # placed - so by the time a row was added it matched what was already
        # there and was skipped as a duplicate (315 rows on the Rome at War
        # build). The snapshot has to be a copy.
        source_task = self._task(5, 1897)
        unit = SimpleNamespace(id=1891, name='VFHER',
                               bird=SimpleNamespace(tasks=[source_task]))
        dat = SimpleNamespace(civs=[SimpleNamespace(units=[None, unit])])
        context = SimpleNamespace(target=SimpleNamespace(dat=dat))
        rows = worker_rows(context, {1897})
        self.assertEqual(len(rows[1]), 1)
        source_task.unit_id = 2769          # the remap rewrites it in place
        self.assertEqual(rows[1][0].unit_id, 1897)


class StringIdInheritTest(unittest.TestCase):
    """A patch that renumbers key-value ids leaves carried entries unnamed.

    15 units in the Rome at War build - the hero names, moved from 5xxx to
    21xxx - pointed at ids the patch had stopped using, while the game's own
    copy of the same entry named itself correctly.
    """

    def _unit(self, name, name_id, kind=70, help_id=0):
        return SimpleNamespace(id=0, name=name, type=kind,
                               language_dll_name=name_id,
                               language_dll_creation=0,
                               language_dll_help=help_id,
                               language_dll_hotkey_text=0)

    def _dat(self, units):
        return SimpleNamespace(civs=[SimpleNamespace(units=list(units))],
                               techs=[])

    def test_a_dead_name_id_takes_the_patchs_id_for_the_same_entry(self):
        target = self._dat([self._unit('DWOLF', 21316)])
        mod = self._dat([self._unit('DWOLF', 5553)])
        report = inherit_string_ids(mod, capture_string_ids(target),
                                    {5553: {'Dire Wolf'}},
                                    {21316: {'Dire Wolf'}}, {21316})
        self.assertEqual(mod.civs[0].units[0].language_dll_name, 21316)
        self.assertEqual(report['fields'], {'unit': 1})
        self.assertEqual(report['entries'], 1)

    def test_a_name_the_mod_itself_defines_is_left_alone(self):
        target = self._dat([self._unit('DWOLF', 21316)])
        mod = self._dat([self._unit('DWOLF', 5553)])
        report = inherit_string_ids(mod, capture_string_ids(target),
                                    {5553: {'Dire Wolf'}},
                                    {21316: {'Dire Wolf'}}, {5553, 21316})
        self.assertEqual(mod.civs[0].units[0].language_dll_name, 5553)
        self.assertEqual(report['fields'], {})

    def test_an_entry_the_lineage_moved_is_not_matched_to_another_unit(self):
        target = self._dat([self._unit('DWOLF', 21316)])
        mod = self._dat([self._unit('BROWOLF', 5553)])
        report = inherit_string_ids(mod, capture_string_ids(target),
                                    {5553: {'Dire Wolf'}},
                                    {21316: {'Dire Wolf'}}, {21316})
        self.assertEqual(mod.civs[0].units[0].language_dll_name, 5553)
        self.assertEqual(report['fields'], {})

    def test_an_id_that_was_dead_on_the_base_patch_is_left_alone(self):
        # The mod named an id its own patch level had no text for either, so
        # there is no evidence the text moved - filling it in would invent it.
        target = self._dat([self._unit('DWOLF', 21316)])
        mod = self._dat([self._unit('DWOLF', 5553)])
        report = inherit_string_ids(mod, capture_string_ids(target), {},
                                    {21316: {'Dire Wolf'}}, {21316})
        self.assertEqual(mod.civs[0].units[0].language_dll_name, 5553)
        self.assertEqual(report['fields'], {})
        self.assertEqual(report['left_as_the_mod_had_them'], 1)

    def test_a_different_text_is_not_a_renumbering(self):
        target = self._dat([self._unit('DWOLF', 21316)])
        mod = self._dat([self._unit('DWOLF', 5553)])
        report = inherit_string_ids(mod, capture_string_ids(target),
                                    {5553: {'Wolf', 'Lobo Feroz'}},
                                    {21316: {'Dire Wolf', 'Lobo Terrível'}},
                                    {21316})
        self.assertEqual(mod.civs[0].units[0].language_dll_name, 5553)
        self.assertEqual(report['fields'], {})


class PatchEntryRemapTest(unittest.TestCase):
    """The patch's own entries keep the patch's ids through the remap.

    Regression: with the mod's civilizations in place, the whole civilization
    object was remapped, so every unit table was walked - including the entries
    the patch contributed. 406 of them lost their standing graphic to the mod's
    displaced content (the luscious bamboo tree stood on a Tholos and died into
    the mod's herder).
    """

    # `iter_refs` resolves field references by class *name*, so the fixtures
    # carry the names the real DAT classes do.
    @dataclasses.dataclass
    class Unit:
        name: str = 'FLBAM'
        type: int = 15
        standing_graphic: tuple = (12770, -1)

    @dataclasses.dataclass
    class Civ:
        name: str = 'Civ'
        tech_tree_id: int = 5
        units: list = dataclasses.field(default_factory=list)

    def _civ(self):
        unit = self.Unit()
        return self.Civ(units=[unit]), unit

    def test_the_patchs_unit_table_is_left_out_of_the_walk(self):
        civ, unit = self._civ()
        applied = refs.apply_remap(
            civ, {'graphic': {12770: 22155}, 'effect': {5: 900}},
            frozenset({('Civ', 'units')}))
        self.assertEqual(unit.standing_graphic, (12770, -1))
        self.assertEqual(civ.tech_tree_id, 900)
        self.assertEqual(applied, 1)

    def test_without_the_skip_the_table_is_walked_too(self):
        civ, unit = self._civ()
        applied = refs.apply_remap(
            civ, {'graphic': {12770: 22155}, 'effect': {5: 900}})
        self.assertEqual(unit.standing_graphic, (22155, -1))
        self.assertEqual(civ.tech_tree_id, 900)
        self.assertEqual(applied, 2)


class ContentKeptTest(unittest.TestCase):
    """The check the uplift now runs on itself, and the probe runs on a build."""

    def _unit(self, name):
        return SimpleNamespace(name=name, type=1)

    def _dat(self, units):
        return SimpleNamespace(
            civs=[SimpleNamespace(units=list(units), name='TestCiv')],
            graphics=[], sounds=[], techs=[], effects=[],
            terrain_restrictions=[], player_colours=[], unit_headers=[],
            terrain_block=SimpleNamespace(terrains=[]))

    def test_an_entry_that_moved_is_not_lost(self):
        before = self._dat([self._unit('ARCHR'), None])
        snapshot = verify.content_snapshot(before)
        after = self._dat([None, self._unit('ARCHR')])
        self.assertEqual(verify.lost_since(snapshot, after).total, 0)

    def test_an_entry_that_vanished_is_reported_with_its_name(self):
        before = self._dat([self._unit('TREEOAK'), self._unit('ARCHR')])
        snapshot = verify.content_snapshot(before)
        after = self._dat([None, self._unit('ARCHR')])
        lost = verify.lost_since(snapshot, after)
        self.assertEqual(lost.total, 1)
        self.assertEqual(lost.missing['unit'][0][0], ('TREEOAK', 1))
        self.assertIn('TREEOAK', lost.summary())

    def test_a_space_the_plan_owns_is_skipped(self):
        before = self._dat([self._unit('TREEOAK')])
        snapshot = verify.content_snapshot(before, skip=('civ',))
        after = self._dat([])
        self.assertEqual(verify.lost_since(snapshot, after,
                                          skip=('unit',)).total, 0)

    def test_an_entry_that_moved_is_lost_when_the_id_is_the_address(self):
        before = self._dat([self._unit('TREEOAK'), None])
        snapshot = verify.content_snapshot(before)
        after = self._dat([None, self._unit('TREEOAK')])
        self.assertEqual(verify.lost_since(snapshot, after).total, 0)
        moved = verify.lost_since(snapshot, after, in_place=True)
        self.assertEqual(moved.total, 1)
        self.assertEqual(moved.missing['unit'][0][0], ('TREEOAK', 1))


class PlaceSpacePinRegressionTest(unittest.TestCase):
    """Regressions for `_place_space` failed-pin accounting and `Version` ordering."""

    def test_failed_pin_is_kept_in_unplaced_and_not_confused_with_dest_collision(self):
        from aoe2_uplift.uplift import SpaceOutcome, _place_space

        # Space `tech` cannot hold empty slots (allows_empty=False).
        # Source tech 0 is pinned to slot 1 (succeeds).
        # Source tech 1 is pinned to slot 99 (overflows -> pinned_failed & unplaced).
        # Source tech 2 is unpinned and mapped to slot 1 (collides on dest slot 1;
        # dest slot 1 must NOT falsely mark source tech 1 as a collision loser
        # or mark source tech 0 as failed!).
        target_dat = SimpleNamespace(techs=['t0', 't1'])
        source_dat = SimpleNamespace(techs=['m0', 'm1', 'm2'])
        context = SimpleNamespace(source=SimpleNamespace(dat=source_dat))
        resolution = plan_module.ResolvedSpace(
            space='tech',
            policy='follow',
            mapping={0: 1, 1: 99, 2: 1},
            dropped=set(),
            inferred=set(),
            pinned={0, 1},
        )
        outcome = SpaceOutcome(space='tech', policy='follow')
        roots: list = []
        _place_space(target_dat, context, 'tech', resolution, outcome, roots)
        self.assertEqual(outcome.pinned_failed, [1])
        self.assertIn(1, outcome.unplaced)
        self.assertIn(2, outcome.unplaced)
        self.assertNotIn(0, outcome.pinned_failed)
        self.assertNotIn(1, resolution.mapping)
        self.assertEqual(resolution.mapping.get(0), 1)
        self.assertEqual(target_dat.techs[1], 'm0')

    def test_genieutils_version_ordering_is_numeric_not_lexicographic(self):
        from genieutils.versions import Version, _version_key

        self.assertLess(_version_key('UNDEFINED'), _version_key('VER 7.1'))
        self.assertLess(_version_key('VER 7.8'), _version_key('VER 8.4'))
        self.assertLess(_version_key('VER 8.9'), _version_key('VER 8.10'))
        self.assertLess(Version.VER_88, Version.VER_89)

    def test_validate_build_declared_ids_respects_polymorphic_tech_tree_nodes(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        import validate_build

        doc = {'civ_techs_units': [{
            'Node Type': 'Research',
            'Node ID': 200,
            'Link Node Type': 'Research',
            'Link ID': 199,
            'Prerequisite IDs': [4, 201, 0],
            'Prerequisite Types': ['Unit', 'Tech', 'None'],
        }]}
        found = validate_build.declared_ids(
            doc, jsondata.keys_for('CivTechTrees/*.json'))
        pairs = {(space, val) for space, val, _ in found}
        self.assertIn(('tech', 200), pairs)
        self.assertIn(('tech', 199), pairs)
        self.assertIn(('unit', 4), pairs)
        self.assertIn(('tech', 201), pairs)
        self.assertNotIn(('tech', 0), pairs)

    def test_unit_nothing_trait_piece_remaps_nonzero_and_preserves_zero_sentinel(self):
        @dataclasses.dataclass
        class Unit:
            name: str
            nothing: int

        juggernaut = Unit(name='CANGA', nothing=1885)
        unused = Unit(name='ARCHR', nothing=0)
        negative = Unit(name='SHIP', nothing=-1)
        changed = refs.apply_remap(
            [juggernaut, unused, negative],
            {'unit': {0: 999, 1885: 2675}},
        )
        self.assertEqual(changed, 1)
        self.assertEqual(juggernaut.nothing, 2675)
        self.assertEqual(unused.nothing, 0)
        self.assertEqual(negative.nothing, -1)

    def test_place_units_clears_leftover_target_records_on_partial_civ_slots(self):
        """Regression: Gaia-only mod units kept/placed over all-civ target slots.

        Leaving target's `type=80` Building in civs 1..N while Gaia holds a
        mod `type=10` EyeCandy (slots 2037/2039) crashes the Scenario Editor
        on load. `_place_units` must clear unclaimed civs to `None` so every
        slot matches the source's per-civ presence and has a single `Unit.type`.
        """
        from aoe2_uplift.uplift import SpaceOutcome, _place_units, ownership_entries

        gaia_eyecandy = SimpleNamespace(name='Amphora', type=10)
        target_bridge_0 = SimpleNamespace(name='Bridge Piece End 1x1', type=80)
        target_bridge_1 = SimpleNamespace(name='Bridge Piece End 1x1', type=80)
        target_bridge_2 = SimpleNamespace(name='Bridge Piece End 1x1', type=80)
        shared_archer_0 = SimpleNamespace(name='ARCHR', type=70)
        shared_archer_1 = SimpleNamespace(name='ARCHR', type=70)
        shared_archer_2 = SimpleNamespace(name='ARCHR', type=70)

        source_dat = SimpleNamespace(civs=[
            SimpleNamespace(name='GAIA', units=[shared_archer_0, gaia_eyecandy]),
            SimpleNamespace(name='Rome', units=[shared_archer_1, None]),
            SimpleNamespace(name='Greece', units=[shared_archer_2, None]),
        ])
        target_units = [
            [SimpleNamespace(name='ARCHR', type=70), target_bridge_0],
            [SimpleNamespace(name='ARCHR', type=70), target_bridge_1],
            [SimpleNamespace(name='ARCHR', type=70), target_bridge_2],
        ]
        dat = SimpleNamespace(civs=[
            SimpleNamespace(name='GAIA', units=[]),
            SimpleNamespace(name='Rome', units=[]),
            SimpleNamespace(name='Greece', units=[]),
        ])
        context = SimpleNamespace(source=SimpleNamespace(dat=source_dat))
        resolution = plan_module.ResolvedSpace(
            space='unit',
            policy='follow',
            mapping={0: 0},
            dropped=set(),
            inferred=set(),
            pinned=set(),
        )
        outcome = SpaceOutcome(space='unit', policy='follow')
        roots: list = []

        state = _place_units(
            dat, context, resolution, outcome, roots,
            owned=True, target_unit_length=2, target_units=target_units)

        self.assertIs(dat.civs[0].units[1], gaia_eyecandy)
        self.assertIsNone(dat.civs[1].units[1])
        self.assertIsNone(dat.civs[2].units[1])
        self.assertEqual(verify.cross_civ_unit_type_mismatches(dat), [])

        by_slot = {e['destination_unit_id']: e for e in ownership_entries(state)}
        self.assertEqual(by_slot[1]['default_owner'], 'raw')
        self.assertEqual(by_slot[1]['records'], 1)
        self.assertEqual(by_slot[1]['empty_civs'], [1, 2])
        self.assertNotIn('target_owned_civs', by_slot[1])

    def test_verify_flags_cross_civ_unit_type_mismatch(self):
        dat = SimpleNamespace(
            civs=[
                SimpleNamespace(
                    name='GAIA', tech_tree_id=-1, team_bonus_id=-1, player_type=0,
                    units=[SimpleNamespace(id=0, name='Amphora', type=10)]),
                SimpleNamespace(
                    name='Rome', tech_tree_id=-1, team_bonus_id=-1, player_type=1,
                    units=[SimpleNamespace(id=0, name='Bridge Piece', type=80)]),
            ],
            graphics=[], sounds=[], techs=[], effects=[],
            terrain_restrictions=[], player_colours=[], unit_headers=[],
            terrain_block=SimpleNamespace(terrains=[]),
        )
        report = verify.verify_dat(dat)
        self.assertFalse(report.ok)
        self.assertEqual(len(report.unit_type_mismatches), 1)
        self.assertEqual(report.unit_type_mismatches[0]['slot'], 0)
        self.assertEqual(sorted(report.unit_type_mismatches[0]['types']), [10, 80])
        self.assertIn('cross-civ unit type mismatches: 1', report.summary())


if __name__ == '__main__':
    unittest.main(verbosity=2)
