"""Repack the official Rome at War SD + UHD graphics mods cleanly.

Reads the pristine downloaded Workshop packages (never modifying them), strips
stale `widgetui/materials.json` and junk files, deduplicates identical assets,
routes stray `_x2` sprites from SD to UHD, repairs DAT-verified sprite filename
typos, builds a clean GUI layer (`moddedmaterials.json` by default, or legacy
`materials.json` with `--materials-mode merged`), and writes size-bounded mod
parts under an isolated output directory.

Usage:
    python tools/repack_graphics_mods.py [options]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import gfxrepack, paths, widgetui  # noqa: E402

DEFAULT_GAME = paths.game_dat_dir()
DEFAULT_SUBSCRIBED = paths.subscribed_mods_dir()
DEFAULT_DAT = ROOT / 'test-mods' / 'raw-datamod-uplift-2026-12-05' / 'resources' / '_common' / 'dat'
DEFAULT_OUT = ROOT / 'test-mods' / 'repacked-graphics'

DATAMOD_NAME = '94764_Rome at War Datamod (Official Version)'
SD_PACK_NAMES = (
    '170036_Rome at War Graphics - Part 1 of 2 (Official Datamod also required)',
    '170037_Rome at War Graphics - Part 2 of 2 (Official Datamod also required)',
)
UHD_PACK_NAMES = (
    '170561_Rome at War Enhanced Graphics - Part 1 of 5 (Regular graphics also required)',
    '170562_Rome at War Enhanced Graphics - Part 2 of 5 (Regular graphics also required)',
    '170564_Rome at War Enhanced Graphics - Part 3 of 5 (Regular graphics also required)',
    '170563_Rome at War Enhanced Graphics - Part 4 of 5 (Regular graphics also required)',
    '170559_Rome at War Enhanced Graphics - Part 5 of 5 (Regular graphics also required)',
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Repack Rome at War SD + UHD graphics mods cleanly.')
    parser.add_argument('--game', type=Path, default=DEFAULT_GAME,
                        help='target AoE2:DE data directory')
    parser.add_argument('--subscribed', type=Path, default=DEFAULT_SUBSCRIBED,
                        help='folder containing the downloaded Workshop mods')
    parser.add_argument('--dat', type=Path, default=DEFAULT_DAT,
                        help='uplifted DAT directory for sprite filename '
                             'verification (pass --no-dat to skip)')
    parser.add_argument('--no-dat', action='store_true',
                        help='skip DAT-verified sprite filename repairs')
    parser.add_argument('-o', '--out', type=Path, default=DEFAULT_OUT,
                        help='output root directory for repacked mod folders')
    parser.add_argument('--materials-mode', choices=widgetui.MATERIALS_MODES,
                        default='modded',
                        help='"modded" emits additive moddedmaterials.json '
                             '(default); "merged" emits full materials.json')
    parser.add_argument('--max-part-mb', type=float,
                        default=gfxrepack.DEFAULT_MAX_PART_BYTES / 1_000_000,
                        help='per-part size ceiling in MB (0 = single part)')
    parser.add_argument('--skip-uhd', action='store_true',
                        help='only repack the regular SD graphics parts')
    parser.add_argument('--no-cleanup', action='store_true',
                        help='disable junk stripping, _x2 routing, and renames')
    parser.add_argument('--hardlink', action='store_true',
                        help='hardlink unchanged assets when on the same drive')
    parser.add_argument('-f', '--force', action='store_true',
                        help='replace a non-empty output directory')
    parser.add_argument('--version', dest='mod_version',
                        help='optional version suffix appended to part Titles')
    parser.add_argument('--author', default='aoe2-uplift')
    parser.add_argument('--report-out', type=Path,
                        help='optional JSON report path')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    sd_sources = [args.subscribed / name for name in SD_PACK_NAMES]
    uhd_sources = ([] if args.skip_uhd
                   else [args.subscribed / name for name in UHD_PACK_NAMES])
    datamod = args.subscribed / DATAMOD_NAME
    ui_extras = [datamod] if datamod.is_dir() else []
    dat_path = None if args.no_dat else (args.dat if args.dat.exists() else None)

    max_part_bytes = (int(args.max_part_mb * 1_000_000)
                      if args.max_part_mb > 0 else 0)
    report = gfxrepack.repack(
        args.game,
        sd_sources,
        args.out,
        uhd_sources=uhd_sources,
        ui_extra_sources=ui_extras,
        dat_path=dat_path,
        materials_mode=args.materials_mode,
        max_part_bytes=max_part_bytes,
        cleanup=not args.no_cleanup,
        hardlink=args.hardlink,
        force=args.force,
        author=args.author,
        version=args.mod_version,
        report_path=args.report_out,
    )
    print(report.summary())
    return 0 if report.ok else 2


if __name__ == '__main__':
    raise SystemExit(main())
