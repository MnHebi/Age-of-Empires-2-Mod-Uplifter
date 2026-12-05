"""Merge a mod's GUI layer over the current game's instead of replacing it.

A mod that ships `widgetui/*.json` replaces the game's file of that name
outright. The Rome at War datamod's copies predate the current patch, so a
straight replacement removes entries the current UI asks for:

    materials.json  game 4800 entries, mod 4081   -> 890 materials missing
    icons.json      game 2177 icon ids, mod 1069  -> 1108 icon ids missing

Missing entries are what the black boxes on tech-tree nodes and the misaligned
resource-bar icons are made of. Merging keeps the mod's custom skin *and* the
entries the new patch added: the mod wins where both define something, the
base supplies everything the mod's older file has never heard of.

Three things a plain recursive union gets wrong are handled explicitly: atlas
rows are keyed by `RefName` and the game's row wins where it knows the image
(`restore_base_layout`), an icon id naming artwork nothing defines falls back to
the game's entry (`repair_icon_values`), and the two *layout* files are not
tables at all and are taken whole from one source (`LAYOUT_FILES`), with only
their widget types adopted from the game (`align_widget_types`).

For AoE2:DE's Winter 2026+ `moddedmaterials.json` pipeline (`materials_mode='modded'`),
`extract_materials_delta` emits only mod-added or mod-modified entries and mod-owned
atlases into `widgetui/moddedmaterials.json` (omitting all base-game atlas sheets),
while still validating `icons.json` against the effective `base ∪ delta` union.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from aoe2_uplift import atlas, jsondata

#: The GUI files a Rome at War-style mod ships, and that matter for the panels
#: in the screenshots (tech tree, tech tree preview, icons, materials).
UI_FILES = ('materials.json', 'icons.json', 'screentechtree.json',
            'techtreepreviewpanel.json')

#: Additive materials file introduced in the Winter 2026 DE update: carries
#: only mod-added or mod-modified materials, textures and custom atlases so
#: base-game UI sheets are never overridden or cloned.
MODDED_MATERIALS_FILE = 'moddedmaterials.json'

#: Supported materials output modes:
#: * ``merged`` — legacy full replacement `widgetui/materials.json` (required
#:   on pre-Winter-2026 DE builds);
#: * ``modded`` — delta-only `widgetui/moddedmaterials.json` (no base sheets
#:   emitted, no full `materials.json` written).
MATERIALS_MODES = ('merged', 'modded')

#: Layout markup: a `Collection` of widgets with explicit positions, sizes and
#: children. These are *not* tables and must not be merged - two versions have
#: the same widget names in different places, so a merge produces hybrid widgets
#: and duplicated children (a broken opaque background lets the screen behind
#: bleed through, and every repeated widget draws twice). One source wins whole.
LAYOUT_FILES = ('screentechtree.json', 'techtreepreviewpanel.json')

#: Fields that identify an entry inside a list of entries. `RefName` matters:
#: the image tables under `AtlasTextures` are keyed by it, and missing that
#: identity made the mod's whole (older) atlas table replace the game's,
#: which silently unresolves every icon the patch added.
IDENTITY_FIELDS = ('Name', 'name', 'RefName', 'Id', 'ID', 'id')

#: Sections of icons.json keyed by *civilization slot number*. The slot order
#: belongs to the current game: a data mod renames the civ in a slot, it does
#: not move it. An older mod's copy of these tables is therefore stale by
#: construction, so the base's entries win and a mod may only add slots.
CIV_SLOT_SECTIONS = (
    'CivEmblem', 'CivHero', 'CivTechTree', 'CivUniqueUnit',
    'CivSecondaryUniqueUnit', 'InGameCivEmblem',
)


def _identity(item: object) -> tuple[str, object] | None:
    """Find what names an entry.

    Entries come in two shapes: a plain object carrying a name (`{"Name": ...}`)
    and a single-key wrapper around one (`{"MaterialDef": {"Name": ...}}`).
    """
    if not isinstance(item, dict):
        return None
    for key in IDENTITY_FIELDS:
        if key in item:
            return key, item[key]
    if len(item) == 1:
        inner = next(iter(item.values()))
        if isinstance(inner, dict):
            return _identity(inner)
    return None


def merge(base: object, overlay: object) -> object:
    """Apply `overlay` onto `base`, recursively, keeping what base has extra."""
    if isinstance(base, dict) and isinstance(overlay, dict):
        merged = dict(base)
        for key, value in overlay.items():
            merged[key] = merge(base[key], value) if key in base else value
        return merged
    if isinstance(base, list) and isinstance(overlay, list):
        return _merge_lists(base, overlay)
    # Scalars, and anything of a different shape: the mod's value wins.
    return overlay


def _merge_lists(base: list, overlay: list) -> list:
    """Union two lists of named entries; base order, mod values win."""
    identities = [_identity(item) for item in overlay]
    if not any(identity is not None for identity in identities):
        # Unidentifiable entries (widget layouts) cannot be reconciled: the
        # mod's version replaces the list rather than being interleaved.
        return list(overlay)
    result = list(base)
    indexed = {}
    for position, item in enumerate(result):
        identity = _identity(item)
        if identity is not None:
            indexed.setdefault(identity, position)
    for item, identity in zip(overlay, identities):
        if identity is None:
            result.append(item)
        elif identity in indexed:
            position = indexed[identity]
            result[position] = merge(result[position], item)
        else:
            # Entries the mod added keep their own order, after the base's.
            indexed[identity] = len(result)
            result.append(item)
    return result


def _texture_shipped(file_name: object, overlay_dirs: list[Path],
                     base_dir: Path) -> bool:
    """Does the game, or a mod in the stack, actually ship this file?"""
    if not isinstance(file_name, str) or not file_name:
        return False
    relative = file_name.replace('\\', '/').lstrip('/')
    roots = [base_dir, base_dir.parent]
    for directory in overlay_dirs:
        roots.extend((directory / 'widgetui', directory))
    return any((root / relative).is_file() for root in roots)


def restore_missing_texture_files(base: dict, merged: dict,
                                  overlay_dirs: list[Path],
                                  base_dir: Path) -> tuple[int, list[str]]:
    """Fall back to the game's texture file where the mod ships none.

    A mod's `materials.json` is a copy of an older patch level, and its
    `GlobalTextures` name artwork the current game now ships under a different
    file - Rome at War's names the campaign map overlays `.png` where the game
    ships `.dds`. Taking the mod's name at face value makes the texture
    *unresolvable*: the campaign selection screen drew its map as the
    missing-texture checkerboard, and the campaign buttons with it.

    A name only wins if some enabled mod actually ships that file; otherwise the
    game's own name is kept.
    """
    original_by_name = {}
    for entry in base.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict) and definition.get('Name'):
            original_by_name[definition['Name']] = definition
    restored = 0
    examples: list[str] = []
    for entry in merged.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        original = original_by_name.get(definition.get('Name'))
        if original is None:
            continue
        file_name = definition.get('FileName')
        if not file_name or file_name == original.get('FileName'):
            continue
        if _texture_shipped(file_name, overlay_dirs, base_dir):
            continue
        definition['FileName'] = original.get('FileName')
        restored += 1
        if len(examples) < 6:
            examples.append(f'{definition.get("Name")}: {file_name} -> '
                            f'{original.get("FileName")}')
    return restored, examples


def prune_unshipped_global_textures(base: dict, merged: dict,
                                    overlay_dirs: list[Path],
                                    base_dir: Path) -> tuple[int, list[str]]:
    """Drop stale mod-only `GlobalTextures` whose file nothing ships.

    A mod's `materials.json` is cloned from an older game patch and can carry
    promotional or retired base-game textures the current game has since
    removed (e.g. `RedBullWololoElReinadoIcon`). When neither the current game
    declares the texture/file nor any mod in the stack ships the file on disk,
    keeping it only leaves an unresolvable texture entry in the merged output.
    Mod-only `Materials` entries whose `TextureRef` points to a pruned texture
    are dropped alongside it.
    """
    base_global_names: set[str] = set()
    base_filenames: set[str] = set()
    for entry in base.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        name = definition.get('Name')
        if isinstance(name, str) and name:
            base_global_names.add(name)
        file_name = definition.get('FileName')
        if isinstance(file_name, str) and file_name:
            base_filenames.add(file_name.replace('\\', '/').lstrip('/'))
    for entry in base.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if not isinstance(image, dict):
                continue
            file_name = image.get('FileName')
            if isinstance(file_name, str) and file_name:
                base_filenames.add(file_name.replace('\\', '/').lstrip('/'))

    base_material_names: set[str] = set()
    for entry in base.get('Materials', []):
        definition = entry.get('MaterialDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict) and isinstance(definition.get('Name'), str):
            base_material_names.add(definition['Name'])

    kept_globals: list = []
    dropped_names: set[str] = set()
    examples: list[str] = []
    for entry in merged.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            kept_globals.append(entry)
            continue
        name = definition.get('Name')
        file_name = definition.get('FileName')
        relative = (file_name.replace('\\', '/').lstrip('/')
                    if isinstance(file_name, str) else '')
        if (name in base_global_names
                or (relative and relative in base_filenames)
                or _texture_shipped(file_name, overlay_dirs, base_dir)):
            kept_globals.append(entry)
            continue
        if isinstance(name, str) and name:
            dropped_names.add(name)
        if len(examples) < 6:
            examples.append(f'{name}: {file_name}')

    if not dropped_names and len(kept_globals) == len(merged.get('GlobalTextures', [])):
        return 0, []

    merged['GlobalTextures'] = kept_globals
    if dropped_names and isinstance(merged.get('Materials'), list):
        kept_materials: list = []
        for entry in merged['Materials']:
            definition = (entry.get('MaterialDef')
                          if isinstance(entry, dict) else None)
            if (isinstance(definition, dict)
                    and definition.get('Name') not in base_material_names
                    and definition.get('TextureRef') in dropped_names):
                continue
            kept_materials.append(entry)
        merged['Materials'] = kept_materials
    return len(dropped_names), examples


def add_material_aliases(merged: dict) -> int:
    """Give every atlas row a material under the row's own name.

    `icons.json` says which material an icon id resolves to, and the mod's
    `materials.json` has to answer to that name. Where the two disagree by
    spelling - Rome at War names the Waterwheel material
    `TechIconsT143WaterWheel` and its atlas row `TechIconsT143Waterwheel` -
    the icon id asks for a name no material has, so the tech drew as a black
    square. Adding a material under the row's name closes the gap without
    touching the mod's own definition.
    """
    definitions = [entry.get('MaterialDef')
                   for entry in merged.get('Materials', [])
                   if isinstance(entry, dict)]
    definitions = [definition for definition in definitions
                   if isinstance(definition, dict)]
    known = {str(definition.get('Name')) for definition in definitions}
    atlas_of_row: dict[str, object] = {}
    for entry in merged.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if isinstance(image, dict) and image.get('RefName'):
                atlas_of_row.setdefault(str(image['RefName']),
                                        definition.get('Name'))
    added = 0
    for definition in list(definitions):
        ref = definition.get('TextureRef')
        if not isinstance(ref, str) or ref in known:
            continue
        if ref not in atlas_of_row:
            continue
        merged.setdefault('Materials', []).append({'MaterialDef': {
            'Name': ref,
            'Type': definition.get('Type', 'Atlas'),
            'Blend': definition.get('Blend', 'AlphaPlayerColor'),
            'TextureRef': ref,
            'AtlasRef': definition.get('AtlasRef') or atlas_of_row[ref]}})
        known.add(ref)
        added += 1
    return added


def ship_referenced_textures(merged: dict, overlay_dirs: list[Path],
                             out_dir: Path) -> int:
    """Copy the art this mod's rows and global textures name into the mod itself.

    An atlas row or global texture names the file its art came from, and the
    game resolves a texture against the mod that declares it and the game - not
    against other mods. Rome at War's tech art lives in the graphics mods, so a
    row naming `textures/ingame/tech/143_waterwheel.dds` had nothing under it
    here.
    """
    copied = 0
    file_names: list[str] = []
    for entry in merged.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if not isinstance(image, dict):
                continue
            file_name = image.get('FileName')
            if isinstance(file_name, str) and file_name:
                file_names.append(file_name)
    for entry in merged.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        file_name = definition.get('FileName')
        if isinstance(file_name, str) and file_name:
            file_names.append(file_name)
    for file_name in file_names:
        relative = file_name.replace('\\', '/').lstrip('/')
        target = out_dir / 'widgetui' / relative
        if target.is_file():
            continue
        source = atlas.find_image(overlay_dirs, relative)
        if source is None:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied += 1
    return copied


def _fold_texture_name(name: str) -> str:
    """A file name folded for the mod's own spelling slips.

    Rome at War ships `143_waterwheel.dds` and names `143_water_wheel.dds` in
    its `materials.json`, so the atlas box that should hold the Waterwheel tech
    icon had no sheet behind it and the tech drew as a black square.
    """
    return name.replace('\\', '/').lstrip('/').replace('_', '').lower()


def repoint_missing_texture_names(merged: dict, overlay_dirs: list[Path],
                                  base_dir: Path) -> tuple[int, list[str]]:
    """Point a name the stack does not ship at the file it does ship.

    Only repairs the mod's own spelling, and only when the name resolves to
    nothing *and* exactly one file in the same folder matches once underscores
    and case are set aside - so a name that already works is never touched, and
    an ambiguous folder is left alone for a human to look at.
    """
    roots = [base_dir] + [directory / 'widgetui' for directory in overlay_dirs]
    fixed = 0
    examples: list[str] = []

    def repair(label: str, definition: dict) -> None:
        nonlocal fixed
        file_name = definition.get('FileName')
        if not isinstance(file_name, str) or not file_name:
            return
        relative = file_name.replace('\\', '/').lstrip('/')
        if any((root / relative).is_file() for root in roots):
            return
        folder, _, base = relative.rpartition('/')
        needle = _fold_texture_name(base)
        matches = [candidate.name
                   for root in roots
                   for candidate in (root / folder).glob('*')
                   if candidate.is_file()
                   and _fold_texture_name(candidate.name) == needle]
        unique = sorted(set(matches))
        if len(unique) != 1 or unique[0] == base:
            return
        definition['FileName'] = (f'{folder}/{unique[0]}' if folder
                                  else unique[0])
        fixed += 1
        if len(examples) < 6:
            examples.append(f'{label}: {base} -> {unique[0]}')

    for entry in merged.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict):
            repair(str(definition.get('Name', '?')), definition)
    for entry in merged.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if isinstance(image, dict):
                repair(str(image.get('RefName', '?')), image)
    return fixed, examples


@dataclass
class UiMergeResult:
    written: list[str] = field(default_factory=list)
    detail: dict[str, dict] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: Informational: things left as the game has them, and why.
    notes: list[str] = field(default_factory=list)
    manifest: str | None = None

    def summary(self) -> str:
        lines = []
        for name in self.written:
            counts = self.detail[name]
            if counts.get('verbatim_from'):
                lines.append(f'  {name:<28} {counts["merged"]} entries, taken '
                             f'whole from '
                             f'{Path(counts["verbatim_from"]).parent.parent.name}')
            else:
                lines.append(f'  {name:<28} base {counts["base"]} + mod '
                             f'{counts["mod"]} -> {counts["merged"]} entries '
                             f'({counts["added_from_base"]} the mod lacked)')
            if counts.get('layout_rows_restored'):
                lines.append(f'  {"":<28}   {counts["layout_rows_restored"]} '
                             f'atlas sheets taken from the game unchanged '
                             f'(the mod\'s own rows cannot be drawn in them)')
            if counts.get('icon_values_repaired'):
                lines.append(f'  {"":<28}   {counts["icon_values_repaired"]} '
                             f'icon ids fell back to the game\'s entry')
            if counts.get('civ_slot_ids_ignored'):
                lines.append(f'  {"":<28}   {counts["civ_slot_ids_ignored"]} '
                             f'stale civ-slot ids ignored')
            if counts.get('civ_icons_aligned'):
                lines.append(f'  {"":<28}   {counts["civ_icons_aligned"]} '
                             f'civ icon ids pointed at the art each '
                             f'civilization declares')
            if counts.get('mod_sheet_rows'):
                lines.append(f'  {"":<28}   {counts["mod_sheet_rows"]} of the '
                             f'mod\'s own images packed into '
                             f'{atlas.SHEET_FILE}')
            if counts.get('borrowed_civ_rows'):
                lines.append(f'  {"":<28}   '
                             f'{counts["borrowed_civ_rows"]} rows added for '
                             f'civilizations whose art the game already has')
            if counts.get('materials_delta'):
                delta = counts['materials_delta']
                lines.append(
                    f'  {"":<28}   delta only: '
                    f'{delta["materials_added"]}+{delta["materials_modified"]} '
                    f'materials, '
                    f'{delta["global_textures_added"]}+'
                    f'{delta["global_textures_modified"]} global textures, '
                    f'{delta["atlases_added"]} mod atlas(es), '
                    f'{delta["base_atlases_omitted"]} base atlas(es) omitted')
            if counts.get('widget_types_aligned'):
                lines.append(f'  {"":<28}   '
                             f'{counts["widget_types_aligned"]} widget types '
                             f'taken from the game')
        for name in self.skipped:
            lines.append(f'  {name:<28} not shipped by any source; base used')
        if self.manifest:
            lines.append(f'  info.json                    {self.manifest}')
        for problem in self.problems:
            lines.append(f'  PROBLEM {problem}')
        for note in self.notes:
            lines.append(f'  note    {note}')
        return '\n'.join(lines)


def _entry_count(document: object) -> int:
    """A comparable size for a UI document: top-level keys or list entries."""
    if isinstance(document, dict):
        total = len(document)
        for value in document.values():
            total += len(value) if isinstance(value, (dict, list)) else 0
        return total
    return len(document) if isinstance(document, (list, tuple)) else 1


def _images_by_atlas(document: object) -> dict[str, dict[str, dict]]:
    """`materials.json` -> {atlas name: {RefName: image entry}}."""
    out: dict[str, dict[str, dict]] = {}
    if not isinstance(document, dict):
        return out
    for entry in document.get('AtlasTextures', []):
        if not isinstance(entry, dict):
            continue
        definition = entry.get('AtlasDef')
        if not isinstance(definition, dict):
            continue
        table = out.setdefault(definition.get('Name'), {})
        for image in definition.get('Textures', []):
            if isinstance(image, dict):
                table[image.get('RefName')] = image
    return out


def restore_base_layout(base: object, merged: object) -> tuple[int, list[str]]:
    """Take every atlas sheet the game defines, and add nothing to it.

    This is the *third* answer to "how should the merged atlas be built", and
    it is the one the in-game evidence forced:

    * rows are positions in their sheet's canvas, so two sheets with different
      `MaxWidth`/`MaxHeight` are two coordinate systems - mixing them (or
      keeping the mod's size under the game's boxes) samples the wrong region;
    * resizing the game's canvas to make room re-lays the sheet, which garbled
      the lobby dropdowns, the mod list, the statistics table and the in-game
      bottom panel;
    * placing the mod's own rows in *free space* still samples that space - and
      the shipped sheet has nothing of the mod's in it, so those icons came out
      garbage as well.

    So the sheet the game defines travels whole - its size, its rows, its boxes,
    byte for byte - and none of the mod's own rows are added. What that costs is
    reported: an icon id whose artwork only the mod has is left without a row,
    and `repair_icon_values` then blanks it rather than let it sample an image
    that belongs to something else.

    One kind of mod row does belong in the game's sheet, and that is a row
    *borrowing* the game's own artwork: Rome at War's Iceni slot is the Britons
    slot, so the mod declares the Celts art for it and names its rows after its
    own civilization - `IceniIcon` -> `textures/menu/civs/celts.png`,
    `IconsMenuTechtreeIceni` -> `menu_techtree_celts.png` - without shipping an
    image of its own, because the image it names is the game's. Such a row is
    kept, drawn from the game's row for that same file: the box has to be the
    game's, since the mod's box was measured against the sheet of an older patch
    and now lands somewhere else in it. A row that borrows nothing the game has
    is still not added.
    """
    if not isinstance(base, dict) or not isinstance(merged, dict):
        return 0, []
    base_sheets = {definition.get('Name'): definition
                   for entry in base.get('AtlasTextures', [])
                   if isinstance(entry, dict)
                   for definition in [entry.get('AtlasDef')]
                   if isinstance(definition, dict)}
    changed = 0
    notes: list[str] = []
    for entry in merged.get('AtlasTextures', []):
        if not isinstance(entry, dict):
            continue
        definition = entry.get('AtlasDef')
        if not isinstance(definition, dict):
            continue
        original = base_sheets.get(definition.get('Name'))
        if original is None:
            continue
        original_rows = [image for image in original.get('Textures', [])
                         if isinstance(image, dict)]
        names = {image.get('RefName') for image in original_rows}
        by_file: dict[str, dict] = {}
        for image in original_rows:
            file_name = image.get('FileName')
            if isinstance(file_name, str) and file_name:
                by_file.setdefault(_fold(file_name), image)
        borrowed: list[str] = []
        dropped: list[str] = []
        rows = list(original_rows)
        for image in definition.get('Textures', []):
            if not isinstance(image, dict) or image.get('RefName') in names:
                continue
            file_name = image.get('FileName')
            twin = (by_file.get(_fold(file_name))
                    if isinstance(file_name, str) and file_name else None)
            if twin is None:
                dropped.append(image.get('RefName'))
                continue
            alias = dict(twin)
            alias['RefName'] = image.get('RefName')
            rows.append(alias)
            borrowed.append(image.get('RefName'))
        if borrowed:
            notes.append(
                f'{definition.get("Name")}: {len(borrowed)} of the mod\'s own '
                f'atlas rows name artwork the game already has '
                f'({", ".join(sorted(borrowed)[:4])}); they are kept, on the '
                f'game\'s own box for that image')
        if dropped:
            notes.append(
                f'{definition.get("Name")}: {len(dropped)} of the mod\'s own '
                f'atlas rows are not in the game\'s sheet; they are not added, '
                f'because the sheet has no art of the mod\'s to draw them from')
        # Always clone `original` (never alias `base`'s AtlasDef into `merged`),
        # so downstream passes such as `alias_borrowed_civ_rows` cannot mutate
        # `base` in place before `extract_materials_delta` diffs against it.
        replacement = dict(original)
        replacement['Textures'] = rows
        if definition != replacement:
            entry['AtlasDef'] = replacement
            changed += 1
    return changed, notes


#: The atlas rows the engine asks for by a civilization's *own* name: the icon
#: the civ selection list draws, and the tech tree's button with its states. A
#: mod that changes a civilization renames these rows after its civilization
#: (`GaulsIcon`, `IconsMenuTechtreeGauls`) and ships the art for them - except
#: where the art is one the game already has, which is where the row goes
#: missing and the icon is drawn from whatever an unset box lands on.
CIV_ROW_PATTERNS = ('{civ}Icon', 'IconsMenuTechtree{civ}',
                    'IconsMenuTechtree{civ}Hover',
                    'IconsMenuTechtree{civ}Pressed')

#: The words a civilization's declared artwork file carries around its name.
ART_PREFIXES = ('menu_techtree_', 'civ_emblems_', 'ingame_civ_emblems_')


def declared_civ_name(civ: dict) -> str | None:
    """The civilization whose art this one declares, as a plain name.

    Rome at War's Britons slot is its Iceni civilization, and the mod says so
    by declaring the Celts art for it (`menu_techtree_celts.png`,
    `civ_emblems_celts.png`) rather than shipping art of its own.
    """
    for field in ('tech_tree_image_path', 'emblem_image_path'):
        path = civ.get(field)
        if not isinstance(path, str) or not path:
            continue
        stem = path.rsplit('/', 1)[-1].rsplit('.', 1)[0]
        for prefix in ART_PREFIXES:
            if stem.startswith(prefix):
                stem = stem[len(prefix):]
                break
        if stem:
            return stem
    return None


def alias_borrowed_civ_rows(base: object, merged: object,
                            civs: list[dict]) -> tuple[int, list[str]]:
    """Give a civilization that borrows another's art the rows asked for by name.

    A data mod's civilizations are declared with the art they use, and the game
    looks their icons up by *their* name as well as by their ids: the civ
    selection list wants `<Civ>Icon`, the tech tree wants
    `IconsMenuTechtree<Civ>` and its hover/pressed states. A mod that renames a
    civilization therefore has to provide a row under that name, and where the
    art is one the game already ships - Rome at War's Iceni borrowing the Celts
    roundel - the mod ships the material but never the row, because it has no
    image of its own to ship.

    What that looks like in the game is one corrupted icon: the material names a
    row no sheet holds, and the box it is drawn with belongs to nothing. The row
    is therefore built here, on the game's own image and the game's own box for
    it, which is exactly the artwork the mod's declaration asks for. Rows the
    mod (or the game) already has are left alone.
    """
    if not isinstance(base, dict) or not isinstance(merged, dict) or not civs:
        return 0, []
    base_rows: dict[str, tuple[str, dict]] = {}
    for entry in base.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if isinstance(image, dict) and isinstance(image.get('RefName'), str):
                base_rows.setdefault(image['RefName'],
                                     (definition.get('Name'), image))
    merged_sheets = {entry['AtlasDef'].get('Name'): entry['AtlasDef']
                     for entry in merged.get('AtlasTextures', [])
                     if isinstance(entry, dict)
                     for definition in [entry.get('AtlasDef')]
                     if isinstance(definition, dict)}
    have = {image.get('RefName')
            for definition in merged_sheets.values()
            for image in definition.get('Textures', [])
            if isinstance(image, dict)}
    materials = {definition.get('Name'): definition
                 for entry in merged.get('Materials', [])
                 if isinstance(entry, dict)
                 for definition in [entry.get('MaterialDef')]
                 if isinstance(definition, dict)
                 and isinstance(definition.get('Name'), str)}

    added = 0
    notes: list[str] = []
    for civ in civs:
        internal = civ.get('internal_name')
        if not isinstance(internal, str) or not internal:
            continue
        borrowed = declared_civ_name(civ)
        if not borrowed:
            continue
        target_civ = _camel(internal.replace(' ', '_'))
        source_civ = _camel(borrowed.replace(' ', '_'))
        if target_civ == source_civ:
            continue
        names: list[str] = []
        for pattern in CIV_ROW_PATTERNS:
            name = pattern.format(civ=target_civ)
            if name in have:
                continue
            twin = base_rows.get(pattern.format(civ=source_civ))
            if twin is None:
                continue
            atlas_name, image = twin
            definition = merged_sheets.get(atlas_name)
            if definition is None:
                continue
            alias = dict(image)
            alias['RefName'] = name
            definition['Textures'] = list(definition.get('Textures', [])) + [alias]
            have.add(name)
            added += 1
            names.append(name)
            if name not in materials:
                merged.setdefault('Materials', []).append(
                    {'MaterialDef': {'Name': name, 'Type': 'Atlas',
                                     'Blend': 'InverseAlpha',
                                     'TextureRef': name, 'AtlasRef': atlas_name}})
            elif materials[name].get('Type') == 'Atlas':
                # The mod's own MaterialDef may still name an outdated base
                # atlas from an older patch (e.g. `ingameicons` after the game
                # moved the borrowed row to another sheet). Repoint it at the
                # sheet where the borrowed row actually lives.
                materials[name]['AtlasRef'] = atlas_name
                materials[name]['TextureRef'] = name
        if names:
            notes.append(
                f'{internal}: {len(names)} rows the engine asks for by name '
                f'({", ".join(names)}) are not in any source; added on the '
                f'{borrowed} artwork the data mod declares for it')
    return added, notes


def _resolve_tables(document: object) -> tuple[dict, dict, set]:
    """What an icon value can be looked up in: materials, atlas images, globals."""
    materials: dict[str, dict] = {}
    globals_: set = set()
    if isinstance(document, dict):
        for entry in document.get('Materials', []):
            definition = entry.get('MaterialDef') if isinstance(entry, dict) else None
            if isinstance(definition, dict) and 'Name' in definition:
                materials[definition['Name']] = definition
        for entry in document.get('GlobalTextures', []):
            definition = entry.get('TextureDef') if isinstance(entry, dict) else None
            if isinstance(definition, dict):
                globals_.add(definition.get('Name'))
    return materials, _images_by_atlas(document), globals_


def resolves(value: object, tables: tuple[dict, dict, set]) -> bool:
    """Can this icon value be turned into something drawable?"""
    if not isinstance(value, str) or not value or value == 'None':
        return False
    materials, atlases, globals_ = tables
    definition = materials.get(value)
    if definition is None:
        if value in globals_:
            return True
        return any(value in table for table in atlases.values())
    if definition.get('Type') == 'Atlas':
        table = atlases.get(definition.get('AtlasRef'), {})
        return definition.get('TextureRef') in table
    return True


def repair_icon_values(base: object, merged: object,
                       tables: tuple[dict, dict, set]) -> tuple[int, int]:
    """Keep a mod's icon id only while it names something that exists.

    Mods carry placeholder names ("TechIconsT094Xxx") for artwork they never
    made, and the uplift may leave one out for want of atlas room. Where the
    current game has a working entry for that id, the game's entry is the better
    answer. Where it has none either, the value is *blanked* rather than left
    dangling: an icon name that resolves to nothing is drawn as garbage, while
    an empty value is what the game's own file uses for "no icon" (its slot
    table starts `"000": ""`). Returns (fell back to the game, blanked).
    """
    if not isinstance(base, dict) or not isinstance(merged, dict):
        return 0, 0
    repaired = dangling = 0
    for section, entries in merged.items():
        if not isinstance(entries, dict):
            continue
        base_entries = base.get(section)
        if not isinstance(base_entries, dict):
            base_entries = {}
        for key, value in list(entries.items()):
            if resolves(value, tables):
                continue
            original = base_entries.get(key)
            if resolves(original, tables):
                entries[key] = original
                repaired += 1
            elif isinstance(value, str) and value and value != 'None':
                if key in base_entries:
                    # The game has the id and leaves it unresolvable on
                    # purpose; that is its own business.
                    dangling += 1
                else:
                    entries[key] = ''
                    dangling += 1
    return repaired, dangling


def dangling_count(document: object, tables: tuple[dict, dict, set]) -> int:
    """How many icon ids name artwork nothing in the file set provides.

    The shipped game has hundreds of these by design (units with no icon, names
    the engine derives itself), so the count is only meaningful *relative to the
    game's own file*: a merge that adds to it has lost something.
    """
    if not isinstance(document, dict):
        return 0
    total = 0
    for entries in document.values():
        if not isinstance(entries, dict):
            continue
        for value in entries.values():
            if (isinstance(value, str) and value and value != 'None'
                    and not resolves(value, tables)):
                total += 1
    return total


def _camel(name: str) -> str:
    """`menu_techtree_celts` -> `MenuTechtreeCelts`, as the atlas names rows."""
    return ''.join(part[:1].upper() + part[1:]
                   for part in name.split('_') if part)


#: The icon tables `icons.json` keys by *civilization index*, and the
#: `civilizations.json` field that says which artwork a civilization uses.
CIV_ICON_TABLES = (
    ('CivTechTree', 'tech_tree_image_path'),
    ('CivEmblem', 'emblem_image_path'),
    ('InGameCivEmblem', 'emblem_image_path'),
)


def civ_icon_target(section: str, path: str) -> tuple[str, str, str]:
    """A civ's declared artwork as `(icons.json value, atlas row, image path)`.

    The value is what the game composes a row name from - the art's own file
    stem for the tech-tree button, `civ_emblems_<name>` for the emblem - and
    the image path is where a mod shipping that art keeps it under `widgetui/`.
    """
    stem = path.rsplit('/', 1)[-1].rsplit('.', 1)[0]
    if section == 'CivTechTree':
        return (stem, 'Icons' + _camel(stem),
                f'textures/ingame/icons/civ_techtree_buttons/{stem}.png')
    suffix = stem[len('civ_emblems_'):] \
        if stem.startswith('civ_emblems_') else stem
    prefix = 'ingame_civ_emblems' if section == 'InGameCivEmblem' else 'civ_emblems'
    return (f'{prefix}_{suffix}', 'CivEmblem' + _camel(suffix),
            f'textures/ingame/emblems/{suffix}.png')


def collect_mod_images(materials: dict, base: dict, civs: list[dict],
                       overlay_dirs: list[Path],
                       atlas_images) -> list[tuple[str, Path, str, str]]:
    """Every image the mods ship that the game's own sheets do not hold.

    These are the rows that cannot be drawn from a game sheet at all: the mod's
    own atlas rows (whose art the game has never had), plus the artwork a
    civilization declares where the game has no row for that name.

    A row is packed under the name the mods' `icons.json` *asks* for, which is
    not always how the row itself is spelled - Rome at War's Waterwheel row is
    `TechIconsT143WaterWheel` while its icons file asks for
    `TechIconsT143Waterwheel`, and only the second is ever looked up. Each entry
    is `(row name, image, path it records, the row name the material used)`.
    """
    game_rows = set()
    for definition in (entry.get('AtlasDef') for entry in
                       base.get('AtlasTextures', []) if isinstance(entry, dict)):
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if isinstance(image, dict):
                game_rows.add(image.get('RefName'))
    asked: dict[str, str] = {}
    for directory in overlay_dirs:
        icons_path = directory / 'widgetui' / 'icons.json'
        if not icons_path.is_file():
            continue
        try:
            document = jsondata.load_json(icons_path)[0]
        except Exception:  # noqa: BLE001 - an unreadable file is reported elsewhere
            continue
        if isinstance(document, dict):
            for entries in document.values():
                if isinstance(entries, dict):
                    for value in entries.values():
                        if isinstance(value, str) and value:
                            asked.setdefault(_fold(value), value)

    collected: dict[str, tuple[Path, str, str]] = {}
    for entry in materials.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if not isinstance(image, dict):
                continue
            name = image.get('RefName')
            relative = image.get('FileName')
            if not name or not relative or name in game_rows:
                continue
            path = atlas_images(overlay_dirs, relative)
            if path is not None:
                collected[asked.get(_fold(name), name)] = (path, relative, name)
    for civ in civs:
        for section, field in CIV_ICON_TABLES:
            path = civ.get(field)
            if not isinstance(path, str) or not path:
                continue
            _, row, relative = civ_icon_target(section, path)
            if row in game_rows or row in collected:
                continue
            found = atlas_images(overlay_dirs, relative)
            if found is not None:
                collected[row] = (found, relative, row)
    # A civilization's tech tree button carries its states under names the
    # engine derives from the civilization, and a mod that ships the art can
    # still forget to declare the row: the graphics mod ships
    # `menu_techtree_syracusans_hover.png` and `..._pressed.png` and its
    # materials name no row for either, so those states are drawn from an
    # unset box. The art is the mod's own, at the path the row would record.
    material_names = set()
    for entry in materials.get('Materials', []):
        definition = entry.get('MaterialDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict) and isinstance(definition.get('Name'), str):
            material_names.add(definition['Name'])
    for civ in civs:
        path = civ.get('tech_tree_image_path')
        internal = civ.get('internal_name')
        if not isinstance(path, str) or not path or not isinstance(internal, str):
            continue
        stem = path.rsplit('/', 1)[-1].rsplit('.', 1)[0]
        if not stem.startswith('menu_techtree_') or not internal:
            continue
        camel = _camel(internal.replace(' ', '_'))
        for suffix, state in (('', ''), ('_hover', 'Hover'),
                              ('_pressed', 'Pressed')):
            row = f'IconsMenuTechtree{camel}{state}'
            if row in game_rows or row in collected or row not in material_names:
                continue
            relative = ('textures/ingame/icons/civ_techtree_buttons/'
                        f'{stem}{suffix}.png')
            found = atlas_images(overlay_dirs, relative)
            if found is not None:
                collected[row] = (found, relative, row)
    return [(name, path, relative, used)
            for name, (path, relative, used) in sorted(collected.items())]


def _fold(name: str) -> str:
    """A name reduced to what a mod's typo in case or separators cannot change."""
    return name.lower().replace('_', '').replace('-', '')


def align_civ_icons(icons: object, materials: object,
                    civs: list[dict],
                    target_civs: list[dict] | None = None) -> tuple[int, list[str]]:
    """Point each civilization's icon tables at the artwork it declares.

    `CivTechTree`, `CivEmblem` and `InGameCivEmblem` are keyed by the
    civilization's *index*, and a data mod replaces the civilization at an
    index rather than moving it: the mod's civ 3 is not the game's civ 3. Left
    alone, every one of the mod's civilizations shows whichever artwork the
    game's civ at the same index shows - and where that index has no artwork of
    its own, a placeholder instead of an icon.

    The index in these tables is the one the *game's* own file uses for that
    civilization - its position in the game's civ list, which is what its icons
    are keyed by (the game's Huns are `017`, not wherever the mod's line-up puts
    them). A mod's civ occupies a slot by `data_name`, so the key is the game
    civ with the same `data_name`, and keying by the mod's own index instead is
    what made Goths show the Celts emblem and Huns the Numidians'.

    The mod's own `civilizations.json` says which art each of its civs uses
    (`tech_tree_image_path` -> `menu_techtree_celts`, `emblem_image_path` ->
    `civ_emblems_celts`), and those are exactly the values these tables hold,
    so the declared art is what they are set to. A name the atlas has no row
    for is reported and left as the game's: the art it needs is not in the
    sheet that loads, which is the re-pack problem, not a naming problem.
    """
    if not isinstance(icons, dict) or not isinstance(materials, dict) \
            or not civs:
        return 0, []
    rows = set()
    for entry in materials.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if isinstance(image, dict):
                rows.add(image.get('RefName'))

    changed = 0
    notes: list[str] = []
    slot_keys: dict[str, int] = {}
    for position, entry in enumerate(target_civs or []):
        data_name = entry.get('data_name')
        if data_name:
            slot_keys.setdefault(data_name, position)
    for index, civ in enumerate(civs):
        key = f'{slot_keys.get(civ.get("data_name"), index):03d}'
        for section, field in CIV_ICON_TABLES:
            table = icons.get(section)
            if not isinstance(table, dict) or key not in table:
                continue
            path = civ.get(field)
            if not isinstance(path, str) or not path:
                continue
            value, row, _ = civ_icon_target(section, path)
            if row not in rows:
                notes.append(f'{section}[{key}] {civ.get("internal_name")}: '
                             f'no {row} row in the atlas, so the art it '
                             f'declares ({path}) cannot be drawn')
                continue
            if table.get(key) != value:
                table[key] = value
                changed += 1
    return changed, notes


def civilizations_of(overlay_dirs: list[Path]) -> list[dict]:
    """The civilization list a GUI overlay set describes, if it ships one."""
    for directory in overlay_dirs:
        path = (directory / 'resources' / '_common' / 'dat'
                / 'civilizations.json')
        if not path.is_file():
            continue
        try:
            document, _ = jsondata.load_json(path)
        except Exception:  # noqa: BLE001 - this file is optional here
            continue
        entries = (document.get('civilization_list')
                   if isinstance(document, dict) else None)
        if isinstance(entries, list):
            return entries
    return []


def _lock_civ_slots(base: object, overlay: object) -> tuple[object, int]:
    """Drop a mod's stale entries for civ slots the current game already fills."""
    if not isinstance(base, dict) or not isinstance(overlay, dict):
        return overlay, 0
    stripped = dict(overlay)
    ignored = 0
    for section in CIV_SLOT_SECTIONS:
        entries = stripped.get(section)
        if not isinstance(entries, dict):
            continue
        base_entries = base.get(section)
        if not isinstance(base_entries, dict):
            continue
        keep = {key: value for key, value in entries.items()
                if key not in base_entries}
        ignored += len(entries) - len(keep)
        stripped[section] = keep
    return stripped, ignored


def _widget_types(node: object, out: dict) -> None:
    """Collect {widget name: type} from a layout document."""
    if isinstance(node, dict):
        widgets = node.get('Widget')
        if isinstance(widgets, dict):
            name, kind = widgets.get('Name'), widgets.get('Type')
            if isinstance(name, str) and isinstance(kind, str):
                out.setdefault(name, kind)
        for value in node.values():
            _widget_types(value, out)
    elif isinstance(node, list):
        for item in node:
            _widget_types(item, out)


def _widgets_in(node: object, out: list) -> None:
    """Collect every widget dictionary in a layout document."""
    if isinstance(node, dict):
        widgets = node.get('Widget')
        if isinstance(widgets, dict):
            out.append(widgets)
        for value in node.values():
            _widgets_in(value, out)
    elif isinstance(node, list):
        for item in node:
            _widgets_in(item, out)


def align_widget_types(base: object, merged: object) -> int:
    """Adopt the game's widget *types* for widgets the mod's layout also has.

    A widget's type is behaviour, not decoration: the tech tree description is a
    `MarkUpTextBox` in the current game, which parses `<b>`, `<i>`, `<GREY>` and
    friends, while the mod's older layout declares the same widget a plain
    `TextBox`, which prints the tags literally. Only the type is taken from the
    game - the mod's positions, sizes and children are left alone.
    """
    reference: dict = {}
    _widget_types(base, reference)
    if not reference:
        return 0
    aligned = 0
    widgets: list = []
    _widgets_in(merged, widgets)
    for widget in widgets:
        name, kind = widget.get('Name'), widget.get('Type')
        if not isinstance(name, str):
            continue
        current = reference.get(name)
        if isinstance(current, str) and isinstance(kind, str) and current != kind:
            widget['Type'] = current
            aligned += 1
    return aligned


def extract_materials_delta(base: dict, merged: dict) -> tuple[dict, dict]:
    """Extract only mod-added or mod-modified entries for `moddedmaterials.json`.

    Never emits base-game `AtlasDef` blocks: copying base UV boxes into a mod
    is what breaks UI whenever a future DE patch repacks its atlases. Any
    borrowed-civ alias row that was added onto a base sheet (e.g. `IceniIcon`
    borrowing `CeltsIcon`) is instead resolved at the `MaterialDef` level by
    re-pointing `TextureRef` at the base sheet's own `RefName`.

    Returns ``(delta_document, stats)``.
    """
    base_atlases: dict[str, dict] = {}
    for entry in base.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict) and definition.get('Name'):
            base_atlases[definition['Name']] = definition

    # Map borrowed alias rows on base atlases back to the base RefName whose
    # box they copied, so `MaterialDef` can reference the base row directly
    # without emitting any base `AtlasDef` in `moddedmaterials.json`.
    borrowed_ref_map: dict[tuple[str, str], str] = {}
    mod_atlases: list[dict] = []
    base_atlases_omitted = 0
    for entry in merged.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        atlas_name = definition.get('Name')
        if atlas_name not in base_atlases:
            mod_atlases.append(entry)
            continue
        base_atlases_omitted += 1
        original = base_atlases[atlas_name]
        base_rows = [row for row in original.get('Textures', [])
                     if isinstance(row, dict)]
        base_names = {row.get('RefName') for row in base_rows}
        base_by_box: dict[tuple, str] = {}
        base_by_file: dict[str, str] = {}
        for row in base_rows:
            ref = row.get('RefName')
            if not isinstance(ref, str):
                continue
            file_name = row.get('FileName')
            folded = _fold(file_name) if isinstance(file_name, str) else ''
            box = (folded, row.get('imageTLX'), row.get('imageTLY'),
                   row.get('imageBRX'), row.get('imageBRY'))
            base_by_box.setdefault(box, ref)
            if folded:
                base_by_file.setdefault(folded, ref)
        for row in definition.get('Textures', []):
            if not isinstance(row, dict):
                continue
            ref = row.get('RefName')
            if not isinstance(ref, str) or ref in base_names:
                continue
            file_name = row.get('FileName')
            folded = _fold(file_name) if isinstance(file_name, str) else ''
            box = (folded, row.get('imageTLX'), row.get('imageTLY'),
                   row.get('imageBRX'), row.get('imageBRY'))
            target_ref = base_by_box.get(box) or base_by_file.get(folded)
            if target_ref is not None:
                borrowed_ref_map[(atlas_name, ref)] = target_ref

    base_globals: dict[str, dict] = {}
    for entry in base.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict) and definition.get('Name'):
            base_globals[definition['Name']] = definition
    delta_globals: list[dict] = []
    globals_added = globals_modified = 0
    for entry in merged.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        name = definition.get('Name')
        if name not in base_globals:
            delta_globals.append(entry)
            globals_added += 1
        elif definition != base_globals[name]:
            delta_globals.append(entry)
            globals_modified += 1

    # Also index by RefName alone for stale mod materials whose AtlasRef named
    # a different sheet than the one currently holding the borrowed base row.
    borrowed_by_ref: dict[str, tuple[str, str]] = {}
    for (atlas_name, alias_ref), target_ref in borrowed_ref_map.items():
        borrowed_by_ref.setdefault(alias_ref, (atlas_name, target_ref))

    base_materials: dict[str, dict] = {}
    base_blend_by_atlas_ref: dict[tuple[str, str], str] = {}
    for entry in base.get('Materials', []):
        definition = entry.get('MaterialDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict) and definition.get('Name'):
            base_materials[definition['Name']] = definition
            if definition.get('Type') == 'Atlas' and definition.get('Blend'):
                key = (definition.get('AtlasRef'), definition.get('TextureRef'))
                base_blend_by_atlas_ref.setdefault(key, definition['Blend'])
    delta_materials: list[dict] = []
    seen_materials: set[str] = set()
    materials_added = materials_modified = borrowed_repointed = 0
    for entry in merged.get('Materials', []):
        definition = entry.get('MaterialDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        candidate = dict(definition)
        if candidate.get('Type') == 'Atlas':
            key = (candidate.get('AtlasRef'), candidate.get('TextureRef'))
            if key in borrowed_ref_map:
                candidate['TextureRef'] = borrowed_ref_map[key]
                borrowed_repointed += 1
            elif candidate.get('TextureRef') in borrowed_by_ref:
                atlas_name, target_ref = borrowed_by_ref[candidate['TextureRef']]
                candidate['AtlasRef'] = atlas_name
                candidate['TextureRef'] = target_ref
                borrowed_repointed += 1
        name = candidate.get('Name')
        if isinstance(name, str):
            seen_materials.add(name)
        if name not in base_materials:
            delta_materials.append({'MaterialDef': candidate})
            materials_added += 1
        elif candidate != base_materials[name]:
            delta_materials.append({'MaterialDef': candidate})
            materials_modified += 1

    # Borrowed rows added directly onto a base atlas (e.g. `IconsMenuTechtreeIceni`
    # aliasing `IconsMenuTechtreeCelts`) lose their atlas row when base sheets are
    # omitted, so emit a `MaterialDef` pointing straight at the base row whenever
    # no material with that name already exists.
    for (atlas_name, alias_ref), target_ref in sorted(borrowed_ref_map.items()):
        if alias_ref in seen_materials or alias_ref in base_materials:
            continue
        blend = (base_materials.get(target_ref, {}).get('Blend')
                 or base_blend_by_atlas_ref.get((atlas_name, target_ref))
                 or 'InverseAlpha')
        delta_materials.append({'MaterialDef': {
            'Name': alias_ref,
            'Type': 'Atlas',
            'Blend': blend,
            'TextureRef': target_ref,
            'AtlasRef': atlas_name,
        }})
        seen_materials.add(alias_ref)
        materials_added += 1
        borrowed_repointed += 1

    delta: dict = {
        'Materials': delta_materials,
        'AtlasTextures': mod_atlases,
        'GlobalTextures': delta_globals,
    }
    stats = {
        'materials_added': materials_added,
        'materials_modified': materials_modified,
        'global_textures_added': globals_added,
        'global_textures_modified': globals_modified,
        'atlases_added': len(mod_atlases),
        'base_atlases_omitted': base_atlases_omitted,
        'borrowed_materials_repointed': borrowed_repointed,
    }
    return delta, stats


def effective_materials(base: dict, delta: dict) -> dict:
    """Combine base `materials.json` with an additive `moddedmaterials.json`.

    Empty lists in an additive delta mean "no additions in this section",
    never "wipe the base section".
    """
    non_empty = {key: value for key, value in delta.items()
                 if not (isinstance(value, list) and not value)}
    return merge(base, non_empty)


def _materials_overlay_paths(overlay_dirs: list[Path]) -> list[Path]:
    """Collect material overlay files from each mod, legacy or additive."""
    found: list[Path] = []
    for directory in overlay_dirs:
        for filename in ('materials.json', MODDED_MATERIALS_FILE):
            candidate = directory / 'widgetui' / filename
            if candidate.is_file():
                found.append(candidate)
    return found


def build_ui_layer(target_dir: Path, out_dir: Path,
                   overlay_dirs: list[Path],
                   materials_mode: str = 'merged') -> UiMergeResult:
    """Write merged copies of the GUI files the mod (or a sibling mod) ships.

    When ``materials_mode == 'modded'``, emits an additive
    `widgetui/moddedmaterials.json` containing only mod-added/modified entries
    (no base-game `AtlasDef` blocks and no full `materials.json`).
    """
    if materials_mode not in MATERIALS_MODES:
        raise ValueError(
            f'materials_mode must be one of {MATERIALS_MODES}, '
            f'got {materials_mode!r}')
    result = UiMergeResult()
    # <install>/resources/_common/dat -> <install>/widgetui
    base_dir = Path(target_dir).parents[2] / 'widgetui'
    if not base_dir.is_dir():
        result.problems.append(f'no widgetui directory in the game data: '
                               f'{base_dir}')
        return result

    materials_document = None
    overlay_civs: list[dict] | None = None
    for name in UI_FILES:
        base_path = base_dir / name
        if name == 'materials.json':
            overlays = _materials_overlay_paths(overlay_dirs)
        else:
            overlays = [directory / 'widgetui' / name for directory in overlay_dirs
                        if (directory / 'widgetui' / name).is_file()]
        if not overlays:
            result.skipped.append(
                MODDED_MATERIALS_FILE
                if name == 'materials.json' and materials_mode == 'modded'
                else name)
            continue
        if name in LAYOUT_FILES:
            # Take the last source's markup whole; the game's own layout is the
            # fallback only when every mod ships nothing.
            source = overlays[-1]
            merged, issues = jsondata.load_json(source)
            for issue in issues:
                result.problems.append(f'{name}: {source.name} {issue}')
            types_aligned = 0
            if base_path.is_file():
                base_document, _ = jsondata.load_json(base_path)
                types_aligned = align_widget_types(base_document, merged)
            target = out_dir / 'widgetui' / name
            jsondata.write_document(merged, target)
            result.written.append(name)
            result.detail[name] = {
                'base': 0,
                'mod': _entry_count(merged),
                'merged': _entry_count(merged),
                'added_from_base': 0,
                'sources': [str(path) for path in overlays],
                'verbatim_from': str(source),
                'widget_types_aligned': types_aligned,
                'layout_rows_restored': 0,
                'icon_values_repaired': 0,
                'icon_values_left_dangling': 0,
                'base_icon_values_dangling': 0,
                'civ_slot_ids_ignored': 0,
            }
            continue
        base_document = None
        ignored_civ_slots = 0
        if not base_path.is_file():
            result.problems.append(f'{name}: the game ships no such file; '
                                   f'copied from the mod unchanged')
            merged = jsondata.load_json(overlays[0])[0]
            base_count = 0
        else:
            document, issues = jsondata.load_json(base_path)
            for issue in issues:
                result.problems.append(f'{name}: base file {issue}')
            base_count = _entry_count(document)
            merged = document
            base_document = document
            for path in overlays:
                overlay, issues = jsondata.load_json(path)
                for issue in issues:
                    result.problems.append(f'{name}: {path.name} {issue}')
                if name == 'icons.json' and base_document is not None:
                    overlay, ignored = _lock_civ_slots(base_document, overlay)
                    ignored_civ_slots += ignored
                if path.name == MODDED_MATERIALS_FILE \
                        and isinstance(merged, dict) \
                        and isinstance(overlay, dict):
                    merged = effective_materials(merged, overlay)
                else:
                    merged = merge(merged, overlay)
        layout_restored = 0
        layout_notes: list[str] = []
        mod_sheet_rows = 0
        borrowed_rows = 0
        repaired = dangling = 0
        civ_icons_aligned = 0
        civ_icon_notes: list[str] = []
        delta_stats: dict | None = None
        output_name = name
        document_to_write = merged
        if name == 'materials.json' and base_document is not None:
            textures_restored, texture_notes = restore_missing_texture_files(
                base_document, merged, overlay_dirs, base_dir)
            if textures_restored:
                result.notes.append(
                    f'materials.json: {textures_restored} textures the mod '
                    f'names but does not ship fell back to the game\'s own file '
                    f'({"; ".join(texture_notes[:3])})')
            repointed, repoint_notes = repoint_missing_texture_names(
                merged, overlay_dirs, base_dir)
            if repointed:
                result.notes.append(
                    f'materials.json: {repointed} textures the mod names with '
                    f'the wrong file name now point at the file the mod ships '
                    f'({"; ".join(repoint_notes[:3])})')
            pruned, pruned_notes = prune_unshipped_global_textures(
                base_document, merged, overlay_dirs, base_dir)
            if pruned:
                result.notes.append(
                    f'materials.json: {pruned} dead mod-only global '
                    f'texture(s) whose file nothing ships were pruned '
                    f'({"; ".join(pruned_notes[:3])})')
            if overlay_civs is None:
                overlay_civs = civilizations_of(overlay_dirs)
            images = collect_mod_images(merged, base_document, overlay_civs,
                                        overlay_dirs, atlas.find_image)
            if images:
                try:
                    sheet = atlas.pack(images)
                    target = atlas.write(sheet, out_dir / 'widgetui')
                except atlas.NoPillow as error:
                    result.notes.append(f'materials.json: {error}')
                else:
                    merged.setdefault('AtlasTextures', []).append(
                        {'AtlasDef': sheet.definition()})
                    mod_sheet_rows = len(sheet.rows)
                    # A material names the sheet *and* the row it is drawn
                    # from, so a row that moves to the mod's own sheet takes its
                    # material with it - otherwise the material keeps pointing
                    # at a game sheet that never held it, and the icon id is
                    # left without anything to resolve to.
                    moved = {used: row['RefName']
                             for row, used in zip(sheet.rows, sheet.used)}
                    repointed = 0
                    for entry in merged.get('Materials', []):
                        definition = (entry.get('MaterialDef')
                                      if isinstance(entry, dict) else None)
                        if not isinstance(definition, dict):
                            continue
                        if (definition.get('Type') == 'Atlas'
                                and definition.get('TextureRef') in moved
                                and definition.get('AtlasRef') != atlas.SHEET_NAME):
                            definition['TextureRef'] = moved[definition['TextureRef']]
                            definition['AtlasRef'] = atlas.SHEET_NAME
                            repointed += 1
                    faults = atlas.verify(
                        sheet, out_dir / 'widgetui',
                        {name: path for name, path, _, _ in images})
                    result.notes.append(
                        f'materials.json: {mod_sheet_rows} of the mod\'s own '
                        f'images packed into {atlas.SHEET_FILE} '
                        f'({target.stat().st_size / 1e6:.1f} MB, {repointed} '
                        f'materials re-pointed at it)'
                        + (f' - CHECK FAILED: {"; ".join(faults[:3])}'
                           if faults else ''))
            layout_restored, layout_notes = restore_base_layout(
                base_document, merged)
            result.notes.extend(f'materials.json: {note}'
                                for note in layout_notes)
            aliases = add_material_aliases(merged)
            if aliases:
                result.notes.append(
                    f'materials.json: {aliases} materials added under the name '
                    f'their atlas row uses, so an icon id that looks the row '
                    f'name up finds a material')
            borrowed_rows, borrow_notes = alias_borrowed_civ_rows(
                base_document, merged, overlay_civs or [])
            result.notes.extend(f'materials.json: {note}'
                                for note in borrow_notes)
            if materials_mode == 'modded':
                output_name = MODDED_MATERIALS_FILE
                document_to_write, delta_stats = extract_materials_delta(
                    base_document, merged)
                shipped = ship_referenced_textures(
                    document_to_write, overlay_dirs, out_dir)
                # Effective table `base ∪ delta` is what icons.json resolves
                # against at runtime.
                materials_document = effective_materials(
                    base_document, document_to_write)
                result.notes.append(
                    f'{MODDED_MATERIALS_FILE}: extracted additive delta '
                    f'({delta_stats["materials_added"]} new / '
                    f'{delta_stats["materials_modified"]} modified materials, '
                    f'{delta_stats["global_textures_added"]} new / '
                    f'{delta_stats["global_textures_modified"]} modified '
                    f'global textures, {delta_stats["atlases_added"]} mod '
                    f'atlas(es), {delta_stats["base_atlases_omitted"]} base '
                    f'atlas(es) omitted, '
                    f'{delta_stats["borrowed_materials_repointed"]} borrowed '
                    f'material(s) pointed directly at base atlas rows)')
            else:
                shipped = ship_referenced_textures(merged, overlay_dirs, out_dir)
                materials_document = merged
            if shipped:
                result.notes.append(
                    f'{output_name}: {shipped} texture files the mod\'s rows '
                    f'name were copied into this mod, so it does not depend on '
                    f'another mod for its own art')
        if (name == 'icons.json' and base_document is not None
                and materials_document is not None):
            tables = _resolve_tables(materials_document)
            repaired, dangling = repair_icon_values(
                base_document, merged, tables)
            base_dangling = dangling_count(base_document, tables)
            if overlay_civs is None:
                overlay_civs = civilizations_of(overlay_dirs)
            target_civs_document = jsondata.load(Path(target_dir),
                                                 'civilizations.json')
            target_civs = (target_civs_document.document['civilization_list']
                           if target_civs_document is not None else [])
            civ_icons_aligned, civ_icon_notes = align_civ_icons(
                merged, materials_document, overlay_civs, target_civs)
            result.notes.extend(f'icons.json: {note}'
                                for note in civ_icon_notes)
        mod_count = _entry_count(jsondata.load_json(overlays[-1])[0])
        target = out_dir / 'widgetui' / output_name
        jsondata.write_document(document_to_write, target)
        if name == 'materials.json' and materials_document is None:
            materials_document = document_to_write
        result.written.append(output_name)
        detail = {
            'base': base_count,
            'mod': mod_count,
            'merged': _entry_count(document_to_write),
            'added_from_base': (0 if materials_mode == 'modded'
                                and name == 'materials.json'
                                else max(0, _entry_count(document_to_write)
                                         - mod_count)),
            'sources': [str(path) for path in overlays],
            'layout_rows_restored': layout_restored,
            'icon_values_repaired': repaired,
            'icon_values_left_dangling': dangling,
            'base_icon_values_dangling': (base_dangling
                                          if name == 'icons.json' else 0),
            'civ_slot_ids_ignored': ignored_civ_slots,
            'civ_icons_aligned': civ_icons_aligned,
            'mod_sheet_rows': mod_sheet_rows,
            'borrowed_civ_rows': borrowed_rows,
        }
        if delta_stats is not None:
            detail['materials_delta'] = delta_stats
        result.detail[output_name] = detail
    return result


def build_ui_mod(target_dir: Path, out_dir: Path, overlay_dirs: list[Path],
                 title: str, author: str | None = None,
                 description: str | None = None,
                 version: str | None = None,
                 materials_mode: str = 'merged') -> UiMergeResult:
    """Write the merged GUI layer as its own standalone *regular* mod.

    A data mod cannot deliver `widgetui/`: the game activates it when a game is
    created, while the UI markup is read from the enabled mods at startup, and
    the Rome at War graphics mods ship their own copies of the same four files.
    The GUI layer therefore has to travel in a mod without a DAT in it.
    """
    result = build_ui_layer(target_dir, out_dir, overlay_dirs,
                            materials_mode=materials_mode)
    manifest = {
        'Author': author or 'aoe2-uplift',
        'CacheStatus': 0,
        'Description': description or (
            'Additive Age of Empires II DE GUI layer generated by '
            'aoe2-uplift: mod-only materials (moddedmaterials.json) and '
            'repaired icons. Ships no base atlases and no DAT.'
            if materials_mode == 'modded' else
            'Merged Age of Empires II DE GUI layer generated by aoe2-uplift: '
            'the game\'s own widgetui files with the data mod\'s icons and '
            'materials merged in. Ships no data and no DAT.'),
        'Title': ' '.join(part for part in (title, version) if part),
    }
    path = Path(out_dir) / 'info.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    result.manifest = f'{path} (Title: {manifest["Title"]})'
    return result
