"""The civilization name, description and emblem a build actually shows.

Two display fields are resolved by the *slot*, not by the mod's civ:

* the name and the tech-tree description are read from the string ids the
  game's own `civilizations.json` entry for that slot carries, which is why
  `jsondata.slot_name_overrides` redefines the slot's name string;
* the emblem and tech-tree image paths are the mod's own.

The tech-tree descriptions live at one string id per civ, and a mod's
`civilizations.json` (this one, Rome at War's) has no
`tech_tree_description_string_id` at all - so its descriptions, written at the
ids of *its* line-up, are read for whichever civilizations now occupy those
slots, and every civilization shows another one's text.

Usage: py -3.12 tools/probe_civ_display.py [mod-dir]
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

from aoe2_uplift import jsondata  # noqa: E402

BUILD = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    ROOT / 'test-mods' / 'raw-datamod-uplift')
GAME = _paths.game_dat_dir()
BASE = (_paths.reference_data_dir() / 'Pre-Chronicles' / 'resources' / '_common' / 'dat')


def load(path: Path) -> list[dict]:
    return jsondata.load(path, 'civilizations.json').document['civilization_list']


def main() -> int:
    mod = load(BUILD / 'resources' / '_common' / 'dat')
    game = load(GAME)
    base = load(BASE)
    base_strings = jsondata.load_strings(jsondata.base_strings_path(GAME))
    mod_strings = jsondata.load_strings(
        BUILD / jsondata.STRINGS_DIR / jsondata.MODDED_STRINGS)

    def text(identifier) -> str:
        if identifier is None:
            return '(none)'
        value = mod_strings.get(identifier) or base_strings.get(identifier)
        return ' '.join(str(value).split())[:44] if value else '(no string)'

    by_data = {entry.get('data_name'): entry for entry in game}
    missing = sum(1 for entry in mod
                  if 'tech_tree_description_string_id' not in entry)
    print(f'{len(mod)} mod civilizations, {len(game)} in the game, '
          f'{len(base)} in the pre-Chronicles base')
    print(f'mod entries without tech_tree_description_string_id: {missing}')
    print('\nthe text at the id each civilization\'s slot reads is the mod\'s own '
          'text for that civilization (the "index id" column is the id the '
          'mod wrote it at, which the uplift re-slots onto the slot)')
    print(f'{"i":>3}  {"mod civ":<14} {"slot":<16} {"name id":>7} '
          f'{"shown name":<14} {"desc id":>8}  description it shows')
    for index, entry in enumerate(mod):
        slot = by_data.get(entry.get('data_name'), {})
        read_id = slot.get('tech_tree_description_string_id')
        # The game numbers a civ's description by its index, and that is the id
        # a mod built on an earlier patch wrote its own text for.
        own_id = game[index].get('tech_tree_description_string_id') \
            if index < len(game) else None
        name_id = slot.get('name_string_id')
        shown = mod_strings.get(name_id) or base_strings.get(name_id)
        print(f'{index:>3}  {str(entry.get("internal_name")):<14} '
              f'{str(entry.get("data_name")):<16} {str(name_id):>7} '
              f'{str(shown)[:10]:<14} {str(read_id):>8}  {text(read_id)}')
    print('\n--- what the mod writes and what the game looks for, as paths')
    for entry in mod[:4]:
        print(f'   {entry.get("internal_name"):<14} '
              f'emblem={entry.get("emblem_image_path")} '
              f'techtree={entry.get("tech_tree_image_path")}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
