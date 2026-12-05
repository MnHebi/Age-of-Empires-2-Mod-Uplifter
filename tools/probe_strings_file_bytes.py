"""Compare the modded-strings files byte for byte, looking for a BOM or defect."""

import codecs
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
FIX = (_paths.local_mods_dir() / 'RaW data fix')
V2 = (_paths.local_mods_dir() / 'aoe2-uplift_raw-datamod_smoketest_v2_20260926')
REL = 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'


def describe(label, path):
    if not path.is_file():
        print(f'{label:<26} MISSING')
        return None
    data = path.read_bytes()
    head = data[:8]
    bom = data.startswith(codecs.BOM_UTF8)
    text = data.decode('utf-8-sig')
    lines = text.splitlines()
    entries = sum(1 for line in lines
                  if line.strip() and line.split(' ')[0].isdigit())
    print(f'{label:<26} bytes={len(data):<8} BOM={bom!s:<5} '
          f'crlf={data.count(bytes([13, 10])):<7} lines={len(lines):<7} '
          f'entries={entries}')
    print(f'{"":<26} first bytes: {head!r}')
    print(f'{"":<26} first line : {lines[0][:70]!r}')
    return data


def main():
    mod = describe('datamod (source art)', MOD / REL)
    fix = describe('RaW data fix (working)', FIX / REL)
    v2 = describe('my v2 install', V2 / REL)
    base_modded = describe('base modded strings', GAME / 'resources/en/strings'
                           / 'key-value/key-value-modded-strings-utf8.txt')

    if mod and fix:
        print()
        print(f'fix vs datamod: lengths {len(fix)} vs {len(mod)} '
              f'(difference {len(fix) - len(mod)})')
        common = min(len(mod), len(fix))
        first_diff = next((index for index in range(common)
                           if mod[index] != fix[index]), None)
        print(f'first differing byte: {first_diff}')
        if first_diff is not None:
            print(f'  datamod: {mod[max(0, first_diff - 20):first_diff + 30]!r}')
            print(f'  fix    : {fix[max(0, first_diff - 20):first_diff + 30]!r}')
    if v2 and mod:
        print(f'my v2 copy identical to datamod: {v2 == mod}')
    if base_modded:
        print(f'base modded strings (entries)  : '
              f'{base_modded.decode("utf-8-sig")[:200]!r}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
