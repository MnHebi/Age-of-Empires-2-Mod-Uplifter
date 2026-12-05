"""Show where civilization display names come from, and whether they are missing.

The DAT and civilizations.json carry a *string id* per civilization; the text
itself lives in the language key-value string file. A data mod that overrides
civilizations must therefore also ship its strings file, or the game resolves
those ids against the vanilla strings and shows vanilla names.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
GAME = _paths.game_install_dir()
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'

KEY = 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'
VANILLA = 'resources/en/strings/key-value/key-value-strings-utf8.txt'


def load_strings(path: Path) -> dict[int, str]:
    """Read `id "text"` lines from a DE key-value string file."""
    table: dict[int, str] = {}
    if not path.is_file():
        return table
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('//'):
            continue
        head, _, tail = line.partition(' ')
        if not head.isdigit():
            continue
        table[int(head)] = tail.strip().strip('"')
    return table


def main() -> int:
    document, _ = jsondata.load_json(MOD / 'resources' / '_common' / 'dat'
                                    / 'civilizations.json')
    civs = document['civilization_list']
    mod_strings = load_strings(MOD / KEY)
    vanilla_strings = load_strings(GAME / VANILLA)

    print(f'mod civs                 : {len(civs)}')
    print(f'mod strings entries      : {len(mod_strings)}  ({KEY.split("/")[-1]})')
    print(f'vanilla strings entries  : {len(vanilla_strings)}  ({VANILLA.split("/")[-1]})')
    print()
    print(f'{"civ":<16} {"string id":>9}  {"mod string":<20} {"vanilla string":<20}')
    for entry in civs[:12]:
        name = entry['internal_name']
        sid = entry.get('name_string_id')
        mod_name = mod_strings.get(sid, '<absent>')
        vanilla_name = vanilla_strings.get(sid, '<absent>')
        print(f'{name:<16} {sid:>9}  {mod_name[:20]:<20} {vanilla_name[:20]:<20}')

    covered = sum(1 for entry in civs
                  if entry.get('name_string_id') in mod_strings)
    print(f'\nciv name ids present in the mod strings: {covered}/{len(civs)}')

    missing = [name for name in (KEY, VANILLA)
               if not (BUILD / name).is_file()]
    print(f'\nstring files present in the uplift build: '
          f'{2 - len(missing)}/2; missing: {missing}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
