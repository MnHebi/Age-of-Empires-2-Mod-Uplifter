"""Compare a mod's civilization wiring against what the uplift build produced."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
GAME = _paths.game_install_dir()
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'


def civs_of(path: Path):
    document, _ = jsondata.load_json(path)
    return document['civilization_list']


def main() -> int:
    mod_civs = civs_of(MOD / 'resources' / '_common' / 'dat' / 'civilizations.json')
    base_civs = civs_of(GAME / 'resources' / '_common' / 'dat' / 'civilizations.json')

    print('mod entry keys :', sorted(mod_civs[1].keys()))
    print('base entry keys:', sorted(base_civs[1].keys()))
    print()
    print(f'mod civs={len(mod_civs)}  base civs={len(base_civs)}')

    mod_names = {c['internal_name'] for c in mod_civs}
    base_names = {c['internal_name'] for c in base_civs}
    print(f'mod civ internal names not in base: '
          f'{len(mod_names - base_names)} of {len(mod_names)}')
    print(f'  e.g. {sorted(mod_names - base_names)[:8]}')
    print(f'mod civ internal names shared with base: '
          f'{len(mod_names & base_names)} e.g. {sorted(mod_names & base_names)[:8]}')

    print()
    print('slot mapping (mod index -> internal_name, tech_tree_name, data_name):')
    for index, entry in enumerate(mod_civs[:10]):
        base = base_civs[index] if index < len(base_civs) else {}
        print(f"  [{index:>2}] {entry['internal_name']:<16} "
              f"tree={entry.get('tech_tree_name'):<16} "
              f"data={entry.get('data_name'):<18} "
              f"| base[{index}] = {base.get('internal_name')}")

    trees = {c.get('tech_tree_name') for c in mod_civs if c.get('tech_tree_name')}
    built = {path.stem for path in
             (BUILD / 'resources' / '_common' / 'dat' / 'CivTechTrees').glob('*.json')}
    print()
    print(f'tech_tree_name values in civilizations.json : {len(trees)}')
    print(f'CivTechTrees/*.json files in the build      : {len(built)}')
    print(f'  tech_tree_names with no file : {sorted(trees - built)}')
    print(f'  files with no tech_tree_name : {sorted(built - trees)}')

    source_trees = jsondata.load_json(
        MOD / 'resources' / '_common' / 'dat' / 'civTechTrees.json')[0]
    source_ids = {c['civ_id'] for c in source_trees['civs']}
    print()
    print(f'civ_id values in the mod civTechTrees.json : {len(source_ids)}')
    print(f'  civ_ids that are not a tech_tree_name: {sorted(source_ids - trees)[:10]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
