"""The atlas rows the game asks for by a civilization's *own* name.

Beside the icon ids a data mod sets itself (`icons.json`, filed by civ slot),
the game looks two kinds of icon up by a civilization's name:

* the civ selection list draws `<Civ>Icon` (`GaulsIcon`,
  `textures/menu/civs/gauls.png`);
* the tech tree's civ button draws `IconsMenuTechtree<Civ>` plus its
  `Hover`/`Pressed` states.

A mod that renames a civilization therefore has to define those rows itself -
that is why the graphics mod carries `GaulsIcon` and the rest - and where the
art it declares is one the *game* already has, the mod ships the material but no
row at all, because it has no image of its own to ship. Rome at War's Britons
slot is its Iceni civilization, which declares the Celts art: the material
`IceniIcon` exists in the official datamod and no source defines the row, so the
material names a row no sheet holds and the game draws the icon from whatever an
unset box lands on. That was the one corrupted icon left in the tech tree.

`widgetui.alias_borrowed_civ_rows` builds those rows from the borrowed civ's own
rows, on the game's boxes; this probe reports the state of a build or install
without changing anything.

Usage:
    py -3.12 tools/probe_civ_rows.py [materials.json] [civilizations.json]

Defaults are the installed companion and the installed uplifted data mod.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

INSTALLED = _paths.local_mods_dir()
DEFAULT_MATERIALS = INSTALLED / 'raw-gui-uplifted/widgetui/materials.json'
DEFAULT_CIVS = (INSTALLED / 'raw-datamod-uplifted/resources/_common/dat'
                '/civilizations.json')

PATTERNS = ('{civ}Icon', 'IconsMenuTechtree{civ}',
            'IconsMenuTechtree{civ}Hover', 'IconsMenuTechtree{civ}Pressed')
PREFIXES = ('menu_techtree_', 'civ_emblems_', 'ingame_civ_emblems_')


def camel(name: str) -> str:
    return _camel(name)


def _camel(name: str) -> str:
    parts = name.replace(' ', '_').split('_')
    return ''.join(part[:1].upper() + part[1:] for part in parts if part)


def declared(name: str) -> str | None:
    stem = name.rsplit('/', 1)[-1].rsplit('.', 1)[0]
    for prefix in PREFIXES:
        if stem.startswith(prefix):
            return stem[len(prefix):]
    return stem or None


def main() -> int:
    materials_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_MATERIALS
    civs_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_CIVS
    document = json.loads(materials_path.read_text(encoding='utf-8-sig'))
    rows = {}
    for entry in document['AtlasTextures']:
        definition = entry['AtlasDef']
        for image in definition['Textures']:
            rows.setdefault(image['RefName'], (definition['Name'], image))
    civs = json.loads(civs_path.read_text(encoding='utf-8-sig'))['civilization_list']

    print(f'{materials_path}\n{len(rows)} atlas rows, {len(civs)} civilizations\n')
    missing = []
    for civ in civs:
        internal = civ.get('internal_name')
        if not internal:
            continue
        borrowed = declared(civ.get('tech_tree_image_path') or '')
        states = []
        for pattern in PATTERNS:
            name = pattern.format(civ=camel(internal))
            if name in rows:
                atlas_name, image = rows[name]
                states.append(f'{name}={atlas_name}:{image.get("FileName")}')
            else:
                states.append(f'{name}=MISSING')
                missing.append(name)
        flag = '  (<- borrowed from ' + borrowed + ')' \
            if borrowed and camel(borrowed) != camel(internal) else ''
        print(f'  {internal:<12}{flag}')
        for state in states:
            print(f'        {state}')
    print(f'\n{len(missing)} rows missing: {", ".join(sorted(set(missing)))}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
