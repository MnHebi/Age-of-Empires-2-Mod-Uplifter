"""Compare the `era` / `hud_style` vocabularies the civ entries use."""

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
FIX = (_paths.local_mods_dir() / 'RaW data fix')
V2 = (_paths.local_mods_dir() / 'aoe2-uplift_raw-datamod_smoketest_v2_20260926')
DAT = 'resources/_common/dat'


def civ_values(label, directory):
    document, _ = jsondata.load_json(directory / DAT / 'civilizations.json')
    civs = document['civilization_list']
    eras = Counter(entry.get('era') for entry in civs)
    styles = Counter(entry.get('hud_style') for entry in civs)
    print(f'{label:<24} eras={dict(eras)}')
    print(f'{"":<24} hud_styles={dict(styles)}')
    return set(eras), set(styles)


def eras_file(label, path):
    if not path.is_file():
        print(f'{label:<24} MISSING')
        return set()
    document, _ = jsondata.load_json(path)
    names = {entry.get('Name') for entry in document} \
        if isinstance(document, list) else set()
    print(f'{label:<24} era names in eras.json = {sorted(names)}')
    return names


def main():
    print('== civilizations.json vocabularies')
    base_eras, base_styles = civ_values('current base', GAME)
    fix_eras, fix_styles = civ_values('RaW data fix', FIX)
    mod_eras, mod_styles = civ_values('official datamod', MOD)
    v2_eras, v2_styles = civ_values('my v2 build', V2)

    print()
    print('== eras.json')
    defined_base = eras_file('current base', GAME / DAT / 'eras.json')
    defined_fix = eras_file('RaW data fix', FIX / DAT / 'eras.json')
    defined_mod = eras_file('official datamod', MOD / DAT / 'eras.json')

    print()
    print(f'mod eras not defined by the base eras.json : '
          f'{sorted(mod_eras - defined_base)}')
    print(f'mod eras defined by the FIX eras.json      : '
          f'{sorted(mod_eras & defined_fix)}')
    print(f'every mod era defined somewhere            : '
          f'{not (mod_eras - (defined_base | defined_fix | defined_mod))}')
    print(f'mod hud_styles unknown to the base         : '
          f'{sorted(mod_styles - base_styles)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
