"""Carrying a mod's non-DAT payload, and writing the GUI layer as its own mod."""

import itertools
import json
import os
import shutil
import sys
import unittest
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import cli, resources, widgetui  # noqa: E402

#: The system temp directory is outside the workspace sandbox here, so scratch
#: directories are created inside the repository and cleaned up best-effort.
SCRATCH = ROOT / 'data' / 'scratch'
_COUNTER = itertools.count()


class ScratchCase(unittest.TestCase):
    """Base class giving each test an empty scratch directory."""

    folder: Path

    def setUp(self) -> None:
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.folder = SCRATCH / f'res-{os.getpid()}-{next(_COUNTER)}'
        self.folder.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

    def write(self, relative: str, text: str = 'x') -> Path:
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path


def posix(items) -> list[str]:
    """Carried/excluded paths are strings from `Path`, so separators differ."""
    return sorted(Path(item).as_posix() for item in items)


class CarryOverTest(ScratchCase):
    def _source(self) -> Path:
        self.write('mod/resources/_common/dat/empires2_x2_p1.dat', 'dat')
        self.write('mod/resources/en/strings/key-value/'
                   'key-value-modded-strings-utf8.txt', '10102 "Gaia"')
        self.write('mod/resources/en/history/greeks-utf8.txt', 'history')
        self.write('mod/widgetui/icons.json', '{}')
        self.write('mod/widgetui/materials.json', '{}')
        self.write('mod/thumbnail.png', 'png')
        self.write('mod/info.json', '{}')
        return self.folder / 'mod' / 'resources' / '_common' / 'dat'

    def test_the_mod_ships_its_widgetui_by_default(self):
        data_dir = self._source()
        out = self.folder / 'out'
        result = resources.carry_over(data_dir, out)
        self.assertEqual(result.excluded, [])
        self.assertTrue((out / 'widgetui' / 'icons.json').is_file())
        self.assertIn('resources/en/history/greeks-utf8.txt',
                      posix(result.carried))

    def test_an_excluded_folder_is_left_behind_and_reported(self):
        data_dir = self._source()
        out = self.folder / 'out'
        result = resources.carry_over(data_dir, out, exclude=('widgetui',))
        self.assertEqual(posix(result.excluded),
                         ['widgetui/icons.json', 'widgetui/materials.json'])
        self.assertFalse((out / 'widgetui').exists())
        self.assertIn('resources/en/history/greeks-utf8.txt',
                      posix(result.carried))
        self.assertIn('excluded', result.summary())

    def test_the_dat_folder_is_never_carried(self):
        data_dir = self._source()
        out = self.folder / 'out'
        resources.carry_over(data_dir, out)
        dat = out / 'resources' / '_common' / 'dat'
        self.assertFalse(dat.exists())
        self.assertFalse((out / 'info.json').exists())
        self.assertFalse((out / 'thumbnail.png').exists())


class UiModTest(ScratchCase):
    """`build_ui_mod` writes a regular mod: widgetui plus its own info.json."""

    def _game(self) -> Path:
        data_dir = self.folder / 'game' / 'resources' / '_common' / 'dat'
        data_dir.mkdir(parents=True, exist_ok=True)
        base = self.folder / 'game' / 'widgetui'
        base.mkdir(parents=True, exist_ok=True)
        (base / 'icons.json').write_text(
            json.dumps({'Techs': {'001': 'BaseIcon'}}), encoding='utf-8')
        (base / 'materials.json').write_text(
            json.dumps({'Materials': [], 'AtlasTextures': []}), encoding='utf-8')
        (base / 'screentechtree.json').write_text(
            json.dumps({'Collection': {'Widgets': []}}), encoding='utf-8')
        (base / 'techtreepreviewpanel.json').write_text(
            json.dumps({'Collection': {'Widgets': []}}), encoding='utf-8')
        return data_dir

    def _overlay(self) -> Path:
        root = self.folder / 'some-mod'
        ui = root / 'widgetui'
        ui.mkdir(parents=True, exist_ok=True)
        (ui / 'icons.json').write_text(
            json.dumps({'Techs': {'001': 'ModIcon'}}), encoding='utf-8')
        (ui / 'materials.json').write_text(
            json.dumps({'Materials': [], 'AtlasTextures': [{'AtlasDef': {
                'Name': 'ingametechs', 'MaxWidth': 100, 'MaxHeight': 100,
                'Textures': [{'RefName': 'IconsModIcon',
                              'FileName': 'mod.png'}]}}]}),
            encoding='utf-8')
        (ui / 'screentechtree.json').write_text(
            json.dumps({'Collection': {'Widgets': [
                {'Widget': {'Name': 'Skinned', 'Type': 'TextBox'}}]}}),
            encoding='utf-8')
        (ui / 'techtreepreviewpanel.json').write_text(
            json.dumps({'Collection': {'Widgets': []}}), encoding='utf-8')
        return root

    def test_the_manifest_records_the_title_and_version(self):
        out = self.folder / 'ui-out'
        result = widgetui.build_ui_mod(self._game(), out, [self._overlay()],
                                       'Uplift UI', version='2026-09-26.4')
        manifest = json.loads((out / 'info.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['Title'], 'Uplift UI 2026-09-26.4')
        self.assertIn('no DAT', manifest['Description'])
        self.assertEqual(sorted(result.written), sorted(widgetui.UI_FILES))
        self.assertEqual(result.problems, [])

    def test_it_ships_the_merged_layer_and_nothing_else(self):
        out = self.folder / 'ui-out'
        widgetui.build_ui_mod(self._game(), out, [self._overlay()], 'Uplift UI')
        shipped = posix(str(path.relative_to(out))
                        for path in out.rglob('*') if path.is_file())
        self.assertEqual(shipped, ['info.json']
                         + [f'widgetui/{name}' for name in sorted(
                             widgetui.UI_FILES)])
        icons = json.loads((out / 'widgetui' / 'icons.json')
                           .read_text(encoding='utf-8'))
        self.assertEqual(icons['Techs']['001'], 'ModIcon')
        self.assertFalse((out / 'resources').exists())


class ManifestTest(ScratchCase):
    """The info.json blurb is for the mod manager: no file-system paths."""

    def _context(self):
        source_dir = self.folder / 'mods' / 'local' / 'some mod' / \
            'resources' / '_common' / 'dat'
        target_dir = self.folder / 'game' / 'AoE2DE' / \
            'resources' / '_common' / 'dat'
        return SimpleNamespace(
            source=SimpleNamespace(data_dir=source_dir,
                                   dat=SimpleNamespace(version='VER 7.8')),
            target=SimpleNamespace(data_dir=target_dir,
                                   dat=SimpleNamespace(version='VER 8.9')),
        )

    def _write(self, **overrides) -> dict:
        out = self.folder / 'build'
        args = Namespace(mod_author=None, mod_title='Some Mod',
                         mod_version='2026-09-26.1', mod_description=None)
        for key, value in overrides.items():
            setattr(args, key, value)
        cli._write_mod_manifest(out, args, self._context())
        return json.loads((out / 'info.json').read_text(encoding='utf-8'))

    def test_the_default_description_names_no_paths(self):
        manifest = self._write()
        description = manifest['Description']
        self.assertNotIn(str(self.folder), description)
        self.assertNotIn(str(self._context().target.data_dir), description)
        self.assertNotIn('SteamLibrary', description)
        self.assertNotIn('resources', description)
        self.assertIn('VER 7.8', description)
        self.assertIn('VER 8.9', description)

    def test_a_supplied_description_is_used_verbatim(self):
        wanted = ('Rome at War datamod upgraded to The Viking Sagas with '
                  'in-development AoE2 Mod Uplift Tool')
        manifest = self._write(mod_description=wanted)
        self.assertEqual(manifest['Description'], wanted)
        self.assertEqual(manifest['Title'], 'Some Mod 2026-09-26.1')


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
