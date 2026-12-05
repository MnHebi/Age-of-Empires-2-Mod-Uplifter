"""The companion's atlas sheets next to the game's, and the civ icon tables.

The question this answers after a build: does every sheet still hold every row
the game has (so nothing resolves to nothing), how many rows were added for the
mod's own art, and what each civilization's icon table now points at.

Usage: py -3.12 tools/probe_atlas_sheets.py [companion-dir]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GAME_WIDGETUI = (_paths.game_install_dir() / 'widgetui')
COMPANION = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    ROOT / 'test-mods' / 'ui-companion' / 'widgetui')


def sheets(document: dict) -> dict[str, dict]:
    return {entry['AtlasDef']['Name']: entry['AtlasDef']
            for entry in document.get('AtlasTextures', [])
            if isinstance(entry.get('AtlasDef'), dict)}


def main() -> int:
    game = sheets(json.loads((GAME_WIDGETUI / 'materials.json')
                             .read_text(encoding='utf-8-sig')))
    companion = sheets(json.loads((COMPANION / 'materials.json')
                                  .read_text(encoding='utf-8-sig')))
    print(f'{"sheet":<20} {"game":<18} {"companion":<18} rows')
    for name in sorted(set(game) | set(companion)):
        mine, theirs = companion.get(name), game.get(name)
        left = (f'{int(theirs["MaxWidth"])}x{int(theirs["MaxHeight"])}'
                f'/{len(theirs.get("Textures", []))}' if theirs else '-')
        right = (f'{int(mine["MaxWidth"])}x{int(mine["MaxHeight"])}'
                 f'/{len(mine.get("Textures", []))}' if mine else '-')
        note = ''
        if theirs and mine:
            their_names = {row['RefName'] for row in theirs.get('Textures', [])}
            mine_names = {row['RefName'] for row in mine.get('Textures', [])}
            lost = their_names - mine_names
            added = mine_names - their_names
            note = (f'LOST {len(lost)} game rows!' if lost
                    else f'all game rows kept; +{len(added)} of the mod\'s own')
        elif mine:
            note = 'sheet only the mod has'
        print(f'{name:<20} {left:<18} {right:<18} {note}')

    icons = json.loads((COMPANION / 'icons.json').read_text(encoding='utf-8-sig'))
    print('\nciv icon tables (index -> what it draws):')
    for key in ('001', '003', '004', '020', '034'):
        row = [icons.get(section, {}).get(key, '')
               for section in ('CivTechTree', 'CivEmblem', 'InGameCivEmblem')]
        print(f'   {key}  {row[0]:<32} {row[1]:<28} {row[2]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
