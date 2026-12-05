"""Which base game version is a mod actually derived from?

Loads the mod once and measures, for each candidate base, what fraction of the
base's units it still contains by identity. That decides whether the lineage
between two real game versions can be applied to the mod.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift.identity import key_for  # noqa: E402

REFERENCE = _paths.reference_data_dir()
CANDIDATES = {
    'pre (Jul 2024)': REFERENCE / 'Pre-Chronicles' / 'resources' / '_common' / 'dat',
    'patch (Oct 2024)': REFERENCE / 'Patch Chronicles' / 'resources' / '_common' / 'dat',
    'post (Nov 2024)': REFERENCE / 'Post-Chronicles' / 'resources' / '_common' / 'dat',
    'now (installed)': _paths.game_dat_dir(),
}
MODS = {
    'RaW data fix': (_paths.local_mods_dir() / 'RaW data fix' / 'resources' / '_common' / 'dat'),
    'RaW datamod (official)': (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)' / 'resources' / '_common' / 'dat'),
}


def agreement(source_entries: list, base_entries: list, space: str = 'unit') -> tuple:
    """Fraction of sampled base entries present in the source, with counts."""
    source_keys = {key_for(space, entry) for entry in source_entries
                   if entry is not None}
    step = max(1, len(base_entries) // 400)
    checked = [entry for index, entry in enumerate(base_entries)
               if index % step == 0 and entry is not None]
    found = sum(1 for entry in checked if key_for(space, entry) in source_keys)
    return (found / len(checked) if checked else 0.0), found, len(checked)


def main() -> int:
    for mod_name, mod_path in MODS.items():
        if not mod_path.is_dir():
            print(f'{mod_name}: missing')
            continue
        mod = Dataset.load(mod_path)
        mod_units = mod.dat.civs[0].units
        mod_keys = {key_for('unit', entry) for entry in mod_units
                    if entry is not None}
        print(f'== {mod_name}')
        print(f'   version={mod.dat.version} civs={len(mod.dat.civs)} '
              f'units={len(mod_units)} distinct unit keys={len(mod_keys)}')
        for label, base_path in CANDIDATES.items():
            if not base_path.is_dir():
                continue
            base = Dataset.load(base_path)
            fraction, found, checked = agreement(mod_units, base.dat.civs[0].units)
            print(f'   vs {label:<18} units={len(base.dat.civs[0].units):<5} '
                  f'contains {fraction:6.1%} of that base ({found}/{checked} sampled)')
            del base
        print()
        del mod
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
