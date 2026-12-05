"""Determine what the top-level `unit_headers` array in a DE DAT is indexed by."""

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
    headers = dat.unit_headers
    units = dat.civs[0].units

    print(f'unit_headers entries : {len(headers)}')
    print(f'exists == 1          : {sum(1 for h in headers if h.exists)}')
    print(f'last exists index    : {max((i for i, h in enumerate(headers) if h.exists), default=None)}')
    print(f'units in civ 0       : {len(units)}')
    print()
    print(f'{"id":>5} {"unit name":<28} {"type":>4} {"hdr_exists":>10} '
          f'{"hdr_tasks":>9} {"unit_tasks":>10}')
    sample = list(range(0, 10)) + [13, 35, 83, 93, 109, 448, 550, 900, 1699, 1700,
                                   1701, 1702, 2000, 2500, 2749]
    for uid in sample:
        if uid >= len(units):
            continue
        unit = units[uid]
        header = headers[uid] if uid < len(headers) else None
        unit_tasks = None
        if unit is not None:
            for attr in ('creatable', 'building', 'type_50'):
                obj = getattr(unit, attr, None)
                tasks = getattr(obj, 'tasks', None) if obj is not None else None
                if tasks:
                    unit_tasks = f'{attr}:{len(tasks)}'
                    break
        print(f'{uid:>5} {unit.name if unit else "<null>":<28} '
              f'{unit.type if unit else -1:>4} '
              f'{header.exists if header else "-":>10} '
              f'{len(header.task_list) if header and header.task_list else 0:>9} '
              f'{unit_tasks or "-":>10}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
