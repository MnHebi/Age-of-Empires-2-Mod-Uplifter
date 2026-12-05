"""Tests for multi-part SD/UHD graphics mod repacking."""

import io
import itertools
import json
import os
import shutil
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tools'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import cli, gfxrepack, widgetui  # noqa: E402
import validate_build  # noqa: E402

SCRATCH = ROOT / 'data' / 'scratch'
_COUNTER = itertools.count()


def scratch_folder(test) -> Path:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    folder = SCRATCH / f'gfxrepack-case-{os.getpid()}-{next(_COUNTER)}'
    folder.mkdir(parents=True, exist_ok=True)
    test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    return folder


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_game_tree(root: Path) -> Path:
    """Create a minimal target AoE2:DE tree and return its data_dir."""
    data_dir = root / 'resources' / '_common' / 'dat'
    data_dir.mkdir(parents=True, exist_ok=True)
    ui_dir = root / 'widgetui'
    _write_json(ui_dir / 'materials.json', {
        'GlobalTextures': [
            {'TextureDef': {'Name': 'GameBg', 'FileName': 'textures/game_bg.dds'}},
        ],
        'AtlasTextures': [
            {'AtlasDef': {
                'Name': 'ingamepanels',
                'MaxWidth': 4096,
                'MaxHeight': 2048,
                'Textures': [
                    {'RefName': 'CivEmblemBritons',
                     'FileName': 'textures/menu/civs/britons.png',
                     'imageTLX': '0.0', 'imageTLY': '0.0',
                     'imageBRX': '0.5', 'imageBRY': '0.5'},
                ],
            }},
        ],
        'Materials': [
            {'MaterialDef': {'Name': 'BaseMat', 'Texture': 'GameBg'}},
        ],
    })
    _write_json(ui_dir / 'icons.json', {
        'Units': {'1': {'Icon': 'base_unit'}},
        'Techs': {'2': {'Icon': 'base_tech'}},
    })
    _write_json(ui_dir / 'screentechtree.json', {
        'Layout': {'Title': 'BaseTree'},
    })
    _write_json(ui_dir / 'techtreepreviewpanel.json', {
        'Layout': {'Title': 'BasePreview'},
    })
    return data_dir


def _make_sample_mods(root: Path) -> tuple[Path, list[Path], list[Path]]:
    """Create synthetic datamod + 2 SD packs + 2 UHD packs with real anomalies."""
    datamod = root / 'datamod'
    _write_json(datamod / 'widgetui' / 'icons.json', {
        'Units': {'1': {'Icon': 'raw_unit'}},
    })

    sd1 = root / 'sd_part_1'
    _write_json(sd1 / 'info.json', {'Title': 'Old SD 1'})
    _write_bytes(sd1 / 'thumbnail.png', b'PNG')
    # Stale materials.json overriding a base atlas (must be stripped and rebuilt)
    _write_json(sd1 / 'widgetui' / 'materials.json', {
        'GlobalTextures': [
            {'TextureDef': {'Name': 'RawCustomTex',
                            'FileName': 'textures/raw/emblem.dds'}},
        ],
        'AtlasTextures': [
            {'AtlasDef': {
                'Name': 'ingamepanels',
                'MaxWidth': 4096,
                'MaxHeight': 1024,  # stale canvas height
                'Textures': [
                    {'RefName': 'CivEmblemBritons',
                     'FileName': 'textures/menu/civs/britons.png',
                     'imageTLX': '0.9', 'imageTLY': '0.9',
                     'imageBRX': '1.0', 'imageBRY': '1.0'},
                ],
            }},
            {'AtlasDef': {
                'Name': 'rawcustom',
                'MaxWidth': 512,
                'MaxHeight': 512,
                'Textures': [
                    {'RefName': 'RawIcon1',
                     'FileName': 'textures/raw/icon1.dds',
                     'imageTLX': '0.0', 'imageTLY': '0.0',
                     'imageBRX': '1.0', 'imageBRY': '1.0'},
                ],
            }},
        ],
        'Materials': [
            {'MaterialDef': {'Name': 'RawMat', 'Texture': 'RawCustomTex'}},
        ],
    })
    _write_json(sd1 / 'widgetui' / 'screentechtree.json', {
        'Layout': {'Title': 'RawTree'},
    })
    _write_json(sd1 / 'widgetui' / 'techtreepreviewpanel.json', {
        'Layout': {'Title': 'RawPreview'},
    })
    _write_bytes(sd1 / 'widgetui' / 'textures' / 'raw' / 'emblem.dds', b'DDS1')
    _write_bytes(sd1 / 'widgetui' / 'textures' / 'raw' / 'icon1.dds', b'DDS2')
    # Junk files to strip
    _write_bytes(sd1 / 'resources' / '_common' / 'drs' / 'graphics' / 'desktop.ini',
                 b'[.ShellClassInfo]\n')
    _write_bytes(sd1 / 'widgetui' / 'textures' / 'ingame' / 'panels' / 'Backup' / 'old.dds',
                 b'BACKUP')
    # Fixed audio asset
    _write_bytes(sd1 / 'resources' / '_common' / 'sound' / 'voice.wem', b'W' * 300)
    # Regular SD sprites + stray _x2 sprite
    _write_bytes(sd1 / 'resources' / '_common' / 'drs' / 'graphics' / 'a_unit_x1.smx',
                 b'A' * 600)
    _write_bytes(sd1 / 'resources' / '_common' / 'drs' / 'graphics' / 's_millarium_x1.smx',
                 b'M' * 400)
    _write_bytes(sd1 / 'resources' / '_common' / 'drs' / 'graphics' / 's_millarium_x2.smx',
                 b'2' * 400)

    sd2 = root / 'sd_part_2'
    _write_json(sd2 / 'info.json', {'Title': 'Old SD 2'})
    _write_bytes(sd2 / 'resources' / '_common' / 'drs' / 'graphics' / 'b_unit_x1.smx',
                 b'B' * 600)
    _write_bytes(sd2 / 'resources' / '_common' / 'drs' / 'graphics' / 'c_unit_x1.smx',
                 b'C' * 600)

    uhd1 = root / 'uhd_part_1'
    _write_json(uhd1 / 'info.json', {'Title': 'Old UHD 1'})
    _write_bytes(uhd1 / 'resources' / '_common' / 'drs' / 'graphics' / 'u_rking_west_idlea_x2.smx',
                 b'K' * 700)
    _write_bytes(
        uhd1 / 'resources' / '_common' / 'drs' / 'graphics'
        / 'u_inf_barbarian_short_swordsmandecaya_x2.smx',
        b'D' * 700,
    )

    uhd2 = root / 'uhd_part_2'
    _write_json(uhd2 / 'info.json', {'Title': 'Old UHD 2'})
    # Exact duplicate of uhd1's u_rking_west_idlea_x2.smx
    _write_bytes(uhd2 / 'resources' / '_common' / 'drs' / 'graphics' / 'u_rking_west_idlea_x2.smx',
                 b'K' * 700)
    _write_bytes(uhd2 / 'resources' / '_common' / 'drs' / 'graphics' / 'z_unit_x2.smx',
                 b'Z' * 700)

    return datamod, [sd1, sd2], [uhd1, uhd2]


class GfxRepackTest(unittest.TestCase):
    def test_modded_repack_cleans_routes_renames_splits_and_validates(self):
        root = scratch_folder(self)
        game_data = _make_game_tree(root / 'game')
        datamod, sd_mods, uhd_mods = _make_sample_mods(root / 'sources')
        out_dir = root / 'repacked'

        dat_stems = {
            'a_unit', 'b_unit', 'c_unit', 's_millarium',
            'u_rking_west_idlea',
            'u_inf_barbarian_short_swordsman_decayA',  # mixed case in DAT
            'z_unit',
        }
        report = gfxrepack.repack(
            game_data,
            sd_mods,
            out_dir,
            uhd_sources=uhd_mods,
            ui_extra_sources=[datamod],
            dat_stems=dat_stems,
            materials_mode='modded',
            max_part_bytes=1_500,
            version='2026-12-04.1',
        )

        self.assertTrue(report.ok, report.summary())
        self.assertEqual(len(report.stripped_junk), 2)
        self.assertEqual(len(report.deduplicated), 1)
        self.assertEqual(len(report.moved_to_uhd), 1)
        self.assertEqual(
            report.moved_to_uhd[0]['relative'],
            'resources/_common/drs/graphics/s_millarium_x2.smx',
        )
        self.assertEqual(len(report.sprites_renamed), 1)
        self.assertEqual(
            report.sprites_renamed[0]['now'],
            'resources/_common/drs/graphics/u_inf_barbarian_short_swordsman_decaya_x2.smx',
        )

        sd_parts = [p for p in report.parts if p.tier == 'sd']
        uhd_parts = [p for p in report.parts if p.tier == 'uhd']
        self.assertGreaterEqual(len(sd_parts), 2)
        self.assertGreaterEqual(len(uhd_parts), 2)

        # SD Part 1 owns widgetui with additive moddedmaterials.json (no materials.json)
        sd_part1 = out_dir / sd_parts[0].folder
        self.assertTrue(sd_parts[0].has_widgetui)
        self.assertTrue((sd_part1 / 'widgetui' / widgetui.MODDED_MATERIALS_FILE).is_file())
        self.assertFalse((sd_part1 / 'widgetui' / 'materials.json').exists())
        self.assertTrue((sd_part1 / 'resources' / '_common' / 'sound' / 'voice.wem').is_file())
        self.assertFalse(
            (sd_part1 / 'widgetui' / 'textures' / 'ingame' / 'panels' / 'Backup' / 'old.dds').exists()
        )
        # No part anywhere ships materials.json, desktop.ini, or stray _x2 in SD
        for part in report.parts:
            part_dir = out_dir / part.folder
            self.assertTrue((part_dir / 'info.json').is_file())
            self.assertFalse((part_dir / 'widgetui' / 'materials.json').exists())
            self.assertFalse(
                (part_dir / 'resources' / '_common' / 'drs' / 'graphics' / 'desktop.ini').exists()
            )
            if part.tier == 'sd' and part.part_index > 1:
                self.assertFalse((part_dir / 'widgetui').exists())
            if part.tier == 'uhd':
                self.assertFalse((part_dir / 'widgetui').exists())

        # Moved + renamed sprites exist in UHD outputs
        uhd_files = {
            p.relative_to(out_dir / part.folder).as_posix()
            for part in uhd_parts
            for p in (out_dir / part.folder).rglob('*')
            if p.is_file()
        }
        self.assertIn('resources/_common/drs/graphics/s_millarium_x2.smx', uhd_files)
        self.assertIn(
            'resources/_common/drs/graphics/u_inf_barbarian_short_swordsman_decaya_x2.smx',
            uhd_files,
        )
        self.assertNotIn(
            'resources/_common/drs/graphics/u_inf_barbarian_short_swordsmandecaya_x2.smx',
            uhd_files,
        )

        # External JSON report sits beside out_dir, never inside a mod folder
        report_file = out_dir.with_name(out_dir.name + '.repack-report.json')
        self.assertTrue(report_file.is_file())
        loaded_report = json.loads(report_file.read_text(encoding='utf-8'))
        self.assertEqual(loaded_report['counts']['sprites_renamed'], 1)

        # Validator Gate: check_companion passes on SD Part 1
        gate = validate_build.Gate()
        with redirect_stdout(io.StringIO()):
            validate_build.check_companion(gate, sd_part1, game_data, None)
        self.assertEqual(gate.failed, [], f'unexpected validator failures: {gate.failed}')

    def test_merged_mode_emits_materials_json_and_validates(self):
        root = scratch_folder(self)
        game_data = _make_game_tree(root / 'game')
        datamod, sd_mods, _ = _make_sample_mods(root / 'sources')
        out_dir = root / 'repacked-merged'

        report = gfxrepack.repack(
            game_data,
            sd_mods,
            out_dir,
            ui_extra_sources=[datamod],
            materials_mode='merged',
            max_part_bytes=0,
        )
        self.assertTrue(report.ok, report.summary())
        self.assertEqual(len(report.parts), 1)
        self.assertEqual(report.parts[0].folder, 'raw-graphics-uplifted')

        sd_part1 = out_dir / report.parts[0].folder
        self.assertTrue((sd_part1 / 'widgetui' / 'materials.json').is_file())
        self.assertFalse((sd_part1 / 'widgetui' / widgetui.MODDED_MATERIALS_FILE).exists())

        gate = validate_build.Gate()
        with redirect_stdout(io.StringIO()):
            validate_build.check_companion(gate, sd_part1, game_data, None)
        self.assertEqual(gate.failed, [], f'unexpected validator failures: {gate.failed}')

    def test_byte_mismatched_duplicate_is_reported_as_conflict(self):
        root = scratch_folder(self)
        game_data = _make_game_tree(root / 'game')
        _, sd_mods, uhd_mods = _make_sample_mods(root / 'sources')
        # Corrupt the duplicate in uhd2 so bytes no longer match uhd1
        _write_bytes(
            uhd_mods[1] / 'resources' / '_common' / 'drs' / 'graphics' / 'u_rking_west_idlea_x2.smx',
            b'X' * 700,
        )
        report = gfxrepack.repack(
            game_data, sd_mods, root / 'out', uhd_sources=uhd_mods, max_part_bytes=0,
        )
        self.assertFalse(report.ok)
        self.assertEqual(len(report.conflicts), 1)
        self.assertEqual(
            report.conflicts[0]['relative'],
            'resources/_common/drs/graphics/u_rking_west_idlea_x2.smx',
        )

    def test_ambiguous_dat_stem_match_is_not_guessed(self):
        root = scratch_folder(self)
        game_data = _make_game_tree(root / 'game')
        _, sd_mods, uhd_mods = _make_sample_mods(root / 'sources')
        # Two different DAT stems fold to the same key -> must NOT guess
        ambiguous_stems = {
            'u_inf_barbarian_short_swordsman_decaya',
            'u_inf_barbarian_shortswordsman_decaya',
        }
        report = gfxrepack.repack(
            game_data, sd_mods, root / 'out',
            uhd_sources=uhd_mods,
            dat_stems=ambiguous_stems,
            max_part_bytes=0,
        )
        self.assertTrue(report.ok)
        self.assertEqual(report.sprites_renamed, [])

    def test_no_cleanup_preserves_junk_and_x2_in_sd(self):
        root = scratch_folder(self)
        game_data = _make_game_tree(root / 'game')
        _, sd_mods, uhd_mods = _make_sample_mods(root / 'sources')
        out_dir = root / 'out'
        report = gfxrepack.repack(
            game_data, sd_mods, out_dir,
            uhd_sources=uhd_mods,
            dat_stems={'u_inf_barbarian_short_swordsman_decayA'},
            cleanup=False,
            max_part_bytes=0,
        )
        self.assertTrue(report.ok)
        self.assertEqual(report.stripped_junk, [])
        self.assertEqual(report.moved_to_uhd, [])
        self.assertEqual(report.sprites_renamed, [])
        sd_part = out_dir / 'raw-graphics-uplifted'
        self.assertTrue(
            (sd_part / 'resources' / '_common' / 'drs' / 'graphics' / 'desktop.ini').is_file()
        )
        self.assertTrue(
            (sd_part / 'resources' / '_common' / 'drs' / 'graphics' / 's_millarium_x2.smx').is_file()
        )

    def test_missing_source_does_not_clobber_existing_output(self):
        root = scratch_folder(self)
        game_data = _make_game_tree(root / 'game')
        out_dir = root / 'existing'
        sentinel = out_dir / 'keep.txt'
        _write_bytes(sentinel, b'precious')

        with self.assertRaises(FileNotFoundError):
            gfxrepack.repack(
                game_data, [root / 'does_not_exist'], out_dir, force=True,
            )
        self.assertTrue(sentinel.is_file())

    def test_cli_repack_gfx_exit_codes(self):
        root = scratch_folder(self)
        game_data = _make_game_tree(root / 'game')
        datamod, sd_mods, uhd_mods = _make_sample_mods(root / 'sources')
        out_dir = root / 'cli-out'

        with redirect_stdout(io.StringIO()):
            rc = cli.main([
                'repack-gfx', str(game_data),
                '--sd', str(sd_mods[0]),
                '--sd', str(sd_mods[1]),
                '--uhd', str(uhd_mods[0]),
                '--uhd', str(uhd_mods[1]),
                '--ui-from', str(datamod),
                '-o', str(out_dir),
                '--materials-mode', 'modded',
                '--max-part-mb', '0',
            ])
        self.assertEqual(rc, 0)
        self.assertTrue(
            (out_dir / 'raw-graphics-uplifted' / 'widgetui' / widgetui.MODDED_MATERIALS_FILE).is_file()
        )

        # Introduce a conflict and verify CLI returns exit code 2
        _write_bytes(
            uhd_mods[1] / 'resources' / '_common' / 'drs' / 'graphics' / 'u_rking_west_idlea_x2.smx',
            b'CONFLICT',
        )
        with redirect_stdout(io.StringIO()):
            rc_conflict = cli.main([
                'repack-gfx', str(game_data),
                '--sd', str(sd_mods[0]),
                '--uhd', str(uhd_mods[0]),
                '--uhd', str(uhd_mods[1]),
                '-o', str(out_dir),
                '--force',
                '--max-part-mb', '0',
            ])
        self.assertEqual(rc_conflict, 2)


if __name__ == '__main__':
    unittest.main()
