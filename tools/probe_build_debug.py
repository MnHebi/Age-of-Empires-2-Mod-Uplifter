"""Run a real uplift and trace the unit self-index invariant through the steps."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import refs, spaces  # noqa: E402
from aoe2_uplift.uplift import (  # noqa: E402
    UpliftContext, _enforce_self_index, _overlay_units, _unit_header_resolution,
)

SOURCE = (_paths.local_mods_dir() / 'RaW data fix' / 'resources' / '_common' / 'dat')
TARGET = _paths.game_dat_dir()

LO, HI = 2600, 2670


def stale(units) -> list[int]:
    return [i for i, u in enumerate(units)
            if u is not None and u.id != i]


def main() -> int:
    context = UpliftContext.create(SOURCE, TARGET)
    plan = context.proposed_plan()
    resolved = plan.resolve(context.lineages)
    _unit_header_resolution(resolved)
    dat = context.target.dat
    dat.civs = list(context.source.dat.civs)

    mapping = resolved['unit'].mapping
    print(f'unit mapping size={len(mapping)} '
          f'max new id={max(mapping.values())}')
    print(f'old ids 2600..2660 -> new: '
          f'{ {k: mapping.get(k) for k in range(LO, HI, 6)} }')
    targets = sorted(v for v in mapping.values() if LO <= v < HI)
    print(f'new ids landing in {LO}..{HI}: {len(targets)} slots, '
          f'monotonic={targets == sorted(set(targets))}')

    outcome = _Outcome('unit', 'follow')
    roots: list = []
    _overlay_units(dat, context, resolved['unit'], outcome, roots,
                   collect_roots=False)
    print(f'\nafter overlay: stale ids in civ0 {LO}..{HI} '
          f'= {[i for i in stale(dat.civs[0].units) if LO <= i < HI]}')

    fixed = _enforce_self_index(dat)
    print(f'enforcement corrected {fixed} fields')
    print(f'after enforce: stale ids in civ0 {LO}..{HI} '
          f'= {[i for i in stale(dat.civs[0].units) if LO <= i < HI]}')

    space_maps = {name: dict(res.mapping) for name, res in resolved.items()
                  if res.policy != 'target'}
    for civ in dat.civs:
        refs.apply_remap(civ, space_maps)
    print(f'after apply_remap over civs: stale ids in civ0 {LO}..{HI} '
          f'= {[i for i in stale(dat.civs[0].units) if LO <= i < HI]}')
    print(f'whole civ0 stale count: {len(stale(dat.civs[0].units))}')

    seen: dict[int, list[int]] = {}
    for index, unit in enumerate(dat.civs[0].units):
        if unit is not None:
            seen.setdefault(id(unit), []).append(index)
    dupes = {k: v for k, v in seen.items() if len(v) > 1}
    print(f'duplicate unit objects within civ0: {len(dupes)}')
    for key, indices in list(dupes.items())[:5]:
        print(f'  object at indices {indices}')
    return 0


class _Outcome:
    def __init__(self, space, policy):
        self.space = space
        self.policy = policy
        self.placed = 0
        self.inherited = 0
        self.dropped = 0
        self.inferred = 0
        self.collisions: list = []
        self.overflowing: list = []
        self.unplaced: list = []


if __name__ == '__main__':
    raise SystemExit(main())
