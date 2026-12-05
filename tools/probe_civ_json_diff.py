"""Compare the mod's original civilizations.json with the uplifted copy."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'
INSTALL = (_paths.local_mods_dir() / 'aoe2-uplift_raw-datamod_smoketest_20260926_7fa29fbb')
REL = 'resources/_common/dat/civilizations.json'


def report(label, path):
    text = path.read_text(encoding='utf-8-sig')
    strict_ok = True
    strict_error = ''
    try:
        json.loads(text)
    except json.JSONDecodeError as error:
        strict_ok = False
        strict_error = f'{error.msg} at {error.pos}'
    document, issues = jsondata.load_json(path)
    civs = document['civilization_list']
    print(f'{label}')
    print(f'  bytes={len(text):,}  strict_json={"ok" if strict_ok else strict_error}')
    print(f'  repairs={issues or "none"}')
    print(f'  civs={len(civs)}  first={civs[1]["internal_name"]!r}  '
          f'last={civs[-1]["internal_name"]!r}')
    return document


def main():
    source = report('MOD (original)', MOD / REL)
    built = report('BUILD', BUILD / REL)
    installed = report('INSTALLED', INSTALL / REL)
    print()
    print(f'build == source    : {built == source}')
    print(f'installed == build : {installed == built}')
    if built != source:
        for index, (a, b) in enumerate(zip(source['civilization_list'],
                                           built['civilization_list'])):
            if a != b:
                differing = [key for key in set(a) | set(b)
                             if a.get(key) != b.get(key)]
                print(f'  civ[{index}] {a.get("internal_name")!r} differs in '
                      f'{differing}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
