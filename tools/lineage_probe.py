"""Exercise the lineage engine on real datasets and on a synthetic shift."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401  (installs the vendored genieutils path)
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift import lineage, paths, spaces  # noqa: E402
from aoe2_uplift.identity import describe_entry  # noqa: E402

GAME_DATA = paths.game_dat_dir()
MOD_DATA = paths.local_mods_dir() / 'RaW data fix' / 'resources' / '_common' / 'dat'


def synthetic_shift_test() -> None:
    """Delete two units and insert five; check lineage recovers positions."""
    base = Dataset.load(GAME_DATA)
    units = list(base.dat.civs[0].units)

    older = units[:1000] + units[1002:]            # remove ids 1000 and 1001
    older = older[:40] + units[9999:10004] + older[40:]  # insert 5 at 40

    result = lineage.compute('unit', older, units)
    print(f'  {result.summary()}')

    # Every surviving unit must map back to its own position in the new data.
    expected: dict[int, int] = {}
    for new_index, unit in enumerate(units):
        if new_index == 1000 or new_index == 1001:
            continue
        old_index = new_index
        if new_index >= 1002:
            old_index -= 2
        if new_index < 40:
            pass
        else:
            old_index += 5
        expected[old_index] = new_index

    wrong = [old for old, new in expected.items()
             if result.mapping.get(old) != new]
    print(f'  recovered {len(expected) - len(wrong)}/{len(expected)} positions '
          f'exactly; wrong={wrong[:5]}')


def main() -> int:
    print('== synthetic shift test')
    synthetic_shift_test()

    print('\n== real datasets')
    base = Dataset.load(GAME_DATA)
    mod = Dataset.load(MOD_DATA)
    for label, dataset in (('base', base), ('mod', mod)):
        layout = dataset.layout()
        print(f'  {label}: {layout["version"]} civs={layout["civs"]} '
              f'units={layout["units"]} techs={layout["techs"]} '
              f'graphics={layout["graphics"]} effects={layout["effects"]}')
        print(f'         monolithic_civTechTrees={layout["monolithic_civ_tech_trees"]} '
              f'per_civ={layout["per_civ_tech_trees"]} '
              f'linkedTechs={layout["linked_techs"]}')

    print('\n== lineage: mod (old) -> base (new)')
    for space in ('unit', 'graphic', 'tech', 'effect', 'sound'):
        result = lineage.compute(space, mod.entries(space), base.entries(space))
        print(f'  {result.summary()}')
        delta = lineage.shifts(result)
        top = sorted(delta.items(), key=lambda item: -item[1])[:4]
        print(f'    most common shifts: {top}')
        if result.old_only[:3]:
            samples = ', '.join(
                describe_entry(space, mod.entries(space)[index])
                for index in result.old_only[:3])
            print(f'    dropped e.g.: {samples}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
