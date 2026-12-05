"""Do two mod civilizations share one vanilla slot, and what does Persians map to?"""

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'


def main():
    mod_json, _ = jsondata.load_json(
        MOD / 'resources/_common/dat/civilizations.json')
    build_json, _ = jsondata.load_json(
        BUILD / 'resources/_common/dat/civilizations.json')
    base_json, _ = jsondata.load_json(
        GAME / 'resources/_common/dat/civilizations.json')

    for label, document in (('source mod', mod_json), ('my build', build_json)):
        civs = document['civilization_list']
        slots = Counter(entry.get('data_name') for entry in civs)
        trees = Counter(entry.get('tech_tree_name') for entry in civs)
        print(f'== {label}: {len(civs)} civs')
        print(f'   duplicate data_name slots: '
              f'{ {k: v for k, v in slots.items() if v > 1} }')
        print(f'   duplicate tech_tree_names: '
              f'{ {k: v for k, v in trees.items() if v > 1} }')
        for entry in civs:
            if 'pers' in (entry.get('internal_name') or '').lower() \
                    or 'pers' in (entry.get('data_name') or '').lower():
                print(f'   Persian entry: internal={entry.get("internal_name")!r} '
                      f'tree={entry.get("tech_tree_name")!r} '
                      f'data={entry.get("data_name")!r} '
                      f'name_id={entry.get("name_string_id")}')

    strings = {}
    for line in (BUILD / 'resources/en/strings/key-value'
                 / 'key-value-modded-strings-utf8.txt'
                 ).read_text(encoding='utf-8-sig').splitlines():
        head, _, tail = line.strip().partition(' ')
        if head.isdigit():
            strings[int(head)] = tail.strip().strip('"')
    print()
    print(f'build strings: 10278 -> {strings.get(10278)!r} '
          f'(the vanilla Persians id)')

    base_persians = [entry for entry in base_json['civilization_list']
                     if entry.get('internal_name') == 'Persians']
    for entry in base_persians:
        print(f'base Persians: name_id={entry.get("name_string_id")} '
              f'tree={entry.get("tech_tree_name")} data={entry.get("data_name")}')
    achaemenids = [entry for entry in base_json['civilization_list']
                   if 'achaemen' in (entry.get('internal_name') or '').lower()]
    print(f'base Achaemenids entries: '
          f'{[(e.get("name_string_id"), e.get("tech_tree_name")) for e in achaemenids]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
