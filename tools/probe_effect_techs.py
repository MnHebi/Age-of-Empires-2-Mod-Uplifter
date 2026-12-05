"""Resolve which effect parameters carry tech IDs, using real tech names."""

import sys
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))

from genieutils.datfile import DatFile  # noqa: E402

DAT = (_paths.game_dat_dir() / 'empires2_x2_p1.dat')

TYPES = (8, 101, 102, 103)


def main() -> int:
    dat = DatFile.parse(DAT)
    units = dat.civs[0].units
    techs = dat.techs

    def tech_name(tid: int) -> str:
        return techs[tid].name if 0 <= tid < len(techs) else '?'

    def unit_name(uid: int) -> str:
        return units[uid].name if 0 <= uid < len(units) and units[uid] else '?'

    print(f'techs={len(techs)} units={len(units)}\n')
    for cmd_type in TYPES:
        seen_a: dict[int, int] = {}
        seen_d: dict[int, int] = {}
        samples = []
        for effect in dat.effects:
            for cmd in effect.effect_commands:
                if cmd.type != cmd_type:
                    continue
                seen_a[cmd.a] = seen_a.get(cmd.a, 0) + 1
                seen_d[int(cmd.d)] = seen_d.get(int(cmd.d), 0) + 1
                if len(samples) < 6:
                    samples.append(cmd)
        print(f'=== type {cmd_type}')
        print(f'    distinct a = {sorted(seen_a)[:18]}')
        print(f'    distinct d = {sorted(seen_d)[:18]}')
        for cmd in samples:
            print(f'    a={cmd.a:<6} -> tech={tech_name(cmd.a)!r:<24} '
                  f'unit={unit_name(cmd.a)!r:<22} b={cmd.b:<5} c={cmd.c:<4} '
                  f'd={cmd.d:g} -> tech={tech_name(int(cmd.d))!r}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
