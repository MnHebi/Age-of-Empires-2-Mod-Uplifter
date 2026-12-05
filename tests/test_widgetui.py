"""Merging a mod's GUI layer over the current game's instead of replacing it."""

import copy
import itertools
import os
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import atlas, widgetui  # noqa: E402

#: The system temp directory is outside the workspace sandbox here, so scratch
#: directories are created inside the repository and cleaned up best-effort.
SCRATCH = ROOT / 'data' / 'scratch'
_COUNTER = itertools.count()


def scratch_folder(test) -> Path:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    folder = SCRATCH / f'ui-case-{os.getpid()}-{next(_COUNTER)}'
    folder.mkdir(parents=True, exist_ok=True)
    test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    return folder


class MergeTest(unittest.TestCase):
    def test_base_entries_the_mod_lacks_survive(self):
        base = {'Materials': [{'Name': 'Old', 'Shader': 'a'},
                              {'Name': 'New', 'Shader': 'b'}]}
        mod = {'Materials': [{'Name': 'Old', 'Shader': 'skin'}]}
        merged = widgetui.merge(base, mod)
        names = [item['Name'] for item in merged['Materials']]
        self.assertEqual(names, ['Old', 'New'])
        self.assertEqual(merged['Materials'][0]['Shader'], 'skin')

    def test_the_mod_wins_where_both_define_an_entry(self):
        base = {'Units': {'100': {'Icon': 'base'}, '200': {'Icon': 'base'}}}
        mod = {'Units': {'100': {'Icon': 'mod'}}}
        merged = widgetui.merge(base, mod)
        self.assertEqual(merged['Units']['100']['Icon'], 'mod')
        self.assertEqual(merged['Units']['200']['Icon'], 'base')

    def test_sections_the_mod_never_had_come_from_the_base(self):
        base = {'Buildings': {'1': {}}, 'Units': {'2': {}}, 'Techs': {'3': {}}}
        mod = {'Units': {'2': {'Icon': 'mod'}}}
        merged = widgetui.merge(base, mod)
        self.assertEqual(sorted(merged), ['Buildings', 'Techs', 'Units'])
        self.assertEqual(merged['Units']['2']['Icon'], 'mod')

    def test_nested_dicts_merge_rather_than_replace(self):
        base = {'Collection': {'Layout': {'A': 1, 'B': 2}}}
        mod = {'Collection': {'Layout': {'B': 9}}}
        merged = widgetui.merge(base, mod)
        self.assertEqual(merged['Collection']['Layout'], {'A': 1, 'B': 9})

    def test_a_list_without_identity_keys_is_replaced(self):
        base = {'Materials': [1, 2, 3]}
        mod = {'Materials': [9]}
        self.assertEqual(widgetui.merge(base, mod)['Materials'], [9])

    def test_atlas_images_merge_on_refname(self):
        base = {'AtlasTextures': [{'AtlasDef': {
            'Name': 'ingametechs',
            'Textures': [{'RefName': 'Kept', 'FileName': 'a.dds'}]}}]}
        mod = {'AtlasTextures': [{'AtlasDef': {
            'Name': 'ingametechs',
            'Textures': [{'RefName': 'Added', 'FileName': 'b.dds'}]}}]}
        merged = widgetui.merge(base, mod)
        refs = [image['RefName'] for image in
                merged['AtlasTextures'][0]['AtlasDef']['Textures']]
        self.assertEqual(sorted(refs), ['Added', 'Kept'])


class LayoutTest(unittest.TestCase):
    def _materials(self, *images):
        return {'AtlasTextures': [{'AtlasDef': {
            'Name': 'ingametechs', 'Textures': list(images)}}]}

    def test_the_games_atlas_row_wins_over_the_mods(self):
        base = self._materials(
            {'RefName': 'TechIconsT001', 'FileName': 'a.dds', 'imageTLX': '0.1'})
        merged = self._materials(
            {'RefName': 'TechIconsT001', 'FileName': 'a.dds', 'imageTLX': '0.9'})
        changed, notes = widgetui.restore_base_layout(base, merged)
        self.assertEqual((changed, notes), (1, []))
        image = merged['AtlasTextures'][0]['AtlasDef']['Textures'][0]
        self.assertEqual(image['imageTLX'], '0.1')

    def test_the_games_sheet_is_taken_whole_and_nothing_added_to_it(self):
        """The canvas, the boxes and the row set all belong to the game: the
        shipped sheet carries no art of the mod's, so a mod row put anywhere in
        it samples an image that belongs to something else."""
        base = {'AtlasTextures': [{'AtlasDef': {
            'Name': 'ingamepanels', 'MaxWidth': 4096, 'MaxHeight': 3144,
            'Textures': [{'RefName': 'CivEmblemBritons', 'FileName': 'g.png',
                          'imageTLX': '0.1', 'imageTLY': '0.1',
                          'imageBRX': '0.2', 'imageBRY': '0.2'}]}}]}
        merged = {'AtlasTextures': [{'AtlasDef': {
            'Name': 'ingamepanels', 'MaxWidth': 4096, 'MaxHeight': 2608,
            'Textures': [{'RefName': 'CivEmblemBritons',
                          'imageTLX': '0.4', 'imageTLY': '0.4',
                          'imageBRX': '0.6', 'imageBRY': '0.6'},
                         {'RefName': 'CivEmblemPicts', 'FileName': 'm.png',
                          'imageTLX': '0.0', 'imageTLY': '0.0',
                          'imageBRX': '0.2', 'imageBRY': '0.2'}]}}]}
        changed, notes = widgetui.restore_base_layout(base, merged)
        self.assertEqual(changed, 1)
        self.assertEqual(len(notes), 1)
        self.assertIn('not in the game\'s sheet', notes[0])
        definition = merged['AtlasTextures'][0]['AtlasDef']
        # exactly the game's sheet: size, rows and boxes
        self.assertEqual((definition['MaxWidth'], definition['MaxHeight']),
                         (4096, 3144))
        self.assertEqual([image['RefName'] for image in definition['Textures']],
                         ['CivEmblemBritons'])
        self.assertEqual(definition['Textures'][0]['imageTLX'], '0.1')

    def test_a_sheet_only_the_mod_has_is_left_alone(self):
        base = {'AtlasTextures': [{'AtlasDef': {
            'Name': 'ingamepanels', 'Textures': []}}]}
        merged = {'AtlasTextures': [{'AtlasDef': {
            'Name': 'modonly', 'MaxWidth': 800, 'MaxHeight': 600,
            'Textures': [{'RefName': 'ModIcon'}]}}]}
        self.assertEqual(widgetui.restore_base_layout(base, merged), (0, []))
        self.assertEqual(merged['AtlasTextures'][0]['AtlasDef']['MaxWidth'], 800)

    def test_a_mod_row_borrowing_the_games_art_keeps_the_games_box(self):
        """Rome at War's Britons slot is its Iceni civilization, and the mod
        names its rows after that civilization while pointing them at the art
        the game already has (`IceniIcon` -> `textures/menu/civs/celts.png`).
        The row has to survive: without it the material names a row no sheet
        holds, and the game draws the icon from whatever lives at an unset box.
        The box has to be the game's - the mod measured its own against the
        sheet of the patch it was written for."""
        base = self._materials(
            {'RefName': 'CeltsIcon', 'FileName': 'textures/menu/civs/celts.png',
             'imageTLX': '0.1', 'imageTLY': '0.1',
             'imageBRX': '0.2', 'imageBRY': '0.2'})
        merged = self._materials(
            {'RefName': 'CeltsIcon', 'FileName': 'textures/menu/civs/celts.png',
             'imageTLX': '0.1', 'imageTLY': '0.1',
             'imageBRX': '0.2', 'imageBRY': '0.2'},
            {'RefName': 'IceniIcon', 'FileName': 'textures/menu/civs/celts.png',
             'imageTLX': '0.9', 'imageTLY': '0.9',
             'imageBRX': '0.95', 'imageBRY': '0.95'})
        changed, notes = widgetui.restore_base_layout(base, merged)
        self.assertEqual(changed, 1)
        self.assertEqual(len(notes), 1)
        self.assertIn('name artwork the game already has', notes[0])
        definition = merged['AtlasTextures'][0]['AtlasDef']
        rows = {image['RefName']: image for image in definition['Textures']}
        self.assertEqual(sorted(rows), ['CeltsIcon', 'IceniIcon'])
        self.assertEqual(rows['IceniIcon'], {**rows['CeltsIcon'],
                                             'RefName': 'IceniIcon'})

    def test_a_borrowed_row_is_matched_by_file_name_not_by_spelling(self):
        base = self._materials(
            {'RefName': 'CeltsIcon', 'FileName': 'Textures/Menu/Civs/Celts.png',
             'imageTLX': '0.1', 'imageTLY': '0.1',
             'imageBRX': '0.2', 'imageBRY': '0.2'})
        merged = self._materials(
            {'RefName': 'IceniIcon', 'FileName': 'textures/menu/civs/celts.PNG',
             'imageTLX': '0.9', 'imageTLY': '0.9',
             'imageBRX': '0.95', 'imageBRY': '0.95'})
        changed, notes = widgetui.restore_base_layout(base, merged)
        self.assertEqual(changed, 1)
        self.assertEqual(len(notes), 1)
        rows = {image['RefName']: image
                for image in merged['AtlasTextures'][0]['AtlasDef']['Textures']}
        self.assertEqual(rows['IceniIcon']['FileName'],
                         'Textures/Menu/Civs/Celts.png')
        self.assertEqual(rows['IceniIcon']['imageTLX'], '0.1')


class BorrowedCivRowTest(unittest.TestCase):
    """A civilization that reuses another's artwork still needs rows of its
    own name, because that is how the game looks its icons up."""

    CELTS_ICON = {'RefName': 'CeltsIcon',
                  'FileName': 'textures/menu/civs/celts.png',
                  'imageTLX': '0.1', 'imageTLY': '0.1',
                  'imageBRX': '0.2', 'imageBRY': '0.2'}
    CELTS_BUTTON = {'RefName': 'IconsMenuTechtreeCelts',
                    'FileName': 'textures/ingame/icons/civ_techtree_buttons'
                                '/menu_techtree_celts.png',
                    'imageTLX': '0.3', 'imageTLY': '0.3',
                    'imageBRX': '0.4', 'imageBRY': '0.4'}

    def _base(self):
        return {
            'AtlasTextures': [
                {'AtlasDef': {'Name': 'defaultwidgets',
                              'Textures': [dict(self.CELTS_ICON)]}},
                {'AtlasDef': {'Name': 'ingameicons',
                              'Textures': [dict(self.CELTS_BUTTON)]}},
            ],
            'Materials': [
                {'MaterialDef': {'Name': 'CeltsIcon', 'Type': 'Atlas',
                                 'TextureRef': 'CeltsIcon',
                                 'AtlasRef': 'defaultwidgets'}},
            ],
        }

    def _iceni(self):
        return [{'internal_name': 'Iceni', 'data_name': 'BRITON-CIV',
                 'tech_tree_image_path':
                     '/resources/civ_techtree/menu_techtree_celts.png',
                 'emblem_image_path': '/resources/civ_emblems/celts.png'}]

    def test_the_rows_the_engine_asks_for_by_name_are_added(self):
        base = self._base()
        merged = copy.deepcopy(base)
        added, notes = widgetui.alias_borrowed_civ_rows(base, merged,
                                                        self._iceni())
        self.assertEqual(added, 2)
        self.assertEqual(len(notes), 1)
        self.assertIn('IceniIcon', notes[0])
        rows = {}
        for entry in merged['AtlasTextures']:
            definition = entry['AtlasDef']
            for image in definition['Textures']:
                rows[image['RefName']] = (definition['Name'], image)
        self.assertEqual(rows['IceniIcon'][0], 'defaultwidgets')
        self.assertEqual(rows['IceniIcon'][1]['FileName'],
                         'textures/menu/civs/celts.png')
        self.assertEqual(rows['IceniIcon'][1]['imageTLX'], '0.1')
        self.assertEqual(rows['IconsMenuTechtreeIceni'][0], 'ingameicons')
        self.assertEqual(rows['IconsMenuTechtreeIceni'][1]['imageTLX'], '0.3')
        material = [entry for entry in merged['Materials']
                    if entry['MaterialDef']['Name'] == 'IconsMenuTechtreeIceni']
        self.assertEqual(len(material), 1)
        self.assertEqual(material[0]['MaterialDef']['AtlasRef'], 'ingameicons')

    def test_a_civilization_using_its_own_art_gets_nothing(self):
        base = self._base()
        merged = copy.deepcopy(base)
        civs = [{'internal_name': 'Celts',
                 'tech_tree_image_path':
                     '/resources/civ_techtree/menu_techtree_celts.png'}]
        self.assertEqual(
            widgetui.alias_borrowed_civ_rows(base, merged, civs), (0, []))

    def test_a_row_the_mod_already_has_is_not_added_twice(self):
        base = self._base()
        merged = copy.deepcopy(base)
        mine = {'RefName': 'IceniIcon',
                'FileName': 'textures/menu/civs/celts.png',
                'imageTLX': '0.5', 'imageTLY': '0.5',
                'imageBRX': '0.6', 'imageBRY': '0.6'}
        merged['AtlasTextures'][0]['AtlasDef']['Textures'].append(mine)
        added, notes = widgetui.alias_borrowed_civ_rows(base, merged,
                                                        self._iceni())
        self.assertEqual(added, 1)
        self.assertIn('IconsMenuTechtreeIceni', notes[0])
        rows = [image for image in
                merged['AtlasTextures'][0]['AtlasDef']['Textures']
                if image['RefName'] == 'IceniIcon']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['imageTLX'], '0.5')


class ButtonStateArtTest(unittest.TestCase):
    """A mod can ship the art for a row and still not declare the row."""

    def _overlay(self):
        folder = scratch_folder(self)
        place = (folder / 'widgetui/textures/ingame/icons'
                 '/civ_techtree_buttons')
        place.mkdir(parents=True)
        (place / 'menu_techtree_syracusans_hover.png').write_bytes(b'\x89PNG')
        return folder

    def _materials(self):
        return {
            'AtlasTextures': [],
            'Materials': [{'MaterialDef': {
                'Name': 'IconsMenuTechtreeSyracusansHover', 'Type': 'Atlas',
                'Blend': 'InverseAlpha',
                'TextureRef': 'IconsMenuTechtreeSyracusansHover',
                'AtlasRef': 'ingameicons'}}],
        }

    def test_such_a_row_is_packed_from_the_art_the_mod_ships(self):
        overlay = self._overlay()
        civs = [{'internal_name': 'Syracusans',
                 'tech_tree_image_path':
                     '/resources/civ_techtree/menu_techtree_syracusans.png'}]
        images = widgetui.collect_mod_images(
            self._materials(), {'AtlasTextures': []}, civs, [overlay],
            atlas.find_image)
        self.assertEqual([name for name, _, _, _ in images],
                         ['IconsMenuTechtreeSyracusansHover'])
        self.assertEqual(images[0][2],
                         'textures/ingame/icons/civ_techtree_buttons'
                         '/menu_techtree_syracusans_hover.png')

    def test_art_the_mod_does_not_ship_is_not_invented(self):
        overlay = self._overlay()
        civs = [{'internal_name': 'Syracusans',
                 'tech_tree_image_path':
                     '/resources/civ_techtree/menu_techtree_syracusans.png'}]
        materials = self._materials()
        materials['Materials'][0]['MaterialDef']['Name'] = \
            'IconsMenuTechtreeSyracusansPressed'
        images = widgetui.collect_mod_images(
            materials, {'AtlasTextures': []}, civs, [overlay],
            atlas.find_image)
        self.assertEqual(images, [])


class IconValueTest(unittest.TestCase):
    def _tables(self):
        document = {
            'Materials': [
                {'MaterialDef': {'Name': 'Real', 'Type': 'Atlas',
                                 'AtlasRef': 'atlas', 'TextureRef': 'Real'}},
                {'MaterialDef': {'Name': 'Rowless', 'Type': 'Atlas',
                                 'AtlasRef': 'atlas', 'TextureRef': 'Rowless'}},
            ],
            'AtlasTextures': [{'AtlasDef': {
                'Name': 'atlas',
                'Textures': [{'RefName': 'Real', 'FileName': 'real.dds'}]}}],
        }
        return widgetui._resolve_tables(document)

    def test_a_placeholder_name_falls_back_to_the_games_entry(self):
        base = {'Techs': {'094': 'Real', '095': 'None'}}
        merged = {'Techs': {'094': 'TechIconsT094Xxx', '095': 'None'}}
        repaired, dangling = widgetui.repair_icon_values(base, merged, self._tables())
        self.assertEqual(merged['Techs']['094'], 'Real')
        self.assertEqual(merged['Techs']['095'], 'None')
        self.assertEqual((repaired, dangling), (1, 0))

    def test_a_name_pointing_at_a_missing_atlas_row_is_a_placeholder(self):
        base = {'Buildings': {'085': 'Real'}}
        merged = {'Buildings': {'085': 'Rowless'}}
        repaired, dangling = widgetui.repair_icon_values(base, merged, self._tables())
        self.assertEqual(merged['Buildings']['085'], 'Real')
        self.assertEqual((repaired, dangling), (1, 0))

    def test_a_value_no_source_knows_is_left_alone(self):
        base = {'MapIcons': {'045': ''}}
        merged = {'MapIcons': {'045': 'cm_campaign-map'}}
        repaired, dangling = widgetui.repair_icon_values(base, merged, self._tables())
        # The game has this id and leaves it unresolvable on purpose.
        self.assertEqual(merged['MapIcons']['045'], 'cm_campaign-map')
        self.assertEqual((repaired, dangling), (0, 1))

    def test_a_mod_only_icon_that_resolves_to_nothing_is_blanked(self):
        """An id the game does not have, whose artwork was left out of the
        atlas: drawing it would sample the wrong region, so it is blanked."""
        base = {'MapIcons': {}}
        merged = {'MapIcons': {'099': 'cm_mod-map'}}
        repaired, blanked = widgetui.repair_icon_values(base, merged,
                                                        self._tables())
        self.assertEqual(merged['MapIcons']['099'], '')
        self.assertEqual((repaired, blanked), (0, 1))

    def test_civ_slot_tables_keep_the_games_entries(self):
        base = {'CivEmblem': {'062': 'civ_emblems_danes', '063': 'civ_emblems_random'}}
        mod = {'CivEmblem': {'062': 'civ_emblems_random', '063': 'civ_emblems_mirror',
                             '099': 'civ_emblems_new'}}
        stripped, ignored = widgetui._lock_civ_slots(base, mod)
        self.assertEqual(ignored, 2)
        self.assertEqual(stripped['CivEmblem'], {'099': 'civ_emblems_new'})

    def test_civ_slot_additions_survive_the_merge(self):
        base = {'CivTechTree': {'060': 'menu_techtree_saxons'}}
        mod = {'CivTechTree': {'060': 'menu_techtree_stale',
                               '099': 'menu_techtree_new'}}
        stripped, _ = widgetui._lock_civ_slots(base, mod)
        merged = widgetui.merge(base, stripped)
        self.assertEqual(merged['CivTechTree']['060'], 'menu_techtree_saxons')
        self.assertEqual(merged['CivTechTree']['099'], 'menu_techtree_new')


class LayoutIsTakenWholeTest(unittest.TestCase):
    """Widget markup has names but is not a table: merging duplicates it."""

    def test_layout_files_are_not_merged(self):
        self.assertIn('screentechtree.json', widgetui.LAYOUT_FILES)
        base = {'Collection': {'Widgets': [
            {'Widget': {'Name': 'BackgroundMiddle', 'Widgets': [
                {'Widget': {'Name': 'Label'}}]}},
            {'Widget': {'Name': 'Label'}}]}}
        mod = {'Collection': {'Widgets': [
            {'Widget': {'Name': 'BackgroundMiddle', 'Width': 100}}]}}

        def names(node, out):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == 'Widget':
                        out.append(value.get('Name'))
                    names(value, out)
            elif isinstance(node, list):
                for item in node:
                    names(item, out)

        merged_names = []
        names(widgetui.merge(base, mod), merged_names)
        self.assertGreater(len(merged_names), 2)   # the merge duplicates
        kept_names = []
        names(mod, kept_names)
        self.assertEqual(kept_names, ['BackgroundMiddle'])

    def test_widget_types_come_from_the_game(self):
        base = {'Collection': {'Widgets': [{'Widget': {
            'Name': 'TextBox', 'Type': 'MarkUpTextBox', 'Width': 1}}]}}
        merged = {'Collection': {'Widgets': [{'Widget': {
            'Name': 'TextBox', 'Type': 'TextBox', 'Width': 900}}]}}
        self.assertEqual(widgetui.align_widget_types(base, merged), 1)
        widget = merged['Collection']['Widgets'][0]['Widget']
        self.assertEqual(widget['Type'], 'MarkUpTextBox')
        self.assertEqual(widget['Width'], 900)      # geometry untouched

    def test_widgets_the_game_does_not_have_keep_their_type(self):
        base = {'Collection': {'Widgets': []}}
        merged = {'Collection': {'Widgets': [{'Widget': {
            'Name': 'ModOnly', 'Type': 'TextBox'}}]}}
        self.assertEqual(widgetui.align_widget_types(base, merged), 0)
        self.assertEqual(
            merged['Collection']['Widgets'][0]['Widget']['Type'], 'TextBox')


class ModdedMaterialsDeltaTest(unittest.TestCase):
    """Additive `moddedmaterials.json` emission (Winter 2026+ DE format)."""

    def _base_materials(self):
        return {
            'Materials': [
                {'MaterialDef': {'Name': 'BaseMat', 'Type': 'Atlas',
                                 'Blend': 'InverseAlpha',
                                 'TextureRef': 'CeltsIcon',
                                 'AtlasRef': 'defaultwidgets'}},
                {'MaterialDef': {'Name': 'CeltsIcon', 'Type': 'Atlas',
                                 'Blend': 'InverseAlpha',
                                 'TextureRef': 'CeltsIcon',
                                 'AtlasRef': 'defaultwidgets'}},
            ],
            'AtlasTextures': [
                {'AtlasDef': {
                    'Name': 'defaultwidgets', 'MaxWidth': 2048, 'MaxHeight': 2048,
                    'Textures': [
                        {'RefName': 'CeltsIcon',
                         'FileName': 'textures/menu/civs/celts.png',
                         'imageTLX': '0.1', 'imageTLY': '0.1',
                         'imageBRX': '0.2', 'imageBRY': '0.2'},
                    ]}},
            ],
            'GlobalTextures': [
                {'TextureDef': {'Name': 'BaseTex',
                                'FileName': 'textures/base.dds'}},
            ],
        }

    def test_delta_omits_base_atlases_and_repoints_borrowed_materials(self):
        base = self._base_materials()
        merged = copy.deepcopy(base)
        # Borrowed civ alias row added on the base sheet + mod-only sheet +
        # new global texture + modified global texture + new material.
        merged['AtlasTextures'][0]['AtlasDef']['Textures'].append({
            'RefName': 'IceniIcon',
            'FileName': 'textures/menu/civs/celts.png',
            'imageTLX': '0.1', 'imageTLY': '0.1',
            'imageBRX': '0.2', 'imageBRY': '0.2',
        })
        merged['AtlasTextures'].append({
            'AtlasDef': {
                'Name': 'modcivicons', 'MaxWidth': 64, 'MaxHeight': 64,
                'Textures': [{'RefName': 'ModIcon',
                              'FileName': 'textures/mod.png',
                              'imageTLX': '0.0', 'imageTLY': '0.0',
                              'imageBRX': '1.0', 'imageBRY': '1.0'}],
            },
        })
        merged['Materials'].extend([
            {'MaterialDef': {'Name': 'IceniIcon', 'Type': 'Atlas',
                             'Blend': 'InverseAlpha',
                             'TextureRef': 'IceniIcon',
                             'AtlasRef': 'defaultwidgets'}},
            {'MaterialDef': {'Name': 'ModIcon', 'Type': 'Atlas',
                             'Blend': 'InverseAlpha',
                             'TextureRef': 'ModIcon',
                             'AtlasRef': 'modcivicons'}},
        ])
        merged['GlobalTextures'].append(
            {'TextureDef': {'Name': 'ModBg', 'FileName': 'textures/bg.dds'}})

        delta, stats = widgetui.extract_materials_delta(base, merged)
        # No base-game atlas block may leak into moddedmaterials.json.
        self.assertEqual([a['AtlasDef']['Name'] for a in delta['AtlasTextures']],
                         ['modcivicons'])
        self.assertEqual(stats['base_atlases_omitted'], 1)
        self.assertEqual(stats['atlases_added'], 1)
        self.assertEqual(stats['global_textures_added'], 1)
        self.assertEqual(stats['borrowed_materials_repointed'], 1)
        # Unchanged base materials are omitted; IceniIcon points directly at
        # the base game's `CeltsIcon` row on `defaultwidgets`.
        by_name = {entry['MaterialDef']['Name']: entry['MaterialDef']
                   for entry in delta['Materials']}
        self.assertEqual(sorted(by_name), ['IceniIcon', 'ModIcon'])
        self.assertEqual(by_name['IceniIcon']['AtlasRef'], 'defaultwidgets')
        self.assertEqual(by_name['IceniIcon']['TextureRef'], 'CeltsIcon')
        # Effective `base ∪ delta` resolves both borrowed and mod-only icons.
        tables = widgetui._resolve_tables(
            widgetui.effective_materials(base, delta))
        self.assertTrue(widgetui.resolves('IceniIcon', tables))
        self.assertTrue(widgetui.resolves('ModIcon', tables))
        self.assertTrue(widgetui.resolves('BaseMat', tables))

    def test_build_ui_layer_modded_mode_emits_only_moddedmaterials(self):
        import json as _json
        root = scratch_folder(self)
        game = root / 'game'
        target_dat = game / 'resources' / '_common' / 'dat'
        target_dat.mkdir(parents=True)
        (game / 'widgetui').mkdir(parents=True)
        base = self._base_materials()
        (game / 'widgetui' / 'materials.json').write_text(
            _json.dumps(base), encoding='utf-8')
        (game / 'widgetui' / 'icons.json').write_text(
            _json.dumps({'Techs': {'001': 'BaseMat'}}), encoding='utf-8')

        mod = root / 'mod'
        (mod / 'widgetui' / 'textures').mkdir(parents=True)
        (mod / 'widgetui' / 'textures' / 'modbg.dds').write_bytes(b'DDS ')
        mod_materials = copy.deepcopy(base)
        mod_materials['GlobalTextures'].append(
            {'TextureDef': {'Name': 'ModBg',
                            'FileName': 'textures/modbg.dds'}})
        mod_materials['Materials'].append(
            {'MaterialDef': {'Name': 'ModBgMat', 'Type': 'Texture',
                             'Blend': 'InverseAlpha',
                             'TextureRef': 'ModBg'}})
        (mod / 'widgetui' / 'materials.json').write_text(
            _json.dumps(mod_materials), encoding='utf-8')
        (mod / 'widgetui' / 'icons.json').write_text(
            _json.dumps({'Techs': {'001': 'BaseMat', '002': 'ModBgMat',
                                   '003': 'DoesNotExist'}}),
            encoding='utf-8')

        out = root / 'out'
        result = widgetui.build_ui_layer(target_dat, out, [mod],
                                         materials_mode='modded')
        self.assertFalse((out / 'widgetui' / 'materials.json').exists())
        self.assertTrue((out / 'widgetui' / 'moddedmaterials.json').is_file())
        self.assertTrue((out / 'widgetui' / 'textures' / 'modbg.dds').is_file())
        self.assertIn('moddedmaterials.json', result.written)

        delta = _json.loads(
            (out / 'widgetui' / 'moddedmaterials.json').read_text(encoding='utf-8'))
        self.assertEqual(delta['AtlasTextures'], [])
        self.assertEqual([m['MaterialDef']['Name'] for m in delta['Materials']],
                         ['ModBgMat'])
        # icons.json validated against `base ∪ delta`: ModBgMat survived,
        # dangling DoesNotExist was blanked.
        icons = _json.loads(
            (out / 'widgetui' / 'icons.json').read_text(encoding='utf-8'))
        self.assertEqual(icons['Techs']['001'], 'BaseMat')
        self.assertEqual(icons['Techs']['002'], 'ModBgMat')
        self.assertEqual(icons['Techs']['003'], '')

        # A subsequent run can also ingest `moddedmaterials.json` as input
        # without empty additive lists wiping base-game atlases.
        out2 = root / 'out2'
        result2 = widgetui.build_ui_layer(target_dat, out2, [out],
                                          materials_mode='modded')
        self.assertIn('moddedmaterials.json', result2.written)
        delta2 = _json.loads(
            (out2 / 'widgetui' / 'moddedmaterials.json').read_text(encoding='utf-8'))
        self.assertEqual([m['MaterialDef']['Name'] for m in delta2['Materials']],
                         ['ModBgMat'])
        icons2 = _json.loads(
            (out2 / 'widgetui' / 'icons.json').read_text(encoding='utf-8'))
        self.assertEqual(icons2['Techs']['001'], 'BaseMat')
        self.assertEqual(icons2['Techs']['002'], 'ModBgMat')

    def test_validate_build_companion_checks_moddedmaterials(self):
        import json as _json
        sys.path.insert(0, str(ROOT / 'tools'))
        import validate_build

        root = scratch_folder(self)
        game = root / 'game'
        target_dat = game / 'resources' / '_common' / 'dat'
        target_dat.mkdir(parents=True)
        (game / 'widgetui').mkdir(parents=True)
        base = self._base_materials()
        (game / 'widgetui' / 'materials.json').write_text(
            _json.dumps(base), encoding='utf-8')

        comp = root / 'companion'
        (comp / 'widgetui').mkdir(parents=True)
        for name in ('icons.json', 'screentechtree.json',
                     'techtreepreviewpanel.json'):
            (comp / 'widgetui' / name).write_text('{}', encoding='utf-8')
        delta = {
            'Materials': [
                {'MaterialDef': {'Name': 'IceniIcon', 'Type': 'Atlas',
                                 'Blend': 'InverseAlpha',
                                 'TextureRef': 'CeltsIcon',
                                 'AtlasRef': 'defaultwidgets'}},
            ],
            'AtlasTextures': [],
            'GlobalTextures': [],
        }
        (comp / 'widgetui' / 'moddedmaterials.json').write_text(
            _json.dumps(delta), encoding='utf-8')
        line_up = {'civilization_list': [
            {'internal_name': 'Iceni', 'data_name': 'BRITON-CIV',
             'tech_tree_image_path': '/resources/civ_techtree/menu_techtree_celts.png'},
        ]}

        gate = validate_build.Gate()
        validate_build.check_companion(gate, comp, target_dat, line_up)
        by_check = {row['check']: row['status'] for row in gate.rows}
        self.assertEqual(by_check['gui/files'], 'PASS')
        self.assertEqual(by_check['gui/sheets-in-place'], 'PASS')
        self.assertNotEqual(by_check['gui/civ-rows'], 'FAIL')
        # Empty AtlasTextures in moddedmaterials.json must NOT wipe base
        # atlases: IceniIcon resolves via base defaultwidgets/CeltsIcon.
        absent_notes = [row['detail'] for row in gate.rows
                        if row['check'] == 'gui/civ-rows/one']
        self.assertFalse(any('IceniIcon' in note for note in absent_notes),
                         absent_notes)

        # Placing a stale legacy materials.json beside moddedmaterials.json fails.
        (comp / 'widgetui' / 'materials.json').write_text('{}', encoding='utf-8')
        gate2 = validate_build.Gate()
        validate_build.check_companion(gate2, comp, target_dat, line_up)
        self.assertEqual(
            {row['check']: row['status'] for row in gate2.rows}['gui/files'],
            'FAIL')
        (comp / 'widgetui' / 'materials.json').unlink()

        # Emitting a base-game AtlasDef inside moddedmaterials.json fails.
        bad_delta = copy.deepcopy(delta)
        bad_delta['AtlasTextures'] = base['AtlasTextures']
        (comp / 'widgetui' / 'moddedmaterials.json').write_text(
            _json.dumps(bad_delta), encoding='utf-8')
        gate3 = validate_build.Gate()
        validate_build.check_companion(gate3, comp, target_dat, line_up)
        self.assertEqual(
            {row['check']: row['status']
             for row in gate3.rows}['gui/sheets-in-place'],
            'FAIL')

    def test_borrowed_civ_rows_without_existing_materials_are_synthesized(self):
        """Borrowed civ rows added onto a base atlas without a MaterialDef
        (such as IconsMenuTechtreeIceni aliasing IconsMenuTechtreeCelts) must
        receive synthesized MaterialDefs when base atlases are omitted."""
        base = {
            'AtlasTextures': [{'AtlasDef': {
                'Name': 'menutechtree',
                'MaxWidth': 2048,
                'MaxHeight': 2048,
                'Textures': [
                    {'RefName': 'IconsMenuTechtreeCelts',
                     'FileName': 'textures/menu_techtree_celts.png',
                     'imageTLX': '0.0', 'imageTLY': '0.0',
                     'imageBRX': '0.1', 'imageBRY': '0.1'},
                ],
            }}],
            'Materials': [
                {'MaterialDef': {'Name': 'IconsMenuTechtreeCelts',
                                 'Type': 'Atlas', 'Blend': 'AlphaPlayerColor',
                                 'TextureRef': 'IconsMenuTechtreeCelts',
                                 'AtlasRef': 'menutechtree'}},
            ],
            'GlobalTextures': [],
        }
        merged = copy.deepcopy(base)
        merged['AtlasTextures'][0]['AtlasDef']['Textures'].append({
            'RefName': 'IconsMenuTechtreeIceni',
            'FileName': 'textures/menu_techtree_celts.png',
            'imageTLX': '0.0', 'imageTLY': '0.0',
            'imageBRX': '0.1', 'imageBRY': '0.1',
        })
        delta, stats = widgetui.extract_materials_delta(base, merged)
        self.assertEqual(delta['AtlasTextures'], [])
        by_name = {m['MaterialDef']['Name']: m['MaterialDef']
                   for m in delta['Materials']}
        self.assertIn('IconsMenuTechtreeIceni', by_name)
        mat = by_name['IconsMenuTechtreeIceni']
        self.assertEqual(mat['AtlasRef'], 'menutechtree')
        self.assertEqual(mat['TextureRef'], 'IconsMenuTechtreeCelts')
        self.assertEqual(mat['Blend'], 'AlphaPlayerColor')
        self.assertEqual(stats['borrowed_materials_repointed'], 1)
        effective = widgetui.effective_materials(base, delta)
        tables = widgetui._resolve_tables(effective)
        self.assertTrue(widgetui.resolves('IconsMenuTechtreeIceni', tables))

    def test_stale_atlas_ref_on_borrowed_civ_material_is_repointed(self):
        """A mod's existing MaterialDef whose AtlasRef names an older patch's
        sheet (e.g. ingameicons after the game moved Celts tech-tree icons to
        another atlas) must be repointed to the current sheet and base row."""
        base = {
            'AtlasTextures': [
                {'AtlasDef': {'Name': 'ingameicons', 'Textures': []}},
                {'AtlasDef': {
                    'Name': 'menutechtree',
                    'Textures': [
                        {'RefName': 'IconsMenuTechtreeCelts',
                         'FileName': 'textures/menu_techtree_celts.png',
                         'imageTLX': '0.0', 'imageTLY': '0.0',
                         'imageBRX': '0.1', 'imageBRY': '0.1'},
                    ],
                }},
            ],
            'Materials': [
                {'MaterialDef': {'Name': 'IconsMenuTechtreeCelts',
                                 'Type': 'Atlas', 'Blend': 'InverseAlpha',
                                 'TextureRef': 'IconsMenuTechtreeCelts',
                                 'AtlasRef': 'menutechtree'}},
            ],
            'GlobalTextures': [],
        }
        merged = copy.deepcopy(base)
        merged['Materials'].append({
            'MaterialDef': {'Name': 'IconsMenuTechtreeIceni',
                            'Type': 'Atlas', 'Blend': 'InverseAlpha',
                            'TextureRef': 'IconsMenuTechtreeIceni',
                            'AtlasRef': 'ingameicons'},
        })
        civs = [{'internal_name': 'Iceni',
                 'tech_tree_image_path': '/resources/civ_techtree/menu_techtree_celts.png'}]
        added, _ = widgetui.alias_borrowed_civ_rows(base, merged, civs)
        self.assertEqual(added, 1)
        mat_merged = {m['MaterialDef']['Name']: m['MaterialDef']
                      for m in merged['Materials']}['IconsMenuTechtreeIceni']
        self.assertEqual(mat_merged['AtlasRef'], 'menutechtree')

        delta, _ = widgetui.extract_materials_delta(base, merged)
        mat_delta = {m['MaterialDef']['Name']: m['MaterialDef']
                     for m in delta['Materials']}['IconsMenuTechtreeIceni']
        self.assertEqual(mat_delta['AtlasRef'], 'menutechtree')
        self.assertEqual(mat_delta['TextureRef'], 'IconsMenuTechtreeCelts')
        effective = widgetui.effective_materials(base, delta)
        self.assertTrue(widgetui.resolves(
            'IconsMenuTechtreeIceni', widgetui._resolve_tables(effective)))

    def test_restore_base_layout_does_not_alias_base_before_delta(self):
        """Regression: when a sheet had 0 borrowed rows in restore_base_layout,
        aliasing base's AtlasDef into merged caused alias_borrowed_civ_rows to
        mutate `base` in place, hiding borrowed rows from extract_materials_delta."""
        base = {
            'AtlasTextures': [{
                'AtlasDef': {
                    'Name': 'ingameicons',
                    'MaxWidth': 2048,
                    'MaxHeight': 2048,
                    'Textures': [
                        {'RefName': 'IconsMenuTechtreeCelts',
                         'FileName': 'textures/menu_techtree_celts.png',
                         'imageTLX': '0.0', 'imageTLY': '0.0',
                         'imageBRX': '0.1', 'imageBRY': '0.1'},
                    ],
                },
            }],
            'Materials': [
                {'MaterialDef': {'Name': 'IconsMenuTechtreeCelts',
                                 'Type': 'Atlas', 'Blend': 'InverseAlpha',
                                 'TextureRef': 'IconsMenuTechtreeCelts',
                                 'AtlasRef': 'ingameicons'}},
            ],
            'GlobalTextures': [],
        }
        merged = copy.deepcopy(base)
        # Stale mod sheet has an unborrowed extra row so restore_base_layout
        # replaces it with base's sheet (0 borrowed rows).
        merged['AtlasTextures'][0]['AtlasDef']['Textures'].append({
            'RefName': 'ModOnlyDropped',
            'FileName': 'textures/dropped.png',
            'imageTLX': '0.5', 'imageTLY': '0.5',
            'imageBRX': '0.6', 'imageBRY': '0.6',
        })
        merged['Materials'].append({
            'MaterialDef': {'Name': 'IconsMenuTechtreeIceni',
                            'Type': 'Atlas', 'Blend': 'InverseAlpha',
                            'TextureRef': 'IconsMenuTechtreeIceni',
                            'AtlasRef': 'ingameicons'},
        })
        widgetui.restore_base_layout(base, merged)
        civs = [{'internal_name': 'Iceni',
                 'tech_tree_image_path': '/resources/civ_techtree/menu_techtree_celts.png'}]
        widgetui.alias_borrowed_civ_rows(base, merged, civs)
        # base must remain completely unmutated
        base_refs = [t['RefName'] for t in
                     base['AtlasTextures'][0]['AtlasDef']['Textures']]
        self.assertEqual(base_refs, ['IconsMenuTechtreeCelts'])

        delta, _ = widgetui.extract_materials_delta(base, merged)
        mat = {m['MaterialDef']['Name']: m['MaterialDef']
               for m in delta['Materials']}['IconsMenuTechtreeIceni']
        self.assertEqual(mat['AtlasRef'], 'ingameicons')
        self.assertEqual(mat['TextureRef'], 'IconsMenuTechtreeCelts')

    def test_unshipped_legacy_global_texture_and_material_are_pruned(self):
        root = scratch_folder(self)
        game = root / 'game'
        target_dat = game / 'resources' / '_common' / 'dat'
        target_dat.mkdir(parents=True)
        base_dir = game / 'widgetui'
        base_dir.mkdir(parents=True)
        mod = root / 'mod'
        (mod / 'widgetui' / 'textures').mkdir(parents=True)
        (mod / 'widgetui' / 'textures' / 'shipped.png').write_bytes(b'PNG')

        base = {
            'GlobalTextures': [
                {'TextureDef': {'Name': 'BaseOnly',
                                'FileName': 'textures/packaged_by_game.png'}},
            ],
            'AtlasTextures': [],
            'Materials': [
                {'MaterialDef': {'Name': 'BaseMat', 'Type': 'Texture',
                                 'TextureRef': 'BaseOnly'}},
            ],
        }
        merged = copy.deepcopy(base)
        merged['GlobalTextures'].extend([
            {'TextureDef': {'Name': 'ModShipped',
                            'FileName': 'textures/shipped.png'}},
            {'TextureDef': {'Name': 'RedBullWololoElReinadoIcon',
                            'FileName': 'textures/menu/icons/RedBullWololoElReinadoIcon.png'}},
        ])
        merged['Materials'].extend([
            {'MaterialDef': {'Name': 'ModShippedMat', 'Type': 'Texture',
                             'TextureRef': 'ModShipped'}},
            {'MaterialDef': {'Name': 'RedBullWololoElReinadoIcon',
                             'Type': 'Texture',
                             'TextureRef': 'RedBullWololoElReinadoIcon'}},
        ])

        pruned, notes = widgetui.prune_unshipped_global_textures(
            base, merged, [mod], base_dir)
        self.assertEqual(pruned, 1)
        self.assertTrue(any('RedBullWololoElReinadoIcon' in n for n in notes))
        self.assertEqual(
            [g['TextureDef']['Name'] for g in merged['GlobalTextures']],
            ['BaseOnly', 'ModShipped'])
        self.assertEqual(
            [m['MaterialDef']['Name'] for m in merged['Materials']],
            ['BaseMat', 'ModShippedMat'])


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
