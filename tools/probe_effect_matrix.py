"""Characterise every effect-command type present in the base DAT.

For each type, report value distributions of a/b/c against every ID space so we
can classify each parameter as a unit/tech/graphic/sound/resource/attribute
reference or a plain scalar.
"""

import collections
import sys
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))

from genieutils.datfile import DatFile  # noqa: E402

DAT = (_paths.game_dat_dir() / 'empires2_x2_p1.dat')


def name_of(units: list, uid: int) -> str:
    if 0 <= uid < len(units) and units[uid] is not None:
        return units[uid].name
    return '?'


def main() -> int:
    dat = DatFile.parse(DAT)
    units = dat.civs[0].units
    spaces = {
        'unit': len(units),
        'tech': len(dat.techs),
        'graphic': len(dat.graphics),
        'sound': len(dat.sounds),
        'effect': len(dat.effects),
        'terrain': len(dat.terrain_block.terrains),
    }
    print('space sizes: ' + ', '.join(f'{k}={v}' for k, v in spaces.items()))
    print()

    per_type: dict[int, list] = collections.defaultdict(list)
    for index, effect in enumerate(dat.effects):
        for cmd in effect.effect_commands:
            per_type[cmd.type].append((cmd.a, cmd.b, cmd.c, cmd.d, effect.name))

    for cmd_type in sorted(per_type):
        rows = per_type[cmd_type]
        print(f'=== type {cmd_type}  n={len(rows)}')
        for label, idx in (('a', 0), ('b', 1), ('c', 2)):
            values = [r[idx] for r in rows]
            stats = ' '.join(
                f'{key}={sum(1 for v in values if 0 <= v < size) / len(values):.2f}'
                for key, size in spaces.items()
            )
            print(f'    {label}: min={min(values):<7} max={max(values):<8} '
                  f'distinct={len(set(values)):<5} {stats}')
        ds = [r[3] for r in rows]
        print(f'    d: min={min(ds):<9.2f} max={max(ds):<10.2f}')
        for row in rows[:3]:
            print(f'    e.g. a={row[0]} ({name_of(units, row[0])}) '
                  f'b={row[1]} ({name_of(units, row[1])}) c={row[2]} d={row[3]:g}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
