"""List every type-102 command with a set `a`, to settle what `a` references."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.dataset import Dataset  # noqa: E402

GAME_DATA = _paths.game_dat_dir()


def main() -> int:
    dat = Dataset.load(GAME_DATA).dat
    units = dat.civs[0].units
    techs = dat.techs
    rows = []
    for effect_index, effect in enumerate(dat.effects):
        for cmd in effect.effect_commands:
            if cmd.type == 102 and cmd.a != -1:
                rows.append((effect_index, effect.name, cmd))

    print(f'{len(rows)} type-102 commands have a != -1\n')
    for effect_index, effect_name, cmd in rows:
        unit = units[cmd.a] if 0 <= cmd.a < len(units) else None
        tech = techs[int(cmd.d)] if 0 <= int(cmd.d) < len(techs) else None
        print(f'  effect[{effect_index}] {effect_name!r:<28} '
              f'a={cmd.a:<6} -> unit={unit.name if unit else "OUT OF RANGE":<24} '
              f'b={cmd.b:<4} c={cmd.c:<4} d={cmd.d:g} -> tech='
              f'{tech.name if tech else "OUT OF RANGE"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
