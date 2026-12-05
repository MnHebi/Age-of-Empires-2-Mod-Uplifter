"""Side-data reading, repair, remapping and tech-tree layout conversion."""

import json
import itertools
import os
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

#: The system temp directory is outside the workspace sandbox here, so scratch
#: directories are created inside the repository and cleaned up best-effort.
SCRATCH = ROOT / 'data' / 'scratch'
_COUNTER = itertools.count()


class ScratchCase(unittest.TestCase):
    """Base class giving each test an empty scratch directory."""

    folder: Path

    def setUp(self) -> None:
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.folder = SCRATCH / f'case-{os.getpid()}-{next(_COUNTER)}'
        self.folder.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)


#: The defect a shipped mod actually has: the first member's object is closed
#: early and the following members are not comma separated.
MALFORMED = """{
  "Cavalry": [
  {
    "Name": "Scout",
    "ID": 448
  } ]
}

  "CavalryArchers": [
  {
    "Name": "Mangudai",
    "ID": 11
  } ]

  "Monks": [
  {
    "Name": "Monk",
    "ID": 125
  } ]
}
"""


class RepairTest(ScratchCase):
    def test_reads_members_that_lack_separators(self):
        path = self.folder / 'unitcategories.json'
        path.write_text(MALFORMED, encoding='utf-8')
        document, issues = jsondata.load_json(path)
        self.assertEqual(list(document), ['Cavalry', 'CavalryArchers', 'Monks'])
        self.assertEqual(document['Monks'][0]['ID'], 125)
        self.assertTrue(issues, 'the repair should be reported, not silent')

    def test_well_formed_files_report_nothing(self):
        path = self.folder / 'unitcategories.json'
        path.write_text(json.dumps({'Cavalry': [{'Name': 'x', 'ID': 1}]}),
                        encoding='utf-8')
        document, issues = jsondata.load_json(path)
        self.assertEqual(document['Cavalry'][0]['ID'], 1)
        self.assertEqual(issues, [])


class RemapTest(unittest.TestCase):
    def test_remaps_declared_keys_only(self):
        document = {
            'drop_site_list': [
                {'building_id': 109, 'worker_object_group': 4,
                 'target_list': [{'object_group': 9, 'attribute_type': 15}]},
            ],
        }
        changed = jsondata.remap_document(
            document, jsondata.keys_for('dropsites.json'), {'unit': {109: 500}})
        self.assertEqual(changed, 1)
        self.assertEqual(document['drop_site_list'][0]['building_id'], 500)
        # object_group is a class id, not a unit id, and must survive.
        self.assertEqual(
            document['drop_site_list'][0]['target_list'][0]['object_group'], 9)

    def test_remaps_lists_of_ids(self):
        document = {'LinkedTechs': [{'NameId': 424001, 'StartingTech': 1215,
                                     'Techs': [1110, 1111]}]}
        changed = jsondata.remap_document(
            document, jsondata.keys_for('linkedTechs.json'),
            {'tech': {1215: 1216, 1110: 1111, 1111: 3000}})
        self.assertEqual(changed, 3)
        self.assertEqual(document['LinkedTechs'][0]['NameId'], 424001)
        self.assertEqual(document['LinkedTechs'][0]['Techs'], [1111, 3000])

    def test_unknown_ids_are_left_alone(self):
        document = {'Techs': [999]}
        changed = jsondata.remap_document(
            document, jsondata.keys_for('linkedTechs.json'), {'tech': {1: 2}})
        self.assertEqual(changed, 0)
        self.assertEqual(document['Techs'], [999])

    def test_audit_lists_numeric_keys(self):
        counts = jsondata.audit_keys(
            {'a': {'ID': 1, 'Name': 'x'}, 'b': [{'ID': 2}]})
        self.assertEqual(counts['ID'], 2)
        self.assertNotIn('Name', counts)


class TechTreeLayoutTest(ScratchCase):
    MONOLITHIC = {
        'civs': [
            {'civ_id': 'BRITONS', 'civ_techs_buildings': [{'Node ID': 87}],
             'civ_techs_units': [{'Node ID': 4, 'Building ID': 87}]},
            {'civ_id': 'FRANKS', 'civ_techs_buildings': [],
             'civ_techs_units': [{'Node ID': 281}]},
        ],
    }

    def test_split_then_merge_round_trips(self):
        parts = jsondata.split_civ_tech_trees(self.MONOLITHIC)
        self.assertEqual(sorted(parts), ['BRITONS', 'FRANKS'])
        self.assertEqual(parts['BRITONS']['civ_id'], 'BRITONS')
        merged = jsondata.merge_civ_tech_trees(parts)
        self.assertEqual(merged, self.MONOLITHIC)

    def test_split_remaps_node_and_building_ids(self):
        parts = jsondata.split_civ_tech_trees(self.MONOLITHIC)
        changed = jsondata.remap_document(
            parts['BRITONS'], jsondata.keys_for('CivTechTrees/*.json'),
            {'unit': {87: 100, 4: 40}, 'tech': {}})
        self.assertEqual(changed, 3)
        self.assertEqual(parts['BRITONS']['civ_techs_units'][0]['Node ID'], 40)
        self.assertEqual(parts['BRITONS']['civ_techs_units'][0]['Building ID'], 100)

    def test_detects_layout_kind(self):
        directory = self.folder
        self.assertEqual(jsondata.detect_layout(directory).kind, 'none')
        (directory / 'civTechTrees.json').write_text('{"civs": []}',
                                                     encoding='utf-8')
        self.assertEqual(jsondata.detect_layout(directory).kind, 'monolithic')
        folder_civs = directory / jsondata.CIV_TECH_TREE_DIR
        folder_civs.mkdir()
        (folder_civs / 'BRITONS.json').write_text('{}', encoding='utf-8')
        layout = jsondata.detect_layout(directory)
        self.assertEqual(layout.kind, 'per_civ')
        self.assertEqual(len(layout.per_civ), 1)


class TechTreeRealignTest(unittest.TestCase):
    """A mod reusing vanilla civ slots must keep the vanilla tech tree name."""

    BASE = {'civilization_list': [
        {'internal_name': 'Franks', 'data_name': 'FRANKISH-CIV',
         'tech_tree_name': 'FRANKS'},
        {'internal_name': 'Britons', 'data_name': 'BRITON-CIV',
         'tech_tree_name': 'BRITONS'},
    ]}

    def test_a_renamed_civ_keeps_its_slot_tree(self):
        civs = [
            {'internal_name': 'Gauls', 'data_name': 'FRANKISH-CIV',
             'tech_tree_name': 'GAULS'},
            {'internal_name': 'Iceni', 'data_name': 'BRITON-CIV',
             'tech_tree_name': 'BRITONS'},
        ]
        renames, problems = jsondata.realign_tech_tree_names(
            civs, jsondata.vanilla_slot_trees(self.BASE))
        self.assertEqual(renames, {'GAULS': 'FRANKS'})
        self.assertEqual(problems, [])
        self.assertEqual([entry['tech_tree_name'] for entry in civs],
                         ['FRANKS', 'BRITONS'])

    def test_renaming_a_document_moves_its_civ_id(self):
        documents = {'GAULS': {'civ_id': 'GAULS', 'civ_techs_units': []}}
        renamed = jsondata.apply_tree_renames(documents, {'GAULS': 'FRANKS'})
        self.assertEqual(list(renamed), ['FRANKS'])
        self.assertEqual(renamed['FRANKS']['civ_id'], 'FRANKS')

    def test_a_civ_with_no_vanilla_slot_is_reported_not_forced(self):
        civs = [{'internal_name': 'New', 'data_name': 'NEW-CIV',
                'tech_tree_name': 'NEWTHING'}]
        renames, problems = jsondata.realign_tech_tree_names(civs, {})
        self.assertEqual(renames, {})
        self.assertEqual(len(problems), 1)
        self.assertEqual(civs[0]['tech_tree_name'], 'NEWTHING')


class CivNameRetargetTest(unittest.TestCase):
    """The game names a civ from its slot, so the slot's string is redefined."""

    BASE = {'civilization_list': [
        {'internal_name': 'Berbers', 'data_name': 'BERBERS-CIV',
         'tech_tree_name': 'BERBERS', 'name_string_id': 10297},
        {'internal_name': 'Franks', 'data_name': 'FRANKISH-CIV',
         'tech_tree_name': 'FRANKS', 'name_string_id': 10272},
    ]}

    def test_slot_name_ids_are_redefined_with_the_mods_own_names(self):
        civs = [
            {'internal_name': 'Armenians', 'data_name': 'BERBERS-CIV',
             'tech_tree_name': 'BERBERS', 'name_string_id': 800001},
            {'internal_name': 'Gauls', 'data_name': 'FRANKISH-CIV',
             'tech_tree_name': 'FRANKS', 'name_string_id': 800008},
        ]
        mod_strings = {800001: 'Armenians', 800008: 'Gauls'}
        by_tree = {entry['tech_tree_name']: entry
                   for entry in self.BASE['civilization_list']}
        overrides, problems = jsondata.slot_name_overrides(
            civs, jsondata.vanilla_slot_trees(self.BASE), mod_strings, by_tree)
        self.assertEqual(overrides, {10297: 'Armenians', 10272: 'Gauls'})
        self.assertEqual(problems, [])

    def test_a_missing_own_name_is_reported(self):
        civs = [{'internal_name': 'Armenians', 'data_name': 'BERBERS-CIV',
                 'tech_tree_name': 'BERBERS', 'name_string_id': 800001}]
        by_tree = {entry['tech_tree_name']: entry
                   for entry in self.BASE['civilization_list']}
        overrides, problems = jsondata.slot_name_overrides(
            civs, jsondata.vanilla_slot_trees(self.BASE), {}, by_tree)
        self.assertEqual(overrides, {})
        self.assertEqual(len(problems), 1)

    def test_the_slots_description_id_gets_the_mods_own_text(self):
        """The game reads a civ's description from the slot, not the mod."""
        civs = [{'internal_name': 'Armenians', 'data_name': 'BERBERS-CIV',
                 'tech_tree_name': 'BERBERS', 'name_string_id': 800001}]
        by_tree = {'BERBERS': {'name_string_id': 10297,
                               'tech_tree_description_string_id': 120150}}
        game_civs = [{'tech_tree_description_string_id': 120150}]
        mod_strings = {800001: 'Armenians', 120150: 'the Armenians blurb'}
        overrides, problems = jsondata.slot_name_overrides(
            civs, jsondata.vanilla_slot_trees(self.BASE), mod_strings, by_tree,
            target_civs_by_index=game_civs)
        self.assertEqual(overrides,
                         {10297: 'Armenians', 120150: 'the Armenians blurb'})
        self.assertEqual(problems, [])

    def test_a_civ_with_no_description_of_its_own_is_noted(self):
        civs = [{'internal_name': 'Armenians', 'data_name': 'BERBERS-CIV',
                 'tech_tree_name': 'BERBERS', 'name_string_id': 800001}]
        by_tree = {'BERBERS': {'name_string_id': 10297,
                               'tech_tree_description_string_id': 120150}}
        overrides, messages = jsondata.slot_name_overrides(
            civs, jsondata.vanilla_slot_trees(self.BASE), {800001: 'Armenians'},
            by_tree, target_civs_by_index=[{'tech_tree_description_string_id':
                                            120150}])
        self.assertEqual(overrides, {10297: 'Armenians'})
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith('note:'))

    def test_a_name_the_game_itself_defines_is_written_explicitly(self):
        # Gaia: the mod carries the civ but its strings file only overrides the
        # names it changes, so the game's own text is used for the entry.
        civs = [{'internal_name': 'Berbers', 'data_name': 'BERBERS-CIV',
                 'tech_tree_name': 'BERBERS', 'name_string_id': 10297}]
        by_tree = {entry['tech_tree_name']: entry
                   for entry in self.BASE['civilization_list']}
        overrides, messages = jsondata.slot_name_overrides(
            civs, jsondata.vanilla_slot_trees(self.BASE), {}, by_tree,
            None, {10297: 'Berbers'})
        self.assertEqual(overrides, {10297: 'Berbers'})
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith('note: '))

    def test_merge_replaces_an_existing_id_and_appends_new_ones(self):
        text = '// header\r\n10297 "Berbers"\r\n5 "keep"\r\n'
        merged, changed = jsondata.merge_strings(text, {10297: 'Armenians',
                                                        10272: 'Gauls'})
        self.assertEqual(changed, 2)
        self.assertIn('10297 "Armenians"', merged)
        self.assertIn('10272 "Gauls"', merged)
        self.assertIn('5 "keep"', merged)
        self.assertIn('// header', merged)
        self.assertEqual(merged.count('10297 "Armenians"'), 1)

    def test_a_slot_defined_by_two_datasets_gets_both_ids_redefined(self):
        """The Persian slot is defined by the base *and* by the Pompeii mode.

        They use different name ids (10278 and 310279). Redefining only the
        base's leaves the mode's id unresolved and the lobby shows
        "NO VALUE FOR LOCSTRINGID: 310279".
        """
        civs = [{'internal_name': 'Persians', 'data_name': 'PERSIAN-CIV',
                 'tech_tree_name': 'PERSIANS', 'name_string_id': 800019}]
        slot_trees = {'PERSIAN-CIV': 'PERSIANS'}
        base_by_tree = {'PERSIANS': {'internal_name': 'Persians',
                                     'name_string_id': 10278}}
        mode_sources = {'PERSIANS': [
            {'internal_name': 'Persians', 'name_string_id': 10278},
            {'internal_name': 'Persian', 'name_string_id': 310279},
        ]}
        overrides, problems = jsondata.slot_name_overrides(
            civs, slot_trees, {800019: 'Persians'}, base_by_tree, mode_sources)
        self.assertEqual(problems, [])
        self.assertEqual(overrides, {10278: 'Persians', 310279: 'Persians'})

    def test_a_mode_id_that_names_another_civs_slot_is_not_overwritten(self):
        """Pompeii gives its Persian civ the base game's Saracens id (120158).

        Rome at War has a civilization on each slot, so letting the mode's
        numbering through would put the Persian text where the Saracens
        description is read and two civilizations would show one another's
        blurb - the bug this reserved the base ids for.
        """
        civs = [
            {'internal_name': 'Judeans', 'data_name': 'SARACEN-CIV',
             'tech_tree_name': 'SARACENS', 'name_string_id': 800014},
            {'internal_name': 'Persians', 'data_name': 'PERSIAN-CIV',
             'tech_tree_name': 'PERSIANS', 'name_string_id': 800019},
        ]
        base_by_tree = {
            'SARACENS': {'name_string_id': 10279,
                         'tech_tree_description_string_id': 120158},
            'PERSIANS': {'name_string_id': 10278,
                         'tech_tree_description_string_id': 120157},
        }
        mode_sources = {'PERSIANS': [
            {'name_string_id': 10278,
             'tech_tree_description_string_id': 120157},
            {'name_string_id': 310279,
             'tech_tree_description_string_id': 120158},
        ]}
        mod_strings = {800014: 'Judeans', 800019: 'Persians',
                       120150: 'the Judeans blurb',
                       120151: 'the Persians blurb'}
        game_civs = [{'tech_tree_description_string_id': 120150},
                     {'tech_tree_description_string_id': 120151}]
        overrides, messages = jsondata.slot_name_overrides(
            civs, {}, mod_strings, base_by_tree, mode_sources, None, game_civs)
        self.assertEqual(overrides, {10279: 'Judeans',
                                     120158: 'the Judeans blurb',
                                     10278: 'Persians',
                                     120157: 'the Persians blurb',
                                     310279: 'Persians'})
        self.assertTrue(any(message.startswith('note: ') and '120158' in message
                            for message in messages), messages)


class MovedStringTest(unittest.TestCase):
    """A patch renumbers key-value ids; the text says where they went."""

    def test_an_id_whose_text_moved_is_mapped(self):
        moved = jsondata.moved_string_ids(
            {5553: {'Dire Wolf', 'Lobo Selvagem'}},
            {21316: {'Dire Wolf', 'Lobo Terrível'}, 1: {'Wood'}})
        self.assertEqual(moved, {5553: 21316})

    def test_an_ambiguous_text_is_not_mapped(self):
        # Two ids hold the same text on this patch level, so which one the
        # reference meant is unknowable and nothing is guessed.
        moved = jsondata.moved_string_ids(
            {5553: {'Dire Wolf'}},
            {21316: {'Dire Wolf'}, 700: {'Dire Wolf'}})
        self.assertEqual(moved, {})

    def test_text_the_game_no_longer_has_is_not_mapped(self):
        moved = jsondata.moved_string_ids(
            {5567: {'The Tower of Flies'}}, {1: {'Wood'}})
        self.assertEqual(moved, {})

    def test_an_id_the_game_still_defines_maps_to_itself(self):
        moved = jsondata.moved_string_ids({5: {'Wood'}}, {5: {'Wood'}})
        self.assertEqual(moved, {5: 5})


class UndeclaredSideDataTest(unittest.TestCase):
    """The files with no schema, and the two that gained one (2026-09-26)."""

    def test_the_future_units_table_is_declared_for_every_section(self):
        for name in ('futuravailableunits.json', 'paphosfutureavailableunits.json'):
            keys = jsondata.keys_for(name)
            self.assertEqual(keys['Units[].ID'], 'unit')
            self.assertEqual(keys['Buildings[].ID'], 'unit')
            self.assertEqual(keys['Techs[].ID'], 'tech')
            self.assertEqual(keys['Units[].PrereqTech'], 'tech')
            self.assertEqual(keys['Techs[].RequiredTechID'], 'tech')

    def test_an_eras_document_remaps_only_the_technology_references(self):
        # Shape of the shipped eras.json: a list of era sets, each with ages
        # (string ids) and per-tech display overrides.
        document = [{
            'Name': 'base',
            'Ages': [{'NameId': 4201, 'ShieldMaterialName': 'ShieldDarkAge'}],
            'TechDisplayOverrides': [
                {'TechId': 104, 'NameId': 407089, 'IconId': 150}],
            'EraExclusiveTechs': [1136, 1137],
        }]
        changed = jsondata.remap_document(document, jsondata.keys_for('eras.json'),
                                         {'tech': {104: 900, 1136: 901, 1137: 902}})
        self.assertEqual(changed, 3)
        entry = document[0]
        self.assertEqual(entry['TechDisplayOverrides'][0]['TechId'], 900)
        self.assertEqual(entry['EraExclusiveTechs'], [901, 902])
        self.assertEqual(entry['TechDisplayOverrides'][0]['NameId'], 407089)
        self.assertEqual(entry['Ages'][0]['NameId'], 4201)

    def test_the_documented_no_schema_files_are_listed_with_a_reason(self):
        for name in ('buttons.json', 'airesourcetypes.json', 'maps.json',
                     'selection_group_def.json', 'sounds.json'):
            self.assertIn(name, jsondata.NOT_DAT_IDS)
            self.assertTrue(jsondata.NOT_DAT_IDS[name])
            self.assertEqual(jsondata.keys_for(name), {})


class RemapRegressionTest(ScratchCase):
    """Regressions for polymorphic tech-tree IDs and single-pass remapping."""

    def test_prerequisite_ids_remap_once_in_their_declared_space(self):
        # Chaining map: a double-remap on Tech would turn 10 -> 20 -> 30, and
        # running tech_map before Prerequisite Types would corrupt Unit 10.
        document = {'civ_techs_units': [{
            'Name': 'Test',
            'Node Type': 'UnitUpgrade',
            'Node ID': 10,
            'Prerequisite IDs': [10, 10, 0],
            'Prerequisite Types': ['Unit', 'Tech', 'None'],
        }]}
        changed = jsondata.remap_document(
            document, jsondata.keys_for('CivTechTrees/*.json'),
            {'unit': {10: 100, 100: 999}, 'tech': {10: 20, 20: 30}})
        node = document['civ_techs_units'][0]
        self.assertEqual(changed, 3)
        self.assertEqual(node['Node ID'], 100)
        self.assertEqual(node['Prerequisite IDs'], [100, 20, 0])

    def test_research_node_id_and_link_id_follow_tech_map(self):
        document = {'civ_techs_units': [
            {'Name': 'Bodkin Arrow', 'Node Type': 'Research', 'Node ID': 200,
             'Link Node Type': 'Research', 'Link ID': 199},
            {'Name': 'Unique Tech', 'Node Type': 'UniqueTech', 'Node ID': 500,
             'Link Node Type': 'BuildingTech', 'Link ID': 82},
            {'Name': 'Crossbowman', 'Node Type': 'UnitUpgrade', 'Node ID': 24,
             'Link Node Type': 'Unit', 'Link ID': 4},
        ]}
        jsondata.remap_document(
            document, jsondata.keys_for('CivTechTrees/*.json'),
            {'unit': {200: 999, 199: 998, 82: 182, 24: 124, 4: 104},
             'tech': {200: 1200, 199: 1199, 500: 1500, 24: 888}})
        nodes = document['civ_techs_units']
        self.assertEqual((nodes[0]['Node ID'], nodes[0]['Link ID']), (1200, 1199))
        self.assertEqual((nodes[1]['Node ID'], nodes[1]['Link ID']), (1500, 182))
        self.assertEqual((nodes[2]['Node ID'], nodes[2]['Link ID']), (124, 104))

    def test_per_civ_process_remaps_only_once(self):
        source = self.folder / 'src'
        target = self.folder / 'tgt'
        out = self.folder / 'out'
        (source / 'CivTechTrees').mkdir(parents=True)
        (target / 'CivTechTrees').mkdir(parents=True)
        (source / 'CivTechTrees' / 'BRITONS.json').write_text(json.dumps({
            'civ_id': 'BRITONS',
            'civ_techs_buildings': [],
            'civ_techs_units': [
                {'Node Type': 'Unit', 'Node ID': 10, 'Building ID': 10},
            ],
        }), encoding='utf-8')
        (target / 'CivTechTrees' / 'BRITONS.json').write_text('{}', encoding='utf-8')

        jsondata.process(source, target, out, {'unit': {10: 20, 20: 30}})
        written = json.loads(
            (out / 'CivTechTrees' / 'BRITONS.json').read_text(encoding='utf-8'))
        node = written['civ_techs_units'][0]
        # Must be 20 (single remap), never 30 (double remap).
        self.assertEqual(node['Node ID'], 20)
        self.assertEqual(node['Building ID'], 20)

    def test_carry_game_unit_lines_returns_tuple_when_missing_list(self):
        self.assertEqual(
            jsondata.carry_game_unit_lines({}, {}, {}, {}), (0, 0))


if __name__ == '__main__':
    unittest.main(verbosity=2)
