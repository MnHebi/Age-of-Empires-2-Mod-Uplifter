"""Chase the `VALUE FOR LOCSTRINGID: <id>` the game showed on one civ tile."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
V2 = (_paths.local_mods_dir() / 'aoe2-uplift_raw-datamod_smoketest_v2_20260926')
TARGET = 310279


def strings_of(path):
    table = {}
    if not path.is_file():
        return table
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        head, _, tail = line.strip().partition(' ')
        if head.isdigit():
            table[int(head)] = tail.strip().strip('"')
    return table


def cite(label, table):
    value = table.get(TARGET)
    print(f'  {label:<58} {"-> " + repr(value) if value else "absent"}')


def main():
    print(f'looking for string id {TARGET}')
    for label, path in (
        ('base  key-value-strings-utf8.txt',
         GAME / 'resources/en/strings/key-value/key-value-strings-utf8.txt'),
        ('base  key-value-modded-strings-utf8.txt (605 B)',
         GAME / 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'),
        ('datamod key-value-modded-strings-utf8.txt',
         MOD / 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'),
        ('v2 build key-value-modded-strings-utf8.txt',
         V2 / 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'),
    ):
        cite(label, strings_of(path))

    print()
    print('civilizations.json entries naming that id:')
    for label, path in (
        ('base', GAME / 'resources/_common/dat/civilizations.json'),
        ('datamod', MOD / 'resources/_common/dat/civilizations.json'),
        ('v2 build', V2 / 'resources/_common/dat/civilizations.json'),
    ):
        document, _ = jsondata.load_json(path)
        hits = [entry for entry in document['civilization_list']
                if entry.get('name_string_id') == TARGET]
        print(f'  {label:<10} {[(e["internal_name"], e.get("tech_tree_name")) for e in hits]}')

    print()
    print('all datamod civs: name id -> string in its own strings file')
    document, _ = jsondata.load_json(MOD / 'resources/_common/dat/civilizations.json')
    table = strings_of(MOD / 'resources/en/strings/key-value'
                       / 'key-value-modded-strings-utf8.txt')
    for entry in document['civilization_list'][:40]:
        sid = entry.get('name_string_id')
        print(f'  {entry["internal_name"]:<16} id={sid:<9} '
              f'-> {table.get(sid, "<absent>")}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
