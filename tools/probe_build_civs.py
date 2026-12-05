"""Inspect a build's civilization wiring after the tech-tree realignment."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

BUILD = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    ROOT / 'test-mods' / 'raw-datamod-uplift'
DAT = BUILD / 'resources' / '_common' / 'dat'


def main():
    document, issues = jsondata.load_json(DAT / 'civilizations.json')
    civs = document['civilization_list']
    print(f'{BUILD}')
    print(f'civs: {len(civs)}  issues: {issues or "none"}')
    for entry in civs[1:9]:
        print(f"  {entry['internal_name']:<16} tree={entry.get('tech_tree_name'):<14} "
              f"data={entry.get('data_name')}")

    folder = DAT / 'CivTechTrees'
    files = sorted(path.stem for path in folder.glob('*.json')) if folder.is_dir() else []
    trees = {entry.get('tech_tree_name') for entry in civs
             if entry.get('tech_tree_name')}
    print(f'tree files      : {len(files)}')
    print(f'names with space: {[name for name in files if " " in name]}')
    print(f'trees no file   : {sorted(trees - set(files))}')
    print(f'files no tree   : {sorted(set(files) - trees)}')

    sample = folder / f'{files[1]}.json' if len(files) > 1 else None
    if sample is not None:
        tree_doc, _ = jsondata.load_json(sample)
        print(f'{sample.name} civ_id = {tree_doc.get("civ_id")!r}')

    strings = BUILD / 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'
    history = BUILD / 'resources/en/history'
    widgetui = BUILD / 'widgetui'
    print(f'strings file    : {strings.is_file()} '
          f'({strings.stat().st_size if strings.is_file() else 0} bytes)')
    print(f'history files   : {len(list(history.glob("*")))}')
    print(f'widgetui files  : {len(list(widgetui.glob("*")))}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
