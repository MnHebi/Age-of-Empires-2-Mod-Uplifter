"""Detail of the working `RaW data fix` civ wiring, as a migration template."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

FIX = (_paths.local_mods_dir() / 'RaW data fix')
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
DAT = 'resources/_common/dat'


def strings_of(path):
    table = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        head, _, tail = line.partition(' ')
        if head.isdigit():
            table[int(head)] = tail.strip().strip('"')
    return table


def main():
    fix_json, _ = jsondata.load_json(FIX / DAT / 'civilizations.json')
    mod_json, _ = jsondata.load_json(MOD / DAT / 'civilizations.json')
    fix_civs = fix_json['civilization_list']
    mod_civs = mod_json['civilization_list']
    fix_strings = strings_of(FIX / 'resources/en/strings/key-value'
                             / 'key-value-modded-strings-utf8.txt')

    print(f'{"civ":<16}{"data_name":<20}{"datamod tree":<16}{"fix tree":<16}'
          f'{"name id":<9}fix string')
    for index in range(1, 14):
        a = mod_civs[index]
        b = fix_civs[index]
        sid = b.get('name_string_id')
        print(f'{b["internal_name"]:<16}{b.get("data_name"):<20}'
              f'{a.get("tech_tree_name"):<16}{b.get("tech_tree_name"):<16}'
              f'{sid:<9}{fix_strings.get(sid, "?")}')

    trees = [c.get('tech_tree_name') for c in fix_civs if c.get('tech_tree_name')]
    print()
    print(f'fix: civs={len(fix_civs)} distinct tech_tree_names={len(set(trees))}')
    folder = FIX / DAT / 'CivTechTrees'
    files = sorted(path.stem for path in folder.glob('*.json'))
    print(f'fix: CivTechTrees files={len(files)}')
    print(f'fix: filenames with a space  : '
          f'{[name for name in files if " " in name]}')
    print(f'fix: trees not matching a file: {sorted(set(trees) - set(files))}')

    monolithic, _ = jsondata.load_json(FIX / DAT / 'civTechTrees.json')
    mono_ids = [c['civ_id'] for c in monolithic['civs']]
    print(f'fix: monolithic civ_ids={len(mono_ids)}')
    print(f'fix: monolithic ids with a space: '
          f'{[name for name in mono_ids if " " in name]}')
    print(f'fix: monolithic ids == tree names: {set(mono_ids) == set(trees)}')

    sample = folder / f'{files[1]}.json'
    tree_doc, _ = jsondata.load_json(sample)
    print(f'fix: {sample.name} civ_id field = {tree_doc.get("civ_id")!r}')

    covered = sum(1 for c in fix_civs if c.get('name_string_id') in fix_strings)
    print(f'fix: civ name ids resolved by its strings: {covered}/{len(fix_civs)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
