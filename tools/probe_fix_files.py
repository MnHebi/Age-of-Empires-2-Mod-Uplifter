"""Full file inventory of the working `RaW data fix`, and its string overrides."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = _paths.game_install_dir()
FIX = (_paths.local_mods_dir() / 'RaW data fix')
V2 = (_paths.local_mods_dir() / 'aoe2-uplift_raw_datamod_smoketest_v2_20260926')


def inventory(label, root):
    files = [path for path in root.rglob('*') if path.is_file()]
    outside = [path for path in files
               if 'CivTechTrees' not in path.parts]
    print(f'== {label}: {len(files)} files, '
          f'{sum(path.stat().st_size for path in files):,} bytes')
    for path in sorted(outside):
        relative = path.relative_to(root)
        print(f'   {path.stat().st_size:>10,}  {relative}')
    trees = [path for path in files if 'CivTechTrees' in path.parts]
    print(f'   CivTechTrees/*.json: {len(trees)} files')
    print()


def main():
    inventory('RaW data fix (working)', FIX)
    inventory('my v2 build', V2)

    fix_strings = {}
    path = FIX / 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        head, _, tail = line.strip().partition(' ')
        if head.isdigit():
            fix_strings[int(head)] = tail.strip().strip('"')

    base, _ = jsondata.load_json(GAME / 'resources/_common/dat/civilizations.json')
    print('== does the fix override the VANILLA civ name ids?')
    for entry in base['civilization_list'][:14]:
        sid = entry.get('name_string_id')
        print(f'   {entry["internal_name"]:<14} vanilla id={sid:<8} '
              f'fix says={fix_strings.get(sid, "<not overridden>")!r}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
