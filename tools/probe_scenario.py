"""Report which terrain ids a scenario or campaign map uses.

Usage:
    py -3.12 tools/probe_scenario.py "<file.aoe2scenario|file.aoe2campaign>" ...
        [--dat "<path to a dat folder or empires2_x2_p1.dat>"] [--mod-dat]

With `--dat` the ids are printed with the terrain names of that data set, so a
map can be checked against the mod's terrain numbering and the game's side by
side. Two lists are printed by default: the current game's terrains and, when
`--mod-dat` is given, the mod's.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402
sys.path.insert(0, str(ROOT / 'tools' / 'vendor'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import scenario  # noqa: E402
from genieutils.datfile import DatFile  # noqa: E402

GAME_DAT = _paths.game_dat_dir()
MOD_DAT = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)' / 'resources' / '_common' / 'dat')


def dat_path(argument: str) -> Path:
    path = Path(argument)
    if path.is_dir():
        path = path / 'empires2_x2_p1.dat'
    return path


def terrain_names(path: Path) -> list[str]:
    dat = DatFile.parse(path)
    return [f'{terrain.name} / {terrain.name_2}' for terrain in dat.terrain_block.terrains]


def main() -> int:
    arguments = sys.argv[1:]
    files: list[str] = []
    game_names = mod_names = None
    index = 0
    while index < len(arguments):
        item = arguments[index]
        if item == '--dat' and index + 1 < len(arguments):
            game_names = terrain_names(dat_path(arguments[index + 1]))
            index += 2
            continue
        if item == '--mod-dat' and index + 1 < len(arguments):
            mod_names = terrain_names(dat_path(arguments[index + 1]))
            index += 2
            continue
        files.append(item)
        index += 1
    for argument in files:
        path = Path(argument)
        print(f'\n=== {path.name}')
        found = scenario.layers_of(path)
        if not found:
            print('  no map found in this file')
            continue
        for offset, version, layer in found:
            print(f'  stream at {offset}, scenario format {version:.2f}')
            print(layer.summary())
            for terrain_id, count in layer.terrain_ids()[:14]:
                game = (repr(game_names[terrain_id]) if game_names
                        and terrain_id < len(game_names) else '?')
                mod = (repr(mod_names[terrain_id]) if mod_names
                       and terrain_id < len(mod_names) else '?')
                print(f'      id {terrain_id:>3}  {count:>7} tiles   game={game}   mod={mod}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
