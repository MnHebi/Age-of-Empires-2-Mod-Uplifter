"""Reassemble a mod's own GUI artwork into a sheet the game can draw.

The game ships its `widgetui` atlas sheets prebuilt (`textures/atlas/*/*.dds`,
DX10/BC7), and it draws an icon by finding the `RefName` its id composes into
and sampling that row's box from *its* sheet. A mod's own artwork is not in
those sheets, so a row for it can never be drawn from them - and a row placed
in a gap of a game sheet samples whatever image really lives there, which is
what produced garbage icons.

So the mod's rows get a sheet of their own: one `AtlasDef`, one DDS, built here
from the mod's own `widgetui` images. The game's own sheets are not touched at
all - not their size, not their rows, and not their files - which is what keeps
the rest of the UI exactly as it was.

The engine resolves a row by its `RefName` across every atlas it has loaded
(the game itself keeps `CivEmblem*` in one sheet and `IconsMenuTechtree*` in
another, both reached from the same `icons.json`), so a row may live in a sheet
of our own.
"""

from __future__ import annotations

import site
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

#: The sheet the mod's own rows travel in.
SHEET_NAME = 'modcivicons'
SHEET_FILE = f'textures/atlas/{SHEET_NAME}.dds'

#: Largest canvas the engine accepts per side (it ships an 8192x2048 sheet).
LIMIT = 8192

#: Where the desktop app keeps its bundled Python packages, in case the
#: interpreter running this tool has no Pillow of its own. Only Pillow is
#: needed - reading the mod's PNGs and writing the sheet - so it is imported
#: on demand rather than at import time, and the atlas step reports and skips
#: if it cannot be had at all.
BUNDLED_PACKAGES = (
    Path.home() / '.cache' / 'codex-runtimes' / 'codex-primary-runtime'
    / 'dependencies' / 'python' / 'Lib' / 'site-packages',
    Path.home() / '.cache' / 'codex-runtimes' / 'codex-primary-runtime'
    / 'dependencies' / 'python',
)


class NoPillow(RuntimeError):
    """Raised when the sheet cannot be built for want of an image library."""


def pillow():
    try:
        from PIL import Image, ImageChops  # noqa: F401
        return Image, ImageChops
    except ImportError:
        pass
    for packages in BUNDLED_PACKAGES:
        if not packages.is_dir():
            continue
        site.addsitedir(str(packages))
        try:
            from PIL import Image, ImageChops  # noqa: F811
            return Image, ImageChops
        except ImportError:
            continue
    raise NoPillow(
        'Pillow is needed to build the mod\'s own atlas sheet (it reads the '
        f'mod\'s PNGs and writes the DDS); not found here, and none of '
        f'{", ".join(str(path) for path in BUNDLED_PACKAGES)} provides it')


@dataclass
class Sheet:
    """A packed sheet: the image, and the rows that describe it."""
    name: str
    width: int
    height: int
    image: object                       # a PIL image, densely packed
    rows: list[dict] = field(default_factory=list)
    #: Parallel to `rows`: the name the mod's own material used for that row,
    #: which is not always the spelling `icons.json` looks up.
    used: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def definition(self) -> dict:
        sources = {'UHDSource': SHEET_FILE, 'HDSource': SHEET_FILE,
                   'DefaultSource': SHEET_FILE}
        return {'Name': self.name, 'MaxWidth': self.width,
                'MaxHeight': self.height, 'Cached': 'precached',
                **sources, 'Textures': self.rows}


def image_size(path: Path):
    """Width and height from a PNG or DDS header, without decoding the image.

    A mod's `widgetui` artwork is a mix: menu art is PNG, in-game art (the tech
    and unit icons) is DDS. Reading only PNG headers silently skipped the DDS
    ones, and their icon names then fell back to the game's - which is what
    showed up as unique techs pointing at the wrong icon.
    """
    try:
        with path.open('rb') as handle:
            header = handle.read(24)
    except OSError:
        return None
    if header[:8] == b'\x89PNG\r\n\x1a\n' and header[12:16] == b'IHDR':
        return struct.unpack('>II', header[16:24])
    if header[:4] == b'DDS ' and len(header) >= 20:
        height, width = struct.unpack_from('<II', header, 12)
        return width, height
    return None


def find_image(overlay_dirs: list[Path], relative: str) -> Path | None:
    """The file a `widgetui` path names, in the overlay that ships it.

    A row does not always name its file the way the mod ships it: Rome at War's
    Waterwheel row says `textures/ingame/tech/143_water_wheel.dds` while the
    graphics mod ships `143_waterwheel.dds`. Matching case- and
    underscore-insensitively inside the same folder keeps that artwork -
    otherwise the row falls out of the sheet and the icon falls back to the
    game's.
    """
    for directory in overlay_dirs:
        candidate = directory / 'widgetui' / relative
        if candidate.is_file():
            return candidate
    wanted = _fold(Path(relative).name)
    for directory in overlay_dirs:
        folder = directory / 'widgetui' / Path(relative).parent
        if not folder.is_dir():
            continue
        for candidate in folder.iterdir():
            if candidate.is_file() and _fold(candidate.name) == wanted:
                return candidate
    return None


def _fold(name: str) -> str:
    """A file name reduced to what a mod's typo cannot change."""
    return name.lower().replace('_', '').replace('-', '').replace(' ', '')


def pack(images: list[tuple[str, Path, str, str]],
         limit: int = LIMIT) -> Sheet:
    """Lay the images out in rows, smallest canvas that fits within `limit`.

    `images` is `(RefName, path, relative path, the name its material used)`;
    the relative path is what the row records, since that is how the game names
    its own images.
    """
    Image, _ = pillow()

    sizes = []
    for name, path, relative, used in images:
        size = image_size(path)
        if size is None:
            continue
        sizes.append((name, path, relative, used, size[0], size[1]))
    if not sizes:
        return Sheet(name=SHEET_NAME, width=1, height=1,
                     image=Image.new('RGBA', (1, 1)))
    sizes.sort(key=lambda item: (-item[5], -item[4]))

    # A shelf layout: each row is as tall as its tallest image, and the canvas
    # grows downwards. Width comes from the square root of the total area,
    # rounded up to a power of two for the sake of texture-friendly sizes.
    area = sum(width * height for _, _, _, _, width, height in sizes)
    width = 64
    while width < limit and width * width < area:
        width *= 2
    rows, y = [], 0
    x, shelf = 0, 0
    for name, path, relative, used, image_width, image_height in sizes:
        if x + image_width > width:
            x, y, shelf = 0, y + shelf, 0
        rows.append((name, path, relative, used, x, y, image_width, image_height))
        x += image_width
        shelf = max(shelf, image_height)
    height = y + shelf
    sheet = Sheet(name=SHEET_NAME, width=width, height=height,
                  image=Image.new('RGBA', (width, height), (0, 0, 0, 0)))
    for name, path, relative, used, left, top, image_width, image_height in rows:
        with Image.open(path) as source:
            sheet.image.paste(source.convert('RGBA'), (left, top))
        sheet.rows.append({
            'RefName': name,
            'FileName': relative,
            'imageTLX': f'{left / width:.6f}',
            'imageTLY': f'{top / height:.6f}',
            'imageBRX': f'{(left + image_width) / width:.6f}',
            'imageBRY': f'{(top + image_height) / height:.6f}',
        })
        sheet.used.append(used)
    return sheet


def write(sheet: Sheet, widgetui_dir: Path) -> Path:
    """Write the sheet's DDS where its `AtlasDef` says it is."""
    pillow()
    target = widgetui_dir / SHEET_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.image.save(target, format='DDS')
    return target


def verify(sheet: Sheet, widgetui_dir: Path, images: dict[str, Path],
           limit: int = 3) -> list[str]:
    """Read the written sheet back and check each row really holds its image.

    This is the check the earlier attempts were missing: a layout is worthless
    if the sheet under it does not contain the artwork the rows point at.
    """
    Image, ImageChops = pillow()

    problems: list[str] = []
    path = widgetui_dir / SHEET_FILE
    if not path.is_file():
        return [f'{SHEET_FILE} was not written']
    with Image.open(path) as written:
        written = written.convert('RGBA')
        for row in sheet.rows:
            source = images.get(row['RefName'])
            if source is None:
                continue
            box = (round(float(row['imageTLX']) * written.width),
                   round(float(row['imageTLY']) * written.height),
                   round(float(row['imageBRX']) * written.width),
                   round(float(row['imageBRY']) * written.height))
            with Image.open(source) as original:
                original = original.convert('RGBA')
                if original.size != (box[2] - box[0], box[3] - box[1]):
                    problems.append(
                        f'{row["RefName"]}: the row is '
                        f'{box[2] - box[0]}x{box[3] - box[1]} but its image is '
                        f'{original.size[0]}x{original.size[1]}')
                    continue
                difference = ImageChops.difference(
                    original, written.crop(box)).getbbox()
            if difference is not None:
                problems.append(f'{row["RefName"]}: the sheet does not hold '
                                f'its image at that box')
                if len(problems) >= limit:
                    break
    return problems
