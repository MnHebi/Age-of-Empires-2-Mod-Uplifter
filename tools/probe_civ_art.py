"""What civ artwork each mod ships, and which icon each civ ends up drawing.

The mods' own artwork is not in the game's atlas sheets, so this is the map that
matters: for every civilization of the build, the art its own
`civilizations.json` declares (the mod's file first, then the game's), and
whether the mod ships that file at all.

It also writes a labelled montage of the civ buttons, which is the quickest way
to compare what the files contain against a reference screenshot:

    data/scratch/civ-art-grid.png

Usage: py -3.12 tools/probe_civ_art.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

from aoe2_uplift import atlas  # noqa: E402

MOD = _paths.mods_dir().parent
GAME = _paths.game_install_dir()
SOURCES = (
    ('datamod', MOD / 'mods' / 'subscribed'
     / '94764_Rome at War Datamod (Official Version)'),
    ('gfx1', MOD / 'mods' / 'local'
     / '170036_Rome at War Graphics - Part 1 of 2'
     ' (Official Datamod also required)'),
    ('gfx2', MOD / 'mods' / 'local'
     / '170037_Rome at War Graphics - Part 2 of 2'
     ' (Official Datamod also required)'),
)
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def where(relative: str) -> str:
    for label, root in (('mod', path) for _, path in SOURCES):
        if (root / relative).is_file():
            return label
    if (GAME / relative).is_file():
        return 'game'
    return 'MISSING'


def main() -> int:
    civs = load(BUILD / 'resources' / '_common' / 'dat'
                / 'civilizations.json')['civilization_list']
    print(f'{"civ":<16} {"slot":<16} {"button art":<44} where')
    missing = 0
    for civ in civs:
        path = civ.get('tech_tree_image_path')
        if not path:
            continue
        relative = f'widgetui/textures/ingame/icons/civ_techtree_buttons/' \
                   f'{path.rsplit("/", 1)[-1].replace(".png", "")}.png'
        found = where(f'resources/_common/wpfg/resources/civ_techtree/'
                      f'{path.rsplit("/", 1)[-1]}')
        missing += found == 'MISSING'
        print(f'{str(civ.get("internal_name"))[:15]:<16} '
              f'{str(civ.get("data_name"))[:15]:<16} '
              f'{path.rsplit("/", 1)[-1]:<44} {found}')
    print(f'\n{missing} civilizations have no button art in any source')

    Image, _ = atlas.pillow()
    from PIL import ImageDraw
    cells = []
    for civ in civs:
        path = civ.get('tech_tree_image_path')
        if not path:
            continue
        name = path.rsplit('/', 1)[-1]
        for label, root in SOURCES:
            candidate = (root / 'resources' / '_common' / 'wpfg' / 'resources'
                         / 'civ_techtree' / name)
            if candidate.is_file():
                break
        else:
            candidate = GAME / 'resources' / '_common' / 'wpfg' / 'resources' \
                / 'civ_techtree' / name
        if not candidate.is_file():
            continue
        with Image.open(candidate) as image:
            cells.append((str(civ.get('internal_name')), image.convert('RGBA').copy()))
    if cells:
        columns, size, caption = 7, 104, 12
        rows = (len(cells) + columns - 1) // columns
        sheet = Image.new('RGBA', (columns * (size + 4),
                                   rows * (size + caption + 4)), (30, 30, 30, 255))
        draw = ImageDraw.Draw(sheet)
        for position, (label, image) in enumerate(cells):
            x = (position % columns) * (size + 4)
            y = (position // columns) * (size + caption + 4) + caption
            sheet.alpha_composite(image, (x, y))
            draw.text((x + 1, y - caption), label[:14], fill=(255, 255, 255, 255))
        target = ROOT / 'data' / 'scratch' / 'civ-art-grid.png'
        sheet.save(target)
        print(f'wrote {target} ({len(cells)} birds-eye cells)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
