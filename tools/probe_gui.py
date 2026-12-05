"""Diagnose the broken GUI: text markup and widgetui material references."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'
GRAPHICS = (_paths.local_mods_dir() / '170036_Rome at War Graphics - Part 1 of 2 (Official Datamod also required)')


def lines_with(path, needle, limit=4):
    if not path.is_file():
        return []
    found = []
    for line in path.read_text(encoding='utf-8-sig', errors='replace').splitlines():
        if needle in line:
            found.append(line.strip())
            if len(found) >= limit:
                break
    return found


def main():
    print('== text markup: does the mod use the current bold tags?')
    for label, directory in (('base game', GAME / 'resources/en/strings/key-value'),
                             ('datamod', MOD / 'resources/en/strings/key-value')):
        for name in sorted(p.name for p in directory.glob('*.txt')):
            hits = lines_with(directory / name, 'Unique Unit')
            for hit in hits[:2]:
                print(f'  {label:<10} {name:<40} {hit[:78]}')

    print()
    print('== widgetui: which files does each side ship?')
    for label, root in (('base game', GAME / 'widgetui'),
                        ('datamod', MOD / 'widgetui'),
                        ('graphics 1', GRAPHICS / 'widgetui')):
        files = sorted(p.name for p in root.glob('*.json')) if root.is_dir() else []
        sizes = {p.name: p.stat().st_size for p in root.glob('*.json')} \
            if root.is_dir() else {}
        print(f'  {label:<10} {len(files)} json files: '
              + ', '.join(f'{n}({sizes[n] // 1024}k)' for n in files))

    print()
    print('== widgetui: material names referenced vs available')
    for label, root in (('base game', GAME / 'widgetui'),
                        ('datamod', MOD / 'widgetui')):
        materials = root / 'materials.json'
        icons = root / 'icons.json'
        if not materials.is_file():
            print(f'  {label}: no materials.json')
            continue
        document, issues = jsondata.load_json(materials)
        names = set(document) if isinstance(document, dict) else set()
        icon_doc, icon_issues = jsondata.load_json(icons) if icons.is_file() else ({}, [])
        print(f'  {label:<10} materials={len(names)} '
              f'icons={len(icon_doc) if hasattr(icon_doc, "__len__") else 0} '
              f'issues={bool(issues or icon_issues)}')
        if label == 'datamod' and names:
            base_doc, _ = jsondata.load_json(GAME / 'widgetui/materials.json')
            missing = sorted(names - set(base_doc))
            print(f'             materials the current game does NOT have: '
                  f'{len(missing)} e.g. {missing[:4]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
