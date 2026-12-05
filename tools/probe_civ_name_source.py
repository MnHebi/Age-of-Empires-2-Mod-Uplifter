"""Where does a civilization's display name come from?

Tests whether the lobby name is the string on the technology a civ points at
(`Civ.tech_tree_id`) rather than the name_string_id in civilizations.json, and
whether the uplift changed those tech_tree_id values.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402

GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'


def strings_of(path):
    table = {}
    if not path.is_file():
        return table
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('//'):
            continue
        head, _, tail = line.partition(' ')
        if head.isdigit():
            table[int(head)] = tail.strip().strip('"')
    return table


def main():
    vanilla = strings_of(
        GAME / 'resources/en/strings/key-value/key-value-strings-utf8.txt')

    print('== current base: is the civ name the tech string?')
    base = Dataset.load(GAME / 'resources/_common/dat')
    base_json, _ = jsondata.load_json(
        GAME / 'resources/_common/dat/civilizations.json')
    listed = {entry['internal_name']: entry.get('name_string_id')
              for entry in base_json['civilization_list']}
    for index in range(1, 8):
        civ = base.dat.civs[index]
        tech_id = civ.tech_tree_id
        tech = base.dat.techs[tech_id] if 0 <= tech_id < len(base.dat.techs) else None
        tech_lang = tech.language_dll_name if tech else -1
        sid = listed.get(civ.name)
        print(f'  civ[{index}] dat_name={civ.name!r:<11} '
              f'tech_tree_id={tech_id:<5} tech={(tech.name if tech else "?")[:24]:<24} '
              f'tech_lang={tech_lang:<7} -> {vanilla.get(tech_lang, "?")!r:<12} '
              f'| civjson sid={sid} -> {vanilla.get(sid, "?")!r}')
    matched = sum(1 for civ in base.dat.civs if civ.name in listed)
    print(f'  dat civ names also in civilizations.json: {matched}/{len(base.dat.civs)}')

    print()
    print('== mod source vs uplift build: did tech_tree_id change?')
    source = Dataset.load(MOD / 'resources/_common/dat')
    build = Dataset.load(BUILD / 'resources/_common/dat')
    print(f'  civs source={len(source.dat.civs)} build={len(build.dat.civs)}')
    changes = []
    for index in range(min(len(source.dat.civs), len(build.dat.civs))):
        old = source.dat.civs[index]
        new = build.dat.civs[index]
        if old.tech_tree_id != new.tech_tree_id:
            changes.append((index, old.name, old.tech_tree_id, new.tech_tree_id))
    print(f'  civs whose tech_tree_id changed: {len(changes)}')
    for index, name, old_id, new_id in changes[:12]:
        print(f'    civ[{index}] {name:<16} {old_id} -> {new_id}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
