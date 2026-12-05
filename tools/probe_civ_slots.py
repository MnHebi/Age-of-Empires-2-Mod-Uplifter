"""Which tech-tree file each civilization of a build reads, and under what name.

The current game resolves a civilization by its `tech_tree_name` and loads
`CivTechTrees/<that name>.json`, so a mod's civilization reads whichever file
its slot is named after - not the name the mod gives the civilization. This is
the table that matters when reading (or retiring) per-civilization content:
the mod's own tree is what the game uses for its civilizations.

Usage: py -3.12 tools/probe_civ_slots.py [mod-dir]
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402
sys.path.insert(0, str(ROOT / 'tools' / 'vendor'))

from genieutils.datfile import DatFile          # noqa: E402
from aoe2_uplift import jsondata                # noqa: E402

BUILD = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    ROOT / 'test-mods' / 'raw-datamod-uplift')
DATA = BUILD / 'resources' / '_common' / 'dat'
GAME = _paths.game_dat_dir()


def main() -> int:
    dat = DatFile.parse(DATA / 'empires2_x2_p1.dat')
    civs = jsondata.load(DATA, 'civilizations.json').document['civilization_list']
    mod_strings = jsondata.load_strings(
        BUILD / jsondata.STRINGS_DIR / jsondata.MODDED_STRINGS)
    base = jsondata.load_strings(jsondata.base_strings_path(GAME))
    files = {path.stem for path in (DATA / 'CivTechTrees').glob('*.json')}
    print(f'dat civs {len(dat.civs)}  json civs {len(civs)}  '
          f'tree files {len(files)}')
    for index, entry in enumerate(civs):
        dat_name = dat.civs[index].name if index < len(dat.civs) else '?'
        identifier = entry.get('name_string_id')
        shown = mod_strings.get(identifier) or base.get(identifier)
        tree = entry.get('tech_tree_name')
        print(f'{index:>3} dat={dat_name:<16} '
              f'internal={str(entry.get("internal_name")):<24} '
              f'data_name={str(entry.get("data_name")):<18} '
              f'tree={str(tree):<12} '
              f'file={"yes" if tree in files else "NO":<3} '
              f'shown={shown!r}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
