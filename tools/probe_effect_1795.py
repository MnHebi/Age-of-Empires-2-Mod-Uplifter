"""Inspect effect 1145, where a type-102 command holds a value outside tech range."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.dataset import Dataset  # noqa: E402

GAME_DATA = _paths.game_dat_dir()


def main() -> int:
    dataset = Dataset.load(GAME_DATA)
    dat = dataset.dat
    units = dat.civs[0].units
    techs = dat.techs

    effect = dat.effects[1145]
    print(f'effect 1145 name = {effect.name!r}, '
          f'{len(effect.effect_commands)} commands')
    for index, cmd in enumerate(effect.effect_commands):
        tech_a = techs[cmd.a].name if 0 <= cmd.a < len(techs) else '-'
        unit_a = (units[cmd.a].name if 0 <= cmd.a < len(units)
                  and units[cmd.a] else '-')
        tech_d = techs[int(cmd.d)].name if 0 <= int(cmd.d) < len(techs) else '-'
        unit_d = (units[int(cmd.d)].name if 0 <= int(cmd.d) < len(units)
                  and units[int(cmd.d)] else '-')
        print(f'  [{index:>2}] type={cmd.type:<4} a={cmd.a:<6} b={cmd.b:<5} '
              f'c={cmd.c:<4} d={cmd.d:g}')
        print(f'        a as tech={tech_a!r} as unit={unit_a!r}')
        print(f'        d as tech={tech_d!r} as unit={unit_d!r}')

    print()
    print('techs referencing effect 1145:')
    for index, tech in enumerate(techs):
        if tech.effect_id == 1145:
            print(f'  tech[{index}] {tech.name!r} civ={tech.civ}')

    print()
    for value in (1795, 2415, 2417, 535, 1104):
        unit = units[value] if value < len(units) else None
        print(f'  unit[{value}] = {unit.name if unit else "-"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
