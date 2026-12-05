"""Compare a working current-patch Rome at War data set against my uplift.

`RaW data fix` is an install-local mod that supplies Rome at War data for the
current game. Its file set and civilizations.json are therefore a golden
reference for what a working uplift looks like.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
FIX = (_paths.local_mods_dir() / 'RaW data fix')
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'

REL = 'resources/_common/dat/civilizations.json'


def load(label, path):
    if not path.is_file():
        print(f'{label:<22} MISSING {path}')
        return None, None
    document, issues = jsondata.load_json(path)
    civs = document['civilization_list']
    keys = set()
    for entry in civs:
        keys |= set(entry)
    print(f'{label:<22} bytes={path.stat().st_size:<7} civs={len(civs):<4} '
          f'fields={len(keys)}')
    return civs, keys


def main():
    print('== civilizations.json, by source')
    base_civs, base_keys = load('current base', GAME / 'resources/_common/dat' / 'civilizations.json')
    fix_civs, fix_keys = load('RaW data fix', FIX / REL)
    mod_civs, mod_keys = load('official datamod', MOD / REL)
    build_civs, build_keys = load('my uplift build', BUILD / REL)

    print()
    print('== field presence')
    fields = sorted((base_keys or set()) | (fix_keys or set()) | (mod_keys or set()))
    print(f'{"field":<38}{"base":<7}{"RaW fix":<9}{"datamod":<9}{"build":<7}')
    for field in fields:
        row = f'{field:<38}'
        for keys in (base_keys, fix_keys, mod_keys, build_keys):
            row += f'{"yes" if field in keys else "-":<9}'
        print(row)

    if fix_civs:
        print()
        print('== RaW data fix: first entries')
        for entry in fix_civs[:5]:
            print(f'  {entry["internal_name"]:<16} tree={entry.get("tech_tree_name"):<16} '
                  f'data={entry.get("data_name"):<18} '
                  f'desc_id={entry.get("tech_tree_description_string_id")}')
        trees = {entry.get('tech_tree_name') for entry in fix_civs
                 if entry.get('tech_tree_name')}
        folder = FIX / 'resources/_common/dat/CivTechTrees'
        files = {path.stem for path in folder.glob('*.json')} if folder.is_dir() else set()
        print(f'  tech_tree_names={len(trees)} files={len(files)}')
        print(f'  trees with no file : {sorted(trees - files)}')
        print(f'  files with no tree : {sorted(files - trees)}')

    if build_civs:
        build_trees = {entry.get('tech_tree_name') for entry in build_civs
                       if entry.get('tech_tree_name')}
        folder = BUILD / 'resources/_common/dat/CivTechTrees'
        build_files = {path.stem for path in folder.glob('*.json')}
        print()
        print('== my build')
        print(f'  tech_tree_names={len(build_trees)} files={len(build_files)}')
        print(f'  names containing a space: '
              f'{sorted(name for name in build_files if " " in name)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
