"""When did each civilizations.json field appear, and which does the mod lack?"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

REFERENCE = _paths.reference_data_dir()
GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')

SOURCES = {
    'pre (Jul 2024)': REFERENCE / 'Pre-Chronicles' / 'resources/_common/dat',
    'patch (Oct 2024)': REFERENCE / 'Patch Chronicles' / 'resources/_common/dat',
    'post (Nov 2024)': REFERENCE / 'Post-Chronicles' / 'resources/_common/dat',
    'now (installed)': GAME / 'resources/_common/dat',
    'MOD (source)': MOD / 'resources/_common/dat',
    'BUILD': ROOT / 'test-mods/raw-datamod-uplift/resources/_common/dat',
}


def main() -> int:
    tables = {}
    for label, directory in SOURCES.items():
        path = directory / 'civilizations.json'
        if not path.is_file():
            print(f'{label:<18} MISSING')
            continue
        document, _ = jsondata.load_json(path)
        civs = document['civilization_list']
        keys = set()
        for entry in civs:
            keys |= set(entry)
        tables[label] = keys
        named = sum(1 for entry in civs if entry.get('name_string_id'))
        print(f'{label:<18} civs={len(civs):<4} fields={len(keys):<3} '
              f'with name_string_id={named}')

    print()
    everything = set()
    for keys in tables.values():
        everything |= keys
    header = f'{"field":<38}' + ''.join(f'{label[:12]:<14}' for label in tables)
    print(header)
    for field in sorted(everything):
        row = f'{field:<38}'
        for label in tables:
            row += f'{"yes" if field in tables[label] else "-":<14}'
        print(row)

    print()
    mod_keys = tables.get('MOD (source)', set())
    now_keys = tables.get('now (installed)', set())
    print(f'fields the current game has that the mod lacks: '
          f'{sorted(now_keys - mod_keys)}')
    print(f'fields the mod has that the current game lacks: '
          f'{sorted(mod_keys - now_keys)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
