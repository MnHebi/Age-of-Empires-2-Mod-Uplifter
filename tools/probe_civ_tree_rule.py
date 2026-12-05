"""Validate the rule: tech_tree_name = the vanilla tree name of the civ's slot.

The slot is identified by `data_name` (e.g. BRITON-CIV), looked up in the base
game's civilizations.json. Checked against the working `RaW data fix` data.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = _paths.game_install_dir()
FIX = (_paths.local_mods_dir() / 'RaW data fix')
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
DAT = 'resources/_common/dat'


def main():
    base, _ = jsondata.load_json(GAME / 'resources/_common/dat/civilizations.json')
    by_data_name = {}
    for entry in base['civilization_list']:
        name = entry.get('data_name')
        if name:
            by_data_name[name] = entry.get('tech_tree_name')

    for label, path in (('RaW data fix', FIX), ('official datamod', MOD)):
        document, _ = jsondata.load_json(path / DAT / 'civilizations.json')
        civs = document['civilization_list']
        matches = mismatches = unresolved = 0
        problems = []
        for entry in civs:
            predicted = by_data_name.get(entry.get('data_name'))
            actual = entry.get('tech_tree_name')
            if predicted is None:
                unresolved += 1
                problems.append(f"  no base slot for data_name="
                                f"{entry.get('data_name')!r} "
                                f"({entry['internal_name']}, tree={actual})")
            elif predicted == actual:
                matches += 1
            else:
                mismatches += 1
                problems.append(f"  {entry['internal_name']:<16} "
                                f"data={entry.get('data_name'):<18} "
                                f"actual={actual:<16} predicted={predicted}")
        print(f'== {label}: {len(civs)} civs')
        print(f'   rule matches {matches}, differs {mismatches}, '
              f'no base slot {unresolved}')
        for line in problems[:14]:
            print(line)
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
