"""Triage data mods as uplift candidates. Read only - nothing is written.

For each path (a mod root or a `dat` folder) this prints what a candidate is,
what the uplift could not see, and - the measurement that matters most - how
much actually *moved* between the candidate's base and the installed game. A
candidate built on a patch that only appended has a flat shift histogram and
exercises the lineage least, which is why Rome at War alone was not enough.

Usage:
    py -3.12 tools/triage_candidates.py <path> [<path> ...]
    py -3.12 tools/triage_candidates.py <path> --against "<data dir>"
    py -3.12 tools/triage_candidates.py <path> --fast     (skip the lineage)

The lineage step parses both data sets, so a run over several candidates takes
minutes; `--fast` keeps it to one parse each.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import paths, refs, spaces, verify  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift.lineage import shifts  # noqa: E402
from aoe2_uplift.resources import mod_root_of  # noqa: E402
from aoe2_uplift.uplift import UpliftContext  # noqa: E402

GAME = paths.game_dat_dir()


def triage(path: Path, against: Path, fast: bool) -> bool:
    """Print one candidate's report. False if it could not be read at all."""
    print(f'=== {path}')
    try:
        dataset = Dataset.load(path)
    except Exception as error:  # noqa: BLE001 - a candidate may be anything
        print(f'    cannot read: {error}')
        return False

    layout = dataset.layout()
    print(f'    DAT {layout["version"]}  civs {layout["civs"]}  '
          f'units {layout["units"]}  techs {layout["techs"]}  '
          f'effects {layout["effects"]}  graphics {layout["graphics"]}  '
          f'sounds {layout["sounds"]}')
    tree = ('per-civ folder' if layout['per_civ_tech_trees']
            else 'monolithic' if layout['monolithic_civ_tech_trees']
            else 'none')
    print(f'    tech tree {tree} ({layout["per_civ_tech_trees"]} files);  '
          f'side data: {", ".join(layout["side_data"]) or "none"}')
    root = mod_root_of(dataset.data_dir) or dataset.data_dir
    extras = [name for name in ('widgetui', 'resources/en/strings',
                                'resources/en/history')
              if (root / name).exists()]
    print(f'    mod root {root.name!r}; carries {", ".join(extras) or "nothing outside the DAT"}')
    if layout['civs'] > 1:
        lengths = {len(civ.units) for civ in dataset.dat.civs}
        print(f'    per-civ unit tables: {len(dataset.dat.civs)} civs, '
              f'sizes {sorted(lengths)[:3]}{"..." if len(lengths) > 3 else ""}')

    check = verify.verify_dat(dataset.dat)
    print(f'    the mod as shipped: {check.refs_checked:,} references, '
          f'{sum(check.out_of_range.values())} out of range in '
          f'{len(check.out_of_range)} fields, '
          f'{len(check.self_index)} spaces with stale self-index fields')
    for (space, where), count in check.out_of_range.most_common(3):
        print(f'      {space}.{where} x{count}  '
              f'e.g. {", ".join(check.examples.get((space, where), [])[:2])}')

    counts = refs.audit(dataset.dat)
    print(f'    the remapper does not touch {len(counts)} int fields '
          f'({sum(counts.values())} occurrences); most frequent:')
    for (class_name, field), count in sorted(counts.items(),
                                             key=lambda item: -item[1])[:3]:
        print(f'      {class_name}.{field} x{count}')

    if fast:
        print()
        return True
    try:
        context = UpliftContext.create(dataset.data_dir, against)
    except Exception as error:  # noqa: BLE001
        print(f'    lineage against {against}: failed ({error})\n')
        return True
    print(f'    lineage against {against.name}:')
    for name in spaces.SPACES:
        result = context.lineages[name]
        matched = len(result.matches)
        if not matched and not result.new_only and not result.old_only:
            continue
        top = sorted(shifts(result).items(), key=lambda item: -item[1])[:3]
        print(f'      {name:<18} matched {matched:<5} '
              f'new {len(result.new_only):<5} dropped {len(result.old_only):<5} '
              f'| shifts {", ".join(f"{delta:+d}x{count}" for delta, count in top)}')
    print()
    return True


def main() -> int:
    paths = [Path(arg) for arg in sys.argv[1:] if not arg.startswith('-')]
    if not paths:
        print(__doc__)
        return 2
    against = GAME
    if '--against' in sys.argv:
        against = Path(sys.argv[sys.argv.index('--against') + 1])
    fast = '--fast' in sys.argv
    print(f'against: {against}\n')
    failures = 0
    for path in paths:
        failures += not triage(path, against, fast)
    print(f'{len(paths) - failures} of {len(paths)} candidates read; '
          f'nothing was written')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
