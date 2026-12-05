"""Find any civilization in a build whose name string does not resolve."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

GAME = _paths.game_install_dir()
BUILD = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    ROOT / 'test-mods' / 'raw-datamod-uplift'


def strings_of(path):
    table = {}
    if not path.is_file():
        return table
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        head, _, tail = line.strip().partition(' ')
        if head.isdigit():
            table[int(head)] = tail.strip().strip('"')
    return table


def main():
    document, _ = jsondata.load_json(
        BUILD / 'resources/_common/dat/civilizations.json')
    civs = document['civilization_list']
    base, _ = jsondata.load_json(GAME / 'resources/_common/dat/civilizations.json')
    base_by_tree = {entry.get('tech_tree_name'): entry
                    for entry in base['civilization_list']}

    # Every string file the engine is known to load for this language.
    loaded = {}
    folder = GAME / 'resources/en/strings/key-value'
    for path in sorted(folder.glob('*.txt')):
        if 'modded' in path.name:
            continue
        loaded.update(strings_of(path))
    loaded.update(strings_of(BUILD / 'resources/en/strings/key-value'
                             / 'key-value-modded-strings-utf8.txt'))

    unresolved = []
    print(f'{"civ":<16}{"tree":<16}{"slot civ":<16}{"name id":<9}string')
    for entry in civs:
        sid = entry.get('name_string_id')
        slot = base_by_tree.get(entry.get('tech_tree_name') or '')
        text = loaded.get(sid)
        if text is None:
            unresolved.append((entry['internal_name'],
                               entry.get('tech_tree_name'), sid))
        print(f'{entry["internal_name"]:<16}{str(entry.get("tech_tree_name")):<16}'
              f'{str(slot.get("internal_name") if slot else "?"):<16}'
              f'{str(sid):<9}{text if text is not None else "<UNRESOLVED>"}')

    print()
    print(f'unresolved names: {len(unresolved)}')
    for name, tree, sid in unresolved:
        print(f'  {name} (tree {tree}, name id {sid})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
