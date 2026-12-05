"""Shape of the widgetui JSON files, to choose a safe merge policy."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = (_paths.game_install_dir() / 'widgetui')
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)' / 'widgetui')
GRAPHICS = (_paths.local_mods_dir() / '170036_Rome at War Graphics - Part 1 of 2 (Official Datamod also required)' / 'widgetui')

NAMES = ('materials.json', 'icons.json', 'screentechtree.json',
         'techtreepreviewpanel.json')


def describe(label, path):
    if not path.is_file():
        print(f'  {label:<26} MISSING')
        return
    document, issues = jsondata.load_json(path)
    kind = type(document).__name__
    if isinstance(document, dict):
        keys = list(document)
        shapes = {type(document[key]).__name__ for key in keys}
        counts = {key: (len(document[key]) if hasattr(document[key], '__len__')
                        else '-') for key in keys[:3]}
        print(f'  {label:<26} dict, {len(keys)} keys, value types {shapes}')
        print(f'  {"":<26} first keys {keys[:3]} sizes {counts}')
    else:
        print(f'  {label:<26} {kind}, {len(document)} entries')
    if issues:
        print(f'  {"":<26} issues: {issues}')


def main():
    for name in NAMES:
        print(f'== {name}')
        describe('base game', GAME / name)
        describe('datamod', MOD / name)
        describe('graphics 1', GRAPHICS / name)
        if (GAME / name).is_file() and (MOD / name).is_file():
            base, _ = jsondata.load_json(GAME / name)
            mod, _ = jsondata.load_json(MOD / name)
            if isinstance(base, dict) and isinstance(mod, dict):
                shared = set(base) & set(mod)
                print(f'  shared keys {len(shared)}; mod-only {len(set(mod) - set(base))}'
                      f'; base-only {len(set(base) - set(mod))}')
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
