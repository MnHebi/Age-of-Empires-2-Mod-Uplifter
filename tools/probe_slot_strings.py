"""Does the mod override the vanilla name ids of the civ slots it occupies?

The lobby appears to name a civilization by its *slot* (the vanilla civ its
tech tree points at). If so, renaming a civ means redefining that vanilla
civilization's name string, not inventing a new id.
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


def strings_of(path):
    table = {}
    if not path.is_file():
        return table
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        head, _, tail = line.strip().partition(' ')
        if head.isdigit():
            table[int(head)] = tail.strip().strip('"')
    return table


def main():
    base, _ = jsondata.load_json(GAME / 'resources/_common/dat/civilizations.json')
    by_data = {entry.get('data_name'): entry
               for entry in base['civilization_list'] if entry.get('data_name')}
    mod_strings = strings_of(MOD / 'resources/en/strings/key-value'
                             / 'key-value-modded-strings-utf8.txt')
    fix_strings = strings_of(FIX / 'resources/en/strings/key-value'
                             / 'key-value-modded-strings-utf8.txt')

    document, _ = jsondata.load_json(MOD / 'resources/_common/dat/civilizations.json')
    print(f'{"civ":<16}{"slot":<20}{"slot name id":<13}{"datamod strings":<20}'
          f'{"fix strings":<20}')
    hits = 0
    for entry in document['civilization_list'][1:16]:
        slot = by_data.get(entry.get('data_name'))
        sid = slot.get('name_string_id') if slot else None
        mod_value = mod_strings.get(sid, '-')
        fix_value = fix_strings.get(sid, '-')
        if mod_value != '-' or fix_value != '-':
            hits += 1
        print(f'{entry["internal_name"]:<16}{str(entry.get("data_name")):<20}'
              f'{str(sid):<13}{mod_value[:18]:<20}{fix_value[:18]:<20}')
    print(f'\nentries overriding the slot name id: {hits}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
