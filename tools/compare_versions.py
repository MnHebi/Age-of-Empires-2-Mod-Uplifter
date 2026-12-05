"""Compare the reference patch levels: what actually moved between them.

Usage:
    py -3.12 tools/compare_versions.py [--from NAME] [--to NAME]

Prints, per ID space, the alignment between two patch levels plus the named
entries the newer level inserted - i.e. the new line-up a mod has to fit into.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import lineage, paths, spaces  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift.identity import describe_entry  # noqa: E402

REFERENCE = paths.reference_data_dir()
LEVELS = {
    'pre': 'Pre-Chronicles',
    'patch': 'Patch Chronicles',
    'post': 'Post-Chronicles',
    'now': None,  # installed game
}
INSTALLED = paths.game_dat_dir()


def dat_dir(level: str) -> Path:
    name = LEVELS[level]
    return INSTALLED if name is None else REFERENCE / name / 'resources' / '_common' / 'dat'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--from', dest='source', default='pre', choices=LEVELS)
    parser.add_argument('--to', dest='target', default='post', choices=LEVELS)
    parser.add_argument('--spaces', default='unit,tech,effect,graphic',
                        help='comma separated ID spaces to compare')
    parser.add_argument('--inserts', type=int, default=25,
                        help='how many inserted entries to name per space')
    args = parser.parse_args()

    source_dir = dat_dir(args.source)
    target_dir = dat_dir(args.target)
    print(f'from {args.source}: {source_dir}')
    print(f'to   {args.target}: {target_dir}\n')

    source = Dataset.load(source_dir)
    target = Dataset.load(target_dir)
    print(f'{args.source:<6} version={source.dat.version} civs={len(source.dat.civs)} '
          f'units={len(source.dat.civs[0].units)} techs={len(source.dat.techs)} '
          f'effects={len(source.dat.effects)} graphics={len(source.dat.graphics)}')
    print(f'{args.target:<6} version={target.dat.version} civs={len(target.dat.civs)} '
          f'units={len(target.dat.civs[0].units)} techs={len(target.dat.techs)} '
          f'effects={len(target.dat.effects)} graphics={len(target.dat.graphics)}')
    print()

    for name in args.spaces.split(','):
        name = name.strip()
        if name not in spaces.SPACES:
            print(f'unknown space {name!r}')
            continue
        result = lineage.compute(name, source.entries(name), target.entries(name))
        print(f'== {result.summary()}')
        deltas = lineage.shifts(result)
        top = sorted(deltas.items(), key=lambda item: -item[1])[:6]
        print(f'   shifts (id delta: how many entries): {top}')

        # Where the newest insertions sit tells the author which IDs are now
        # taken by the patch.
        inserted = sorted(result.new_only)
        runs = _runs(inserted)
        print(f'   new-only entries: {len(inserted)} in {len(runs)} run(s), '
              f'largest runs {sorted((len(r) for r in runs), reverse=True)[:4]}')
        if args.inserts:
            print(f'   first inserted:')
            for index in inserted[:args.inserts]:
                print(f'     +{index:<6} {describe_entry(name, target.entries(name)[index])[:70]}')
        if result.old_only[:5]:
            print('   removed e.g.:')
            for index in result.old_only[:5]:
                print(f'     -{index:<6} {describe_entry(name, source.entries(name)[index])[:70]}')
        print()
    return 0


def _runs(indices: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for index in indices:
        if runs and index == runs[-1][-1] + 1:
            runs[-1].append(index)
        else:
            runs.append([index])
    return runs


if __name__ == '__main__':
    raise SystemExit(main())
