"""Where a civilization's emblem and tech-tree icon come from, layer by layer.

Two things decide whether a civilization's icon draws correctly:

* `icons.json`'s `CivTechTree`/`CivEmblem` tables name an image per civ
  *slot*, and the image resolves through a `materials.json` atlas row whose
  `RefName` is composed from that name;
* an atlas row's box is normalized against its sheet (`MaxWidth`/`MaxHeight`),
  and the sheet that loads is the *game's*: no mod ships a
  `textures/atlas/*.dds`.

A merge that takes the game's rows but keeps the mod's sheet size therefore
denormalizes every box in that sheet against the wrong size, and the icons come
out as garbage - which is what the civilization icons did (the mod's
`ingameicons` is 1336x1384 against the game's 1440x1592, and `ingamepanels`
4096x2608 against 4096x3144). `widgetui.restore_base_layout` now takes the
sheet size from the game along with the rows.

Usage: py -3.12 tools/probe_civ_icons.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

LAYERS = {
    'game': _paths.game_install_dir(),
    'graphics mod': (_paths.local_mods_dir() / '170036_Rome at War Graphics - Part 1 of 2 (Official Datamod also required)'),
    'companion': ROOT / 'test-mods' / 'ui-companion',
}
TARGETS = ('IconsMenuTechtreeBritons', 'CivEmblemBritons',
           'IconsMenuTechtreeAthenians', 'CivEmblemAthenians',
           'IconsMenuTechtreeCelts')


def atlas_rows(document: dict) -> dict[str, tuple]:
    rows: dict[str, tuple] = {}
    for atlas in document.get('AtlasTextures', []):
        entry = atlas.get('AtlasDef', {})
        for texture in entry.get('Textures', []):
            rows[texture.get('RefName')] = (
                entry.get('Name'), entry.get('MaxWidth'), entry.get('MaxHeight'),
                len(entry.get('Textures', [])), texture.get('FileName'),
                texture.get('imageTLX'), texture.get('imageTLY'),
                texture.get('imageBRX'), texture.get('imageBRY'))
    return rows


def main() -> int:
    for label, root in LAYERS.items():
        path = root / 'widgetui' / 'materials.json'
        if not path.is_file():
            print(f'== {label}: no materials.json')
            continue
        rows = atlas_rows(json.loads(path.read_text(encoding='utf-8-sig')))
        print(f'== {label}: {path}')
        for name in TARGETS:
            row = rows.get(name)
            if row is None:
                print(f'   {name:<28} (absent)')
                continue
            sheet, width, height, count, file_name, *box = row
            print(f'   {name:<28} sheet={sheet!r} {width}x{height} '
                  f'rows={count} box={tuple(box)}')
            print(f'   {"":<28} file={file_name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
