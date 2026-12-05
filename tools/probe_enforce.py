"""Check whether re-running the self-index pass on the output changes anything."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import verify  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift.uplift import _enforce_self_index  # noqa: E402

OUT = ROOT / 'data' / 'out' / 'raw-uplift-test' / 'resources' / '_common' / 'dat'


def main() -> int:
    dat = Dataset.load(OUT).dat
    before = verify.verify_dat(dat)
    print(f'before re-enforcing: self-index bad spaces = {list(before.self_index)}')
    fixed = _enforce_self_index(dat)
    print(f'_enforce_self_index corrected {fixed} fields')
    after = verify.verify_dat(dat)
    print(f'after re-enforcing : self-index bad spaces = {list(after.self_index)}')
    if after.self_index:
        indices = after.self_index['unit']
        print(f'  still stale: {len(indices)} occurrences, '
              f'distinct={len(set(indices))}')

    unit = dat.civs[0].units[2616]
    print(f'\nciv0 unit[2616]: name={unit.name!r} id={unit.id} '
          f'copy_id={unit.copy_id} base_id={unit.base_id}')
    for index in (2615, 2616, 2617, 2634, 2635):
        entry = dat.civs[0].units[index]
        print(f'  [{index}] {entry.name!r:<24} id={entry.id}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
