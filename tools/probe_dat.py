"""Quick probe: parse the installed AoE2 DE datasets and report structure.

Usage: py -3.12 tools/probe_dat.py [path-to-dat ...]
"""

import sys
import time
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))

from genieutils.datfile import DatFile  # noqa: E402

GAME_DAT = (_paths.game_dat_dir() / 'empires2_x2_p1.dat')
MOD_DAT = (_paths.local_mods_dir() / 'RaW data fix' / 'resources' / '_common' / 'dat' / 'empires2_x2_p1.dat')


def describe(path: Path) -> None:
    start = time.time()
    dat = DatFile.parse(path)
    elapsed = time.time() - start
    print(f'--- {path}')
    print(f'    version        : {dat.version!r}')
    print(f'    parse time     : {elapsed:.1f}s')
    print(f'    civs           : {len(dat.civs)}')
    print(f'    techs          : {len(dat.techs)}')
    print(f'    effects        : {len(dat.effects)}')
    print(f'    graphics       : {len(dat.graphics)}')
    print(f'    sounds         : {len(dat.sounds)}')
    print(f'    unit_headers   : {len(dat.unit_headers)}')
    for civ in dat.civs[:3]:
        print(f'    civ[{civ.units and dat.civs.index(civ)}] name={civ.name!r} '
              f'units={len(civ.units)} tech_tree_id={civ.tech_tree_id}')
    unit_counts = {len(c.units) for c in dat.civs}
    print(f'    units per civ  : {sorted(unit_counts)}')
    sizes = sorted(len(c.units) for c in dat.civs)
    print(f'    max unit id    : {sizes[-1] - 1}')
    civ0 = dat.civs[0]
    print('    sample units (civ0):')
    for uid in (0, 1, 4, 35, 38, 83, 93, 448, 1900):
        if uid < len(civ0.units):
            u = civ0.units[uid]
            if u is None:
                print(f'      [{uid}] <null>')
                continue
            print(f'      [{uid}] type={u.type} id={u.id} name={u.name!r} '
                  f'name_dll={u.language_dll_name} base_id={u.base_id} '
                  f'copy_id={u.copy_id} civ={u.civilization}')


def main() -> int:
    paths = [Path(p) for p in sys.argv[1:]] or [GAME_DAT, MOD_DAT]
    for path in paths:
        if not path.exists():
            print(f'--- {path}\n    MISSING')
            continue
        describe(path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
