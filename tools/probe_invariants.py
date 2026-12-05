"""Check structural invariants the uplift engine wants to rely on."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.dataset import Dataset  # noqa: E402

TARGETS = {
    'base': _paths.game_dat_dir(),
    'chronicles': (_paths.game_install_dir() / 'modes' / 'Pompeii' / 'resources' / '_common' / 'dat'),
    'mod': (_paths.local_mods_dir() / 'RaW data fix' / 'resources' / '_common' / 'dat'),
}


def report_invariant(label: str, entries: list, attr: str) -> None:
    mismatched = [i for i, entry in enumerate(entries)
                  if entry is not None and getattr(entry, attr, i) != i]
    print(f'    {label}.{attr} == index for {len(entries) - len(mismatched)}/'
          f'{len(entries)}'
          + (f'  first mismatches: {mismatched[:5]}' if mismatched else ''))


def main() -> int:
    for name, path in TARGETS.items():
        if not path.is_dir():
            print(f'== {name}: missing ({path})')
            continue
        dataset = Dataset.load(path)
        print(f'== {name}  ({dataset.dat.version})')
        report_invariant('units(civ0)', dataset.dat.civs[0].units, 'id')
        report_invariant('graphics', dataset.dat.graphics, 'id')
        report_invariant('sounds', dataset.dat.sounds, 'id')

        # Are the DE copy fields self-indexing, or references to other units?
        civs = dataset.dat.civs
        for attr in ('copy_id', 'base_id'):
            mismatches = 0
            checked = 0
            for civ_index, civ in enumerate(civs):
                for index, unit in enumerate(civ.units):
                    if unit is None:
                        continue
                    checked += 1
                    if getattr(unit, attr) != index:
                        mismatches += 1
            print(f'    {attr} != index: {mismatches}/{checked}')

        civ_mismatch = 0
        total = 0
        for civ_index, civ in enumerate(civs):
            for unit in civ.units:
                if unit is None:
                    continue
                total += 1
                if unit.civilization != civ_index:
                    civ_mismatch += 1
        print(f'    unit.civilization != owning civ index: {civ_mismatch}/{total}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
