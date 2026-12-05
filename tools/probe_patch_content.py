"""Did a built data set leave anything out that the patch it lifted onto had?

The failure this catches is invisible to every other check: an uplift that only
walks the spaces it places content into can drop a patch entry without any
reference going out of range. The entry is simply gone, and the game notices
when something addresses it by ID - a map placing a tree or a neutral animal,
a scenario spawning a unit the patch added. Rome at War's uplift lost 215 such
units (the Three Kingdoms trees and neutrals at 1870+) and overwrote 590 more,
which is what crashed maps that use them.

So this compares two data sets by *identity*, per ID space: what the reference
has that the build no longer does. An entry that moved is not lost.

What has to survive is narrower than "every entry of the reference": a total
conversion replaces the base's own content on purpose, unit for unit and
graphic for graphic. What it may not do is lose what the patch *added* since the
mod was written, so with `--based-on` the check is exactly that: every identity
the reference has and the base did not is still in the build.

Usage:
    py -3.12 tools/probe_patch_content.py <built data dir> \
        --based-on <base data dir> [<reference data dir>] [--allow <space>]
    py -3.12 tools/probe_patch_content.py <built data dir> --all

The reference defaults to the installed game data. `--allow <space>` names a
space whose entries may differ because the build owns it (the default is `civ`:
a data mod defines its own civilization line-up). `--all` compares every entry
by identity instead, which is informative rather than a failure condition for a
total conversion. Exit code is 1 when something that had to survive is missing.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import triage, verify  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402


def main() -> int:
    positional: list[str] = []
    base_dir = None
    allowed = ['civ']
    everything = '--all' in sys.argv
    arguments = sys.argv[1:]
    index = 0
    while index < len(arguments):
        item = arguments[index]
        if item == '--based-on':
            base_dir = triage.data_dir_of(Path(arguments[index + 1]))
            index += 2
            continue
        if item == '--allow':
            allowed.append(arguments[index + 1])
            index += 2
            continue
        if not item.startswith('--'):
            positional.append(item)
        index += 1
    if not positional:
        print(__doc__)
        return 2
    built_dir = triage.data_dir_of(Path(positional[0]))
    reference_dir = (triage.data_dir_of(Path(positional[1]))
                     if len(positional) > 1 else triage.GAME_DAT_DIR)

    print(f'built    : {built_dir}')
    print(f'reference: {reference_dir}')
    reference = Dataset.load(reference_dir)
    snapshot = verify.content_snapshot(reference.dat)
    wanted = snapshot
    if base_dir is not None and not everything:
        base = Dataset.load(base_dir)
        print(f'base     : {base_dir}')
        base_keys = {name: set(keys) for name, keys in
                     verify.content_snapshot(base.dat).items()}
        wanted = {name: {key: index for key, index in keys.items()
                         if key not in base_keys.get(name, set())}
                  for name, keys in snapshot.items()}
        print(f'the patch added {sum(len(v) for v in wanted.values())} entries '
              f'since that base')
    print(f'reference has {sum(len(v) for v in wanted.values())} entries '
          f'being checked across {len(wanted)} spaces')
    for name, entries in sorted(wanted.items()):
        if entries:
            print(f'    {name:<20} {len(entries)}')

    built = Dataset.load(built_dir)
    lost = verify.lost_since(wanted, built.dat, in_place=True)
    print()
    print(lost.summary())
    unexpected = {name: items for name, items in lost.missing.items()
                  if name not in allowed}
    if allowed and lost.total:
        print()
        print('spaces allowed to differ (the build owns them): '
              + ', '.join(allowed))
        for name in allowed:
            if name in lost.missing:
                print(f'    {name}: {len(lost.missing[name])} entries')
    print()
    if unexpected:
        print(f'FAIL: {sum(len(v) for v in unexpected.values())} entries the '
              f'reference has are missing from the build')
        return 1
    print('OK: every entry the reference has is still in the build')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
