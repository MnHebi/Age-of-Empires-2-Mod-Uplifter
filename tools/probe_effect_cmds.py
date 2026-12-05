"""Infer which EffectCommand fields carry ID references, from real data.

For every effect-command `type`, report the value distribution of fields
a/b/c/d so we can tell an attribute id from a unit/tech/graphic reference.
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


def main() -> int:
    dat = DatFile.parse(DAT)
    n_units = len(dat.civs[0].units)
    n_techs = len(dat.techs)
    n_graphics = len(dat.graphics)
    print(f'units={n_units} techs={n_techs} graphics={n_graphics} '
          f'effects={len(dat.effects)}\n')

    per_type: dict[int, list] = collections.defaultdict(list)
    for effect in dat.effects:
        for cmd in effect.effect_commands:
            per_type[cmd.type].append((cmd.a, cmd.b, cmd.c, cmd.d))

    for cmd_type in sorted(per_type):
        rows = per_type[cmd_type]
        print(f'type {cmd_type:>3}  n={len(rows):>5}')
        for idx, label in enumerate('abcdef'):
            if label == 'd':
                break
            values = [r[idx] for r in rows]
            lo, hi = min(values), max(values)
            distinct = len(set(values))
            in_unit = sum(1 for v in values if 0 <= v < n_units)
            print(f'      {label}: min={lo:<7} max={hi:<8} distinct={distinct:<5} '
                  f'in_unit_range={in_unit / len(values):.2f}')
        print(f'      d: min={min(r[3] for r in rows):<7.2f} '
              f'max={max(r[3] for r in rows):<8.2f}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
