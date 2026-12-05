"""Inspect the uplifted output: reparse it and explain stale self-index fields."""

import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift import spaces  # noqa: E402

OUT = ROOT / 'data' / 'out' / 'raw-uplift-test' / 'resources' / '_common' / 'dat'


def main() -> int:
    dataset = Dataset.load(OUT)
    dat = dataset.dat
    print(f'output reparsed OK: {dat.version}, civs={len(dat.civs)}, '
          f'units/civ={len(dat.civs[0].units)}')

    per_index: collections.Counter = collections.Counter()
    detail: dict[int, tuple] = {}
    object_ids: collections.Counter = collections.Counter()
    for civ_index, civ in enumerate(dat.civs):
        for index, unit in enumerate(civ.units):
            if unit is None:
                continue
            object_ids[id(unit)] += 1
            if unit.id != index or unit.copy_id != index or unit.base_id != index:
                per_index[index] += 1
                detail.setdefault(index, (unit.name, unit.id, unit.copy_id,
                                          unit.base_id, civ_index))

    print(f'\ndistinct unit indices with a stale self-index field: {len(per_index)}')
    print(f'occurrences (index x civs): {sum(per_index.values())}')
    print(f'unit objects appearing more than once: '
          f'{sum(1 for count in object_ids.values() if count > 1)}')
    for index in sorted(detail)[:10]:
        name, uid, copy_id, base_id, civ_index = detail[index]
        print(f'  index {index:<6} name={name!r:<26} id={uid:<6} copy_id={copy_id:<6} '
              f'base_id={base_id:<6} first civ={civ_index} count={per_index[index]}')

    print('\nfirst 20 unit names per civ 0 around the affected range:')
    for index in range(2612, 2626):
        unit = dat.civs[0].units[index]
        print(f'  [{index}] {unit.name if unit else "<empty>"}')

    lengths = spaces.space_lengths(dat)
    print(f'\nspace lengths: {lengths}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
