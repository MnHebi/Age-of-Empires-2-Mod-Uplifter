"""Full validation of a built (or installed) data mod before it is published.

Every check here exists because something like it was once wrong and shipped:
an id remapped through the wrong table (in range often enough to look valid), a
patch entry lost or overwritten, a side-data file naming an id that no longer
exists, a civilization with no icon rows, a companion sheet relaid. The gate
names each check, says what it measured, and fails loudly rather than warning
quietly.

Usage:
    py -3.12 tools/validate_build.py [mod dir] [--companion <dir>]
        [--based-on <base data dir>] [--target <game data dir>] [--json <file>]
        [--source <mod the build came from>]

Defaults: the installed `raw-datamod-uplifted`, no companion, base
`Pre-Chronicles`, target the installed game. Exit code is 1 if any check FAILs.
`--source` is part of a release invocation, not an extra: the civilization-scope
cross-check cannot run without the mod the build came from, and a technology
published to every civilization is what produced unbounded gold before
`.31` (`diag-gold-v31-razing-bounty`). `--source` also adds the checks that need
to know what the source showed: every civilization's display name and
tech-tree description, and that no file the source shipped went missing.

A finding that has been looked at and accepted for one particular mod is kept
in `ACKNOWLEDGED`: it is still reported, with the reason, as an acknowledged
note, and it stops blocking the release for that mod only. A *new* finding of
the same kind still fails, so an old acknowledgement cannot hide a new problem.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import (identity, jsondata, paths, refs, spaces, triage,  # noqa: E402
                         verify, widgetui as widgetui_mod)
from aoe2_uplift.dataset import SIDE_DATA_FILES, Dataset, locate_data_dir  # noqa: E402
from aoe2_uplift.uplift import (  # noqa: E402
    CLASS_GARRISON_FIREPOWER, NON_MAP_OBJECT_UNIT_TYPES,
    _target_has_civ_specific_graphics, _trainable, animation_references,
    graphic_files_by_name, introduced_by_patch, map_object_ids,
    parse_dat_version, undrawable_animations)

MODS = paths.local_mods_dir()
DEFAULT_MOD = MODS / 'raw-datamod-uplifted'
DEFAULT_COMPANION = MODS / 'raw-gui-uplifted'
DEFAULT_BASE = paths.default_base_dir()

#: Which ID space each side-data file's keys name, for the range check.
SPACE_LENGTH = None  # filled in once the target DAT is parsed

#: Findings that have been looked at and accepted for one particular mod, each
#: with the reason it is accepted. A failure whose detail matches one of these
#: is reported as an acknowledged note instead of blocking the release;
#: anything else still fails, so a new problem of the same kind cannot hide
#: behind an old acknowledgement. Keep every entry narrow and the reason
#: concrete - it is the record of why this build ships with it.
ACKNOWLEDGED = (
    {
        'mod': 'raw-gui-uplifted',
        'check': 'gui/texture-files',
        'item': 'RedBullWololoElReinadoIcon',
        'reason': 'Rome at War declares this Red Bull Wololo: El Reinado icon '
                  'in its own materials.json (the datamod and graphics Part 1) '
                  'and ships no art for it; no mod and not the game references '
                  'it, so nothing can draw it. The base game\'s own event icon '
                  'is RedBullWololoLogo. Reviewed 2026-09-29.',
    },
)


def acknowledged(mod: str, check: str, text: str) -> str | None:
    """The reason this finding is accepted for `mod`, or None if it is not."""
    for entry in ACKNOWLEDGED:
        if (entry['mod'] == mod and entry['check'] == check
                and entry['item'] in text):
            return entry['reason']
    return None


class Gate:
    """Collects check results and prints them."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def check(self, name: str, status: str, detail: str) -> None:
        self.rows.append({'check': name, 'status': status, 'detail': detail})
        mark = {'PASS': 'ok  ', 'FAIL': 'FAIL', 'NOTE': 'note'}[status]
        print(f'  [{mark}] {name:<26} {detail}', flush=True)

    @property
    def failed(self) -> list[dict]:
        return [row for row in self.rows if row['status'] == 'FAIL']


def data_dir_of(path: Path) -> Path:
    return locate_data_dir(path) if (locate_data_dir(path) / 'empires2_x2_p1.dat'
                                     ).is_file() else triage.data_dir_of(path)


def mod_root_of(data_dir: Path) -> Path:
    """The mod folder a `resources/_common/dat` sits in, or the folder itself."""
    return data_dir.parents[2] if data_dir.parent.name == '_common' else data_dir


#: DAT fields whose values are string ids, by ID space. `language_dll_*` names
#: the key-value text an entry shows; a unit or technology whose id resolves to
#: nothing draws as "NO VALUE FOR LOCSTRINGID" in the game.
STRING_FIELDS = {
    'tech': ('language_dll_name', 'language_dll_description',
             'language_dll_help', 'language_dll_tech_tree'),
    'unit': ('language_dll_name', 'language_dll_creation',
             'language_dll_help', 'language_dll_hotkey_text'),
}


def referenced_string_ids(dat, document: dict | None) -> set[int]:
    """Every string id a dataset's DAT and `civilizations.json` point at."""
    found: set[int] = set()
    for space, fields in STRING_FIELDS.items():
        for entry in verify.entries_of(dat, space):
            if entry is None:
                continue
            for field in fields:
                value = getattr(entry, field, None)
                if isinstance(value, int) and value > 0:
                    found.add(value)
    for entry in (document or {}).get('civilization_list', []):
        for field in ('name_string_id', 'tech_tree_description_string_id'):
            value = entry.get(field)
            if isinstance(value, int) and value > 0:
                found.add(value)
        for pair in entry.get('unique_unit_string_ids') or []:
            if not isinstance(pair, dict):
                continue
            for value in pair.values():
                if isinstance(value, int) and value > 0:
                    found.add(value)
    return found


def civ_list(data_dir: Path) -> list[dict]:
    """The `civilization_list` of a dataset, or an empty one."""
    path = data_dir / 'civilizations.json'
    if not path.is_file():
        return []
    document, _ = jsondata.load_json(path)
    if not isinstance(document, dict):
        return []
    return list(document.get('civilization_list') or [])


def camel_case(name: object) -> str:
    """`Roman Empire` -> `RomanEmpire`, the way `materials.json` spells it."""
    return ''.join(part[:1].upper() + part[1:]
                   for part in str(name).replace(' ', '_').split('_'))


def check_companion(gate: Gate, companion_root: Path, target_dir: Path,
                    line_up: dict | None) -> None:
    """The GUI layer's checks. A folder that is not there is a FAIL, not a
    crash: the gate reports, and the person running it decides what to fix."""
    widgetui = companion_root / 'widgetui'
    modded_path = widgetui / widgetui_mod.MODDED_MATERIALS_FILE
    legacy_path = widgetui / 'materials.json'
    additive = modded_path.is_file()
    materials_name = (widgetui_mod.MODDED_MATERIALS_FILE if additive
                      else 'materials.json')
    expected = ('icons.json', materials_name, 'screentechtree.json',
                'techtreepreviewpanel.json')
    missing = [name for name in expected if not (widgetui / name).is_file()]
    stale_full = additive and legacy_path.is_file()
    gate.check('gui/files',
               'PASS' if (not missing and not stale_full) else 'FAIL',
               f'{len(expected) - len(missing)}/{len(expected)} GUI '
               f'files present under {companion_root} (mode={materials_name}); '
               f'missing: {missing}'
               + ('; CONFLICT: legacy materials.json is also present beside '
                  'moddedmaterials.json' if stale_full else ''))
    material_path = modded_path if additive else legacy_path
    game_ui = target_dir.parents[2] / 'widgetui' / 'materials.json'
    if not (material_path.is_file() and game_ui.is_file()):
        gate.check('gui/sheets-in-place', 'FAIL',
                   f'cannot compare the sheets: {material_path} or {game_ui} '
                   f'is missing')
        return
    materials = json.loads(material_path.read_text(encoding='utf-8-sig'))
    game_materials = json.loads(game_ui.read_text(encoding='utf-8-sig'))

    def by_atlas(document):
        out = {}
        for entry in document.get('AtlasTextures', []):
            definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
            if isinstance(definition, dict) and definition.get('Name'):
                out[definition['Name']] = definition
        return out

    ours, theirs = by_atlas(materials), by_atlas(game_materials)
    relaid = []
    if additive:
        # An additive `moddedmaterials.json` must never emit a base-game atlas
        # sheet: doing so freezes old UV boxes and breaks on future DE patches.
        for name in sorted(set(ours) & set(theirs)):
            relaid.append(
                f'{name}: base-game atlas must not be emitted in '
                f'{widgetui_mod.MODDED_MATERIALS_FILE}')
        gate.check('gui/sheets-in-place', 'PASS' if not relaid else 'FAIL',
                   f'{len(theirs)} game atlases, {len(ours)} mod-only atlas(es) '
                   f'in {widgetui_mod.MODDED_MATERIALS_FILE}; '
                   f'{len(relaid)} base atlas override(s)')
    else:
        for name, definition in ours.items():
            original = theirs.get(name)
            if original is None:
                continue
            if (definition.get('MaxWidth'), definition.get('MaxHeight')) != \
                    (original.get('MaxWidth'), original.get('MaxHeight')):
                relaid.append(f'{name}: canvas '
                              f'{definition.get("MaxWidth")}x'
                              f'{definition.get("MaxHeight")} against the '
                              f'game\'s {original.get("MaxWidth")}x'
                              f'{original.get("MaxHeight")}')
                continue
            game_rows = {image['RefName']: image
                         for image in original.get('Textures', [])}
            for image in definition.get('Textures', []):
                twin = game_rows.get(image['RefName'])
                if twin is not None and twin != image:
                    relaid.append(f'{name}: row {image["RefName"]} moved')
                    break
        gate.check('gui/sheets-in-place', 'PASS' if not relaid else 'FAIL',
                   f'{len(theirs)} game atlases, {len(ours)} in the companion; '
                   f'{len(relaid)} relaid or moved')
    for item in relaid[:6]:
        gate.check('gui/sheets-in-place/one', 'NOTE', item)

    effective = (widgetui_mod.effective_materials(game_materials, materials)
                 if additive else materials)
    tables = widgetui_mod._resolve_tables(effective)
    rows: dict[str, str] = {}
    for entry in effective.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if isinstance(image, dict) and image.get('RefName'):
                rows.setdefault(image['RefName'], definition.get('Name', ''))
    absent: list[str] = []
    unaliased: list[str] = []
    for civ in (line_up or {}).get('civilization_list', []):
        internal = civ.get('internal_name')
        if not internal:
            continue
        wanted_civ = camel_case(internal)
        # A civilization that declares another's artwork (Rome at War's Iceni
        # draws the Celts roundel) needs the row or material named after *it*;
        # where the companion has the borrowed row but not that one, the engine
        # draws the icon from an unset box - the corrupted icon this check
        # exists for.
        borrowed = widgetui_mod.declared_civ_name(civ)
        source_civ = camel_case(borrowed) if borrowed else None
        for pattern in widgetui_mod.CIV_ROW_PATTERNS:
            wanted = pattern.format(civ=wanted_civ)
            if wanted in rows or widgetui_mod.resolves(wanted, tables):
                continue
            absent.append(f'{internal}: {wanted}')
            if source_civ and pattern.format(civ=source_civ) in rows:
                unaliased.append(
                    f'{internal}: {wanted} is missing even though '
                    f'{pattern.format(civ=source_civ)}, the art it declares, '
                    f'is in the companion')
    gate.check('gui/civ-rows',
               'FAIL' if unaliased else ('NOTE' if absent else 'PASS'),
               f'{len(absent)} rows the engine asks for by civilization name '
               f'are not in the companion; {len(unaliased)} of them have their '
               f'declared art there')
    for item in (unaliased + absent)[:6]:
        gate.check('gui/civ-rows/one', 'NOTE', item)

    # Every texture the merged files name has to exist somewhere in the stack,
    # or the screen draws the missing-texture checkerboard. The campaign map
    # overlays were named `.png` while the game ships them `.dds`, which is
    # exactly what the campaign selection screen showed.
    install = target_dir.parents[2]
    named: list[tuple[str, str]] = []
    for entry in materials.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict) and definition.get('FileName'):
            named.append((str(definition.get('Name')), definition['FileName']))
    for entry in materials.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if isinstance(image, dict) and image.get('FileName'):
                named.append((str(image.get('RefName')), image['FileName']))
    # The stack that can satisfy a texture name is the game, every mod the
    # merges draw from, and this mod: the Rome at War civ emblems and building
    # icons are shipped by the graphics mods, not by the game and not here.
    roots = [install, install / 'widgetui', companion_root,
             companion_root / 'widgetui']
    for mods_folder in (MODS, MODS.parent / 'subscribed'):
        if not mods_folder.is_dir():
            continue
        for folder in sorted(mods_folder.iterdir()):
            if folder.is_dir():
                roots.extend((folder, folder / 'widgetui'))
    roots = tuple(roots)
    # The game declares plenty of its own art that it ships packaged rather
    # than as a loose file (`textures/backgrounds/create_scenario.jpg` and the
    # rest of its menu art). Those names are inherited by the merge, they are
    # the game's own business, and the game resolves them - so a name the
    # game's own materials file declares is not this build's problem. What the
    # check is for is a name the *mod* introduced that nothing ships, which is
    # how the campaign overlays sat on `.png` while the game had `.dds`.
    declared_by_game = set()
    for entry in game_materials.get('GlobalTextures', []):
        definition = entry.get('TextureDef') if isinstance(entry, dict) else None
        if isinstance(definition, dict) and definition.get('FileName'):
            declared_by_game.add(
                str(definition['FileName']).replace('\\', '/').lstrip('/'))
    for entry in game_materials.get('AtlasTextures', []):
        definition = entry.get('AtlasDef') if isinstance(entry, dict) else None
        if not isinstance(definition, dict):
            continue
        for image in definition.get('Textures', []):
            if isinstance(image, dict) and image.get('FileName'):
                declared_by_game.add(
                    str(image['FileName']).replace('\\', '/').lstrip('/'))
    unresolved = []
    for label, path in named:
        relative = str(path).replace('\\', '/').lstrip('/')
        if relative in declared_by_game:
            continue
        if not any((root / relative).is_file() for root in roots):
            unresolved.append(f'{label}: {path}')
    # Who this companion is, for the acknowledgement list: its Title without
    # the build version, so the built folder and the installed one agree
    # (`test-mods/ui-companion` and `mods/local/raw-gui-uplifted` are the same
    # mod and both say "raw-gui-uplifted ...").
    companion_name = companion_root.name
    companion_info = companion_root / 'info.json'
    if companion_info.is_file():
        try:
            title = str(json.loads(companion_info.read_text(
                encoding='utf-8-sig')).get('Title', '')).strip()
        except Exception:
            title = ''
        head, _, tail = title.rpartition(' ')
        if head and '-' in tail and '.' in tail:
            companion_name = head
        elif title:
            companion_name = title
    blocking: list[str] = []
    skipped: list[tuple[str, str]] = []
    for item in unresolved:
        reason = acknowledged(companion_name, 'gui/texture-files', item)
        if reason:
            skipped.append((item, reason))
        else:
            blocking.append(item)
    gate.check('gui/texture-files', 'PASS' if not blocking else 'FAIL',
               f'{len(named)} texture files named by the merged GUI; '
               f'{len(blocking)} are shipped by nothing in the stack and '
               f'named by nothing the game itself declares'
               + (f'; {len(skipped)} acknowledged for {companion_name}'
                  if skipped else ''))
    for item, reason in skipped:
        gate.check('gui/texture-files/acknowledged', 'NOTE',
                   f'{item} - {reason}')
    for item in blocking[:8]:
        gate.check('gui/texture-files/one', 'NOTE', item)


def declared_ids(document: object, key_refs: dict) -> list[tuple[str, int, str]]:
    """Every (space, value, path) a side-data file declares, as the remap sees it."""
    found: list[tuple[str, int, str]] = []

    def visit(node: object, path: tuple[str, ...] = ()) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == 'Prerequisite IDs' and isinstance(value, list) \
                        and isinstance(node.get('Prerequisite Types'), list):
                    # What each id *is* comes from the sibling types list.
                    types = node['Prerequisite Types']
                    for index, item in enumerate(value):
                        if not isinstance(item, int) or isinstance(item, bool):
                            continue
                        kind = types[index] if index < len(types) else None
                        elem_space = jsondata.PREREQUISITE_SPACES.get(str(kind))
                        if elem_space is not None:
                            found.append((elem_space, item,
                                          '.'.join(path + (key,)) + f'[{index}]'))
                    visit(value, path + (key,))
                    continue
                space = jsondata.space_for_key(node, path, key, key_refs)
                if space is not None:
                    if isinstance(value, list):
                        for index, item in enumerate(value):
                            if isinstance(item, int) and not isinstance(item, bool):
                                found.append((space, item,
                                              '.'.join(path + (key,)) + f'[{index}]'))
                    elif isinstance(value, int) and not isinstance(value, bool):
                        found.append((space, value, '.'.join(path + (key,))))
                visit(value, path + (key,))
        elif isinstance(node, list):
            for item in node:
                visit(item, path[:-1] + (path[-1] + '[]',) if path else ('[]',))

    visit(document)
    return found


def provenance_ownership(entries) -> tuple[dict, dict]:
    """The placement's own ownership decision, keyed by destination slot.

    Both the map-object check and Gate F consume this: `raw` means the
    placement wrote a record from the mod at that `(civ, slot)`, `target` means
    the game's own record stayed, `empty` means provenance expects no record.
    Nothing here re-derives ownership from names, ids or byte equality - a
    record can be byte-identical to the game's and still be the mod's (I-13,
    I-14). Returns `(owner, source_id_of)`.
    """
    owner: dict[tuple[int, int], str] = {}
    source_id_of: dict[tuple[int, int], int | None] = {}
    for entry in entries or []:
        slot = entry['destination_unit_id']
        empty = set(entry.get('empty_civs', []))
        present = {civ for civ in range(entry['records'] + len(empty))
                   if civ not in empty}
        if entry['default_owner'] == 'raw':
            for civ in present - set(entry.get('target_owned_civs', [])):
                owner[(civ, slot)] = 'raw'
            for civ in entry.get('target_owned_civs', []):
                owner[(civ, slot)] = 'target'
        else:
            for civ in entry.get('raw_owned_civs', []):
                owner[(civ, slot)] = 'raw'
            for civ in present - set(entry.get('raw_owned_civs', [])):
                owner[(civ, slot)] = 'target'
        for civ in empty:
            owner[(civ, slot)] = 'empty'
        for civ in present:
            source_id_of[(civ, slot)] = entry['source_unit_id']
    return owner, source_id_of


def differing_fields(left, right, prefix: str = '') -> list[str]:
    """The field paths that differ between two records, deepest name last."""
    if dataclasses.is_dataclass(left) and dataclasses.is_dataclass(right):
        out: list[str] = []
        for spec in dataclasses.fields(left):
            one, two = getattr(left, spec.name), getattr(right, spec.name)
            if one == two:
                continue
            out.extend(differing_fields(one, two, f'{prefix}{spec.name}.'))
        return out
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)) \
            and len(left) == len(right):
        out = []
        for index, (one, two) in enumerate(zip(left, right)):
            if one == two:
                continue
            out.extend(differing_fields(one, two, f'{prefix}{index}.'))
        return out
    return [prefix.rstrip('.') or 'record']


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mod', nargs='?', default=str(DEFAULT_MOD))
    parser.add_argument('--companion', default=None)
    parser.add_argument('--based-on', default=str(DEFAULT_BASE))
    parser.add_argument('--target', default=str(triage.GAME_DAT_DIR))
    parser.add_argument('--json', default=str(ROOT / 'data/out/validation.json'))
    parser.add_argument('--source', default=None,
                        help='the mod the build was uplifted from, so the '
                             'checks that need to know what it showed (civ '
                             'display text, files that went missing) can run')
    args = parser.parse_args()

    gate = Gate()
    mod_dir = data_dir_of(Path(args.mod))
    mod_root = mod_root_of(mod_dir)
    target_dir = data_dir_of(Path(args.target))
    base_dir = data_dir_of(Path(args.based_on)) if args.based_on else None
    source_dir = data_dir_of(Path(args.source)) if args.source else None
    source_root = mod_root_of(source_dir) if source_dir else None
    print(f'mod      : {mod_dir}')
    print(f'target   : {target_dir}')
    print(f'base     : {base_dir}')
    print(f'source   : {source_dir or "(not given)"}')
    print()

    built = Dataset.load(mod_dir)
    target = Dataset.load(target_dir)
    base = Dataset.load(base_dir) if base_dir else None

    mod_strings = jsondata.load_strings(
        mod_root / jsondata.STRINGS_DIR / jsondata.MODDED_STRINGS)
    game_strings = jsondata.load_strings(jsondata.base_strings_path(target_dir))
    base_strings = (jsondata.load_strings(
        jsondata.base_strings_path(base_dir)) if base_dir else {})
    civs_file = mod_dir / 'civilizations.json'
    built_civs = civ_list(mod_dir)
    game_civs = civ_list(target_dir)
    line_up = None
    if civs_file.is_file():
        line_up, _ = jsondata.load_json(civs_file)

    # --- the DAT ------------------------------------------------------
    report = verify.verify_dat(built.dat)
    gate.check('dat/verify', 'PASS' if report.ok else 'FAIL',
               f'{report.refs_checked} references, '
               f'{sum(report.out_of_range.values())} out of range in '
               f'{len(report.out_of_range)} fields, '
               f'{len(report.self_index)} spaces with stale self-index, '
               f'{len(report.unit_type_mismatches)} cross-civ unit type mismatch(es)')
    for (space, where), count in report.out_of_range.most_common(5):
        gate.check('dat/verify/field', 'NOTE', f'{space}.{where} x{count}')

    gate.check('dat/unit-types',
               'PASS' if not report.unit_type_mismatches else 'FAIL',
               f'{len(report.unit_type_mismatches)} unit slot(s) where '
               f'civilizations disagree on Unit.type')
    for entry in report.unit_type_mismatches[:8]:
        parts = ', '.join(
            f'type={unit_type} ({info["example_name"]!r} x{info["count"]})'
            for unit_type, info in sorted(entry['types'].items()))
        gate.check('dat/unit-types/one', 'NOTE',
                   f'slot {entry["slot"]}: {parts}')

    gate.check('dat/negative-restrictions',
               'PASS' if not report.negative_restrictions else 'FAIL',
               f'{len(report.negative_restrictions)} non-Animated unit slot(s) '
               f'with terrain_restriction < 0')
    for entry in report.negative_restrictions[:8]:
        gate.check('dat/negative-restrictions/one', 'NOTE',
                   f'slot {entry["slot"]} ({entry["example_name"]!r}, '
                   f'type={entry["type"]}): tr={entry["terrain_restriction"]} '
                   f'x{entry["civ_count"]}')

    gate.check('dat/civ-effects', 'PASS' if not report.civ_effects else 'FAIL',
               f'{len(report.civ_effects)} civilizations whose tech tree or '
               f'team bonus is missing or degenerate')
    for entry in report.civ_effects[:6]:
        gate.check('dat/civ-effects/one', 'NOTE',
                   f'{entry["civ"]}: {entry["field"]}={entry["id"]} '
                   f'- {entry["problem"]}')

    counts = {name: spaces.get(name).length(built.dat) for name in spaces.SPACES}
    game_counts = {name: spaces.get(name).length(target.dat)
                   for name in spaces.SPACES}
    grew = ', '.join(f'{name} {counts[name]}/{game_counts[name]}'
                     for name in ('unit', 'tech', 'effect', 'graphic')
                     if counts[name])
    gate.check('dat/spaces', 'NOTE', f'build/target: {grew}')

    built_audit = refs.audit(built.dat)
    target_audit = refs.audit(target.dat)
    extra = {key: count for key, count in built_audit.items()
             if key not in target_audit}
    gate.check('dat/audit', 'NOTE' if extra else 'PASS',
               f'{len(built_audit)} int fields the remapper does not touch '
               f'({sum(built_audit.values())} occurrences); '
               f'{len(extra)} not in the game\'s own data')
    for (class_name, field), count in sorted(extra.items(),
                                             key=lambda item: -item[1])[:6]:
        gate.check('dat/audit/field', 'NOTE', f'{class_name}.{field} x{count}')

    # The DAT carries the format version it was written for; a build that
    # keeps an older one is read by whatever path the engine has for it.
    gate.check('dat/version',
               'PASS' if built.dat.version == target.dat.version else 'FAIL',
               f'build DAT {built.dat.version!r}, game DAT '
               f'{target.dat.version!r}')

    # A technology must not end the build scoped to *every* civilization
    # unless that is where it already was in the patch the build was lifted
    # onto. `civ = -1` in this field means "not civ-specific", i.e. everyone,
    # so writing it to retire a patch technology publishes it instead - and a
    # bonus technology carries no prerequisites, so the engine then hands it
    # to every player at match start. That is exactly how `C-Bonus, Razing
    # Bounty` (the Danes' razing bounty, which fills resource 291) reached
    # every civilization and, through the mod's own Town Center payout row
    # `(action_type 151, resource_out 3, resource_multiplier 291)`, produced
    # unbounded gold from the first second of a match
    # (`diag-gold-v31-razing-bounty`).
    if source_dir is None:
        # This check is the one that catches a patch bonus technology being
        # published to every civilization - the shape of the unbounded-gold
        # bug (`diag-gold-v31-razing-bounty`). It cannot run without the mod
        # the build came from, so a release that skips --source fails rather
        # than passing quietly.
        gate.check('dat/civ-scope', 'FAIL',
                   'cannot check: pass --source <mod> to compare every '
                   'technology\'s civilization scope with the mod it came from')
    else:
        source_dat = Dataset.load(source_dir).dat
        mine = {tech.name for tech in source_dat.techs if tech is not None}
        theirs = {tech.name: tech.civ for tech in target.dat.techs
                  if tech is not None}
        published = [(tech.name, theirs[tech.name])
                     for tech in built.dat.techs
                     if tech is not None and tech.civ == -1
                     and tech.name not in mine
                     and theirs.get(tech.name) not in (None, -1)]
        gate.check('dat/civ-scope', 'PASS' if not published else 'FAIL',
                   f'{len(published)} technologies scoped to every '
                   f'civilization that the patch scoped to one')
        for name, civ in published[:8]:
            gate.check('dat/civ-scope/one', 'NOTE',
                       f'{name!r} was the civilization at index {civ} in the '
                       f'patch and is now everybody\'s')

    # `civ` is not the only way a technology hands out content. The patch gates
    # regional units with "make avail" records that carry no research location
    # at all - the unit reaches a civilization because that civilization's tree
    # names the record's trigger - and most of them are scoped to *every*
    # civilization. Copied into a build whose line-up is the mod's, such a
    # record hands its unit to every mod civilization that never declared it,
    # which is how a Varangian Guard, a Mounted Crossbowman or a Champi scout
    # turned up in tech trees that have no node for them.
    leaking: list[tuple[str, str, int]] = []
    tree_units: set[int] = set()
    game_unit_mentions: dict[int, int] = {}
    game_tree_civs = 0
    for folder in (mod_dir, target_dir):
        layout = jsondata.detect_layout(folder)
        documents = []
        if layout.kind == 'per_civ':
            documents = [jsondata.load_json(path)[0] for path in layout.per_civ]
            if folder is target_dir:
                game_tree_civs = len(documents)
        elif layout.kind == 'monolithic':
            documents = [jsondata.load_json(layout.monolithic)[0]]
        for document in documents:
            seen = jsondata.unit_ids_named_by_tree(document)
            tree_units |= seen
            if folder is target_dir:
                for unit_id in seen:
                    game_unit_mentions[unit_id] = \
                        game_unit_mentions.get(unit_id, 0) + 1
    if source_dir is None:
        gate.check('dat/unit-scope', 'NOTE',
                   'cannot check: pass --source <mod> so only the records the '
                   'build inherited from the patch are examined')
    elif game_tree_civs:
        # Only the patch's own records: an enabler the mod ships is the mod's
        # decision, and several of them (a fire tower, a unique shipyard) name
        # content its civilizations declare in their own way rather than with a
        # tree node.
        source_dat = Dataset.load(source_dir).dat
        mod_techs = {tech.name for tech in source_dat.techs if tech is not None}
        for tech in built.dat.techs:
            if tech is None or tech.name in mod_techs:
                continue
            if not 0 <= tech.effect_id < len(built.dat.effects):
                continue
            if tech.civ != -1 and not 1 <= tech.civ < len(built.dat.civs):
                continue       # Gaia's or nobody's: no player receives it
            enabled = [command.a for command
                       in built.dat.effects[tech.effect_id].effect_commands
                       if command.type in (2, 12, 22, 32, 42)
                       and command.b == 1]
            if not enabled:
                continue
            if all(game_unit_mentions.get(unit_id, 0) < game_tree_civs
                   and unit_id not in tree_units for unit_id in enabled):
                leaking.append((tech.name, built.dat.effects[tech.effect_id].name,
                                enabled[0]))
        gate.check('dat/unit-scope',
                   'PASS' if not leaking else 'FAIL',
                   f'{len(leaking)} patch technologies that only hand out '
                   f'units the patch gates per civilization and no tech tree '
                   f'in this build names')
        for name, effect, unit_id in leaking[:8]:
            holder = (built.dat.civs[0].units[unit_id].name
                      if 0 <= unit_id < len(built.dat.civs[0].units)
                      and built.dat.civs[0].units[unit_id] is not None
                      else f'<{unit_id}>')
            gate.check('dat/unit-scope/one', 'NOTE',
                       f'{name!r} runs {effect!r}, enabling {holder!r}, which '
                       f'no civilization in this build declares')

    # A retired technology has to be inert, not merely out of the way. Parking
    # `civ` on 0 does not stop the engine running the effect the record carries:
    # `C-Bonus, Razing Bounty` parked that way went on adding its 250 of
    # resource 291 - which the mod's Town Center row pays out as gold - for
    # every player, and `Flemish Militia (make avail)` went on enabling its unit
    # for every civilization. The base data's own unreachable records carry an
    # empty effect; a patch record the build parks must do the same.
    if source_dir is None:
        gate.check('dat/retired-inert', 'NOTE',
                   'cannot check: pass --source <mod> so the records the build '
                   'inherited from the patch can be told from the mod\'s own')
    else:
        source_dat = Dataset.load(source_dir).dat
        mod_techs = {tech.name for tech in source_dat.techs if tech is not None}
        named_techs: set[int] = set()
        for folder in (mod_dir,):
            layout = jsondata.detect_layout(folder)
            documents = []
            if layout.kind == 'per_civ':
                documents = [jsondata.load_json(path)[0] for path in layout.per_civ]
            elif layout.kind == 'monolithic':
                documents = [jsondata.load_json(layout.monolithic)[0]]
            for document in documents:
                named_techs |= jsondata.tech_ids_named_by_tree(document)
        live = []
        for index, tech in enumerate(built.dat.techs):
            if tech is None or tech.name in mod_techs or tech.civ != 0:
                continue
            if index in named_techs:
                continue
            if any(location.location_id > 0 for location in tech.research_locations):
                continue
            effect = (built.dat.effects[tech.effect_id]
                      if 0 <= tech.effect_id < len(built.dat.effects) else None)
            if effect is not None and effect.effect_commands:
                live.append((tech, effect))
        gate.check('dat/retired-inert', 'PASS' if not live else 'FAIL',
                   f'{len(live)} technologies parked on an unplayable '
                   f'civilization that still carry an effect')
        for tech, effect in live[:8]:
            gate.check('dat/retired-inert/one', 'NOTE',
                       f'{tech.name!r} is parked at civ=0 with no research '
                       f'location but still runs {effect.name!r} '
                       f'({len(effect.effect_commands)} commands)')

    # The objects a patch scatters over a map are placed *by number*: the
    # scripts under `resources/_common/drs/gamedata_x2` say `#const SHEEP 594`,
    # `#const BOAR 48`, `#const BERRY_BUSH 59`. A record inherited from an older
    # patch that the mod never touched is therefore stale data sitting on an id
    # the current generator addresses - and a stale record is one the generator
    # may refuse to place, reported from the game as random maps with no
    # herdables, no forage bushes and no boars while campaigns were fine. Such a
    # record must be the patch's.
    object_ids = map_object_ids(target_dir)
    # A replica built to reproduce a historical artifact switches the RaW
    # terrain migration off. That is legitimate for an experiment and never for
    # a release, so the release gate rejects it and names the artifact state
    # rather than letting a replica pass as a candidate.
    replica_report = mod_root / '..' / (mod_root.name + '.reports') \
        / 'uplift-report.json'
    replica_mode = None
    if replica_report.is_file():
        replica_mode = json.loads(
            replica_report.read_text(encoding='utf-8')).get(
                'terrain_migration', 'enabled')
    if replica_mode == 'disabled_for_historical_replica':
        gate.check('dat/terrain-migration', 'FAIL',
                   'this artifact is a provenance-bearing replica of a '
                   'historical build (terrain migration disabled); it is a '
                   'diagnostic, not a release candidate')
    elif replica_mode is not None:
        gate.check('dat/terrain-migration', 'PASS',
                   f'terrain migration {replica_mode}')
    ownership_mode = None
    if replica_report.is_file():
        ownership_mode = json.loads(
            replica_report.read_text(encoding='utf-8')).get(
                'restriction_ownership', 'placement-provenance')
    if ownership_mode == 'historical-equality-reproduction':
        gate.check('dat/restriction-ownership', 'FAIL',
                   'this artifact reproduces the historical equality-based '
                   'ownership decision, which violates I-14; it exists only to '
                   'rebuild a historical artifact and is not a release '
                   'candidate')
    elif ownership_mode is not None:
        gate.check('dat/restriction-ownership', 'PASS',
                   f'restriction ownership {ownership_mode}')
    # Read once: both the map-object check below and Gate F consume the
    # placement's own provenance, never a reconstruction of it (I-13).
    ownership_entries = None
    if replica_report.is_file():
        ownership_entries = json.loads(
            replica_report.read_text(encoding='utf-8')).get('unit_ownership')
    owner_map, _source_id_of = provenance_ownership(ownership_entries)
    if not object_ids:
        gate.check('dat/map-objects', 'NOTE',
                   'cannot check: no random-map scripts found beside the '
                   'target data, so the ids the maps place are unknown')
    else:
        # Compared *by id*: the patch's ids are what its maps address, several
        # of its records share a name (`HORSW`, `GOAT`), and the build keeps
        # every id the patch introduced. What makes a record stale is that the
        # build *inherited* it from an older patch and the mod never touched it,
        # so ownership comes from the placement's provenance (I-13) rather than
        # from whole-record inequality against the game's. A record the mod owns
        # may legitimately differ - the one deliberate non-reference difference
        # is the restriction migration - and calling that "stale" would fail a
        # build for doing what its manifest says (measured: `FPIN`, `FBAO`,
        # `FACA`, all byte-equal to the game's record and RaW-owned).
        stale, migrated, mod_owned = [], [], []
        for civ_index, civ in enumerate(built.dat.civs):
            theirs_civ = (target.dat.civs[civ_index].units
                          if civ_index < len(target.dat.civs) else [])
            for slot, unit in enumerate(civ.units):
                if unit is None or slot not in object_ids:
                    continue
                current = theirs_civ[slot] if slot < len(theirs_civ) else None
                if current is None \
                        or identity.unit_key(current) != identity.unit_key(unit):
                    continue
                if unit == current:
                    continue
                fields = set(differing_fields(unit, current))
                if owner_map.get((civ_index, slot)) == 'raw':
                    # The mod owns this record, so the patch's record is not
                    # authoritative for it and a difference is not staleness.
                    # The one difference that needs no explanation is the
                    # restriction migration; anything else is the mod's own
                    # content, reported rather than judged here.
                    mod_owned.append((unit.name, sorted(fields)))
                    if fields <= {'terrain_restriction'}:
                        migrated.append(unit.name)
                    continue
                stale.append(unit.name)
        gate.check('dat/map-objects', 'PASS' if not stale else 'FAIL',
                   f'{len(object_ids)} ids the random-map scripts place; '
                   f'{len(stale)} inherited record(s) are not the current '
                   f'patch\'s; {len(mod_owned)} record(s) there are the mod\'s '
                   f'own (provenance says raw, so the patch\'s record is not '
                   f'authoritative), {len(migrated)} of them differing only in '
                   f'their translated restriction row')
        for name in sorted(set(stale))[:8]:
            gate.check('dat/map-objects/one', 'NOTE',
                       f'{name!r} is not the current patch\'s record, and the '
                       f'map scripts place it by id')
        if mod_owned:
            gate.check('dat/map-objects/raw', 'NOTE',
                       f'{len(mod_owned)} record(s) at map-object ids are the '
                       f'mod\'s own; the patch\'s record is not authoritative '
                       f'for them. Examples: '
                       + ', '.join(sorted({f'{name} ({len(fields)} field(s))'
                                           for name, fields in mod_owned})[:6]))

        # Guard against non-map-object false positives (buildings, projectiles,
        # or civ-specific architecture units) entering either `object_ids` or
        # `map_object_adoption` in the build report. Regression class: RMS
        # terrain constant `#const FOREST_OAK_BUSH 20` matched unit 20
        # (`Barracks Age4`), grafting vanilla civ `i`'s barracks graphics onto
        # RaW civ `i` across 31 playable civilizations.
        target_unit_tables = [civ.units for civ in target.dat.civs]
        unsafe_adopted: list[str] = []
        adopted_slots = {
            entry['destination_unit_id']
            for entry in (ownership_entries or ())
            if entry.get('final_owner_reason') == 'map_object_adoption'
        }
        gaia_units = built.dat.civs[0].units if built.dat.civs else []
        for slot in sorted(set(object_ids) | adopted_slots):
            unit = gaia_units[slot] if 0 <= slot < len(gaia_units) else None
            if unit is None:
                continue
            reasons = []
            if getattr(unit, 'type', None) in NON_MAP_OBJECT_UNIT_TYPES:
                reasons.append(f'type={unit.type}')
            if _target_has_civ_specific_graphics(target_unit_tables, slot):
                reasons.append('civ-specific target graphics')
            if slot == 0:
                reasons.append('sentinel slot 0')
            if reasons:
                source_tag = ('adopted' if slot in adopted_slots
                              else 'in object_ids')
                unsafe_adopted.append(
                    f'unit {slot} {unit.name!r} ({source_tag}: '
                    + ', '.join(reasons) + ')'
                )
        gate.check(
            'dat/map-objects/safety',
            'PASS' if not unsafe_adopted else 'FAIL',
            '0 buildings/projectiles/civ-specific units in map-object adoption'
            if not unsafe_adopted else
            f'{len(unsafe_adopted)} non-map-object unit(s) reached map-object '
            f'adoption: ' + '; '.join(unsafe_adopted[:6]),
        )

    # VER 8.4+ moved garrison arrow calculations from hardcoded unit-class logic
    # into `Type50.garrison_firepower`. Leaving pre-8.4 mod units at 0.0 causes
    # all Town Centers (and extra garrison arrows on Towers/Castles/Docks) to
    # stop firing when garrisoned.
    built_ver = parse_dat_version(getattr(built.dat, 'version', None))
    if built_ver is not None and built_ver >= (8, 4):
        target_gf_by_slot: dict[int, tuple[tuple, float]] = {}
        for civ in target.dat.civs:
            for slot, unit in enumerate(civ.units):
                if unit is None or slot in target_gf_by_slot:
                    continue
                t50 = getattr(unit, 'type_50', None)
                if t50 is None:
                    continue
                gf = float(getattr(t50, 'garrison_firepower', 0.0) or 0.0)
                if gf != 0.0:
                    target_gf_by_slot[slot] = (identity.unit_key(unit), gf)
        core_classes = frozenset({0, 4, 23, 36, 44})
        zero_gf_slots: dict[int, str] = {}
        for civ in built.dat.civs[1:]:
            for slot, unit in enumerate(civ.units):
                if unit is None or slot in zero_gf_slots:
                    continue
                t50 = getattr(unit, 'type_50', None)
                if t50 is None:
                    continue
                gf = float(getattr(t50, 'garrison_firepower', 0.0) or 0.0)
                if gf != 0.0:
                    continue
                target_info = target_gf_by_slot.get(slot)
                if target_info is not None \
                        and target_info[0] == identity.unit_key(unit):
                    zero_gf_slots[slot] = (
                        f'unit {slot} {unit.name!r} (target={target_info[1]})'
                    )
                elif getattr(unit, 'type', None) == 70 \
                        and getattr(unit, 'class_', -1) in core_classes:
                    zero_gf_slots[slot] = (
                        f'unit {slot} {unit.name!r} (class={unit.class_})'
                    )
        gate.check(
            'dat/garrison-firepower',
            'PASS' if not zero_gf_slots else 'FAIL',
            '0 garrison-firing units left at garrison_firepower=0.0'
            if not zero_gf_slots else
            f'{len(zero_gf_slots)} unit slot(s) have garrison_firepower=0.0 '
            f'on VER >= 8.4 (Town Centers/Towers/Castles will not fire '
            f'garrison arrows): '
            + ', '.join(zero_gf_slots[s] for s in sorted(zero_gf_slots)[:6]),
        )

        # VER 8.x moved transform parameters for action_type=125 (Unpack &
        # Attack) and 132/136 (Pickup/Drop Relic) out of hardcoded engine logic
        # into the Task rows. Leaving pre-8.4 placeholders (`unit_id=-1` /
        # `work_value_1=0.0`) breaks packed siege unpacking and relic transform
        # semantics on modern AoE2:DE.
        target_relic_tasks: dict[int, tuple[tuple, dict[tuple[int, int], float]]] = {}
        for civ in target.dat.civs:
            for slot, unit in enumerate(civ.units):
                if unit is None or slot in target_relic_tasks:
                    continue
                bird = getattr(unit, 'bird', None)
                if bird is None or not bird.tasks:
                    continue
                spec = {
                    (t.action_type, t.unit_id): float(t.work_value_1)
                    for t in bird.tasks
                    if t.action_type in (132, 136) and float(t.work_value_1) > 0.0
                }
                if spec:
                    target_relic_tasks[slot] = (identity.unit_key(unit), spec)
        stale_transform_slots: dict[int, str] = {}
        for civ in built.dat.civs[1:]:
            for slot, unit in enumerate(civ.units):
                if unit is None or slot in stale_transform_slots:
                    continue
                bird = getattr(unit, 'bird', None)
                if bird is None or not bird.tasks:
                    continue
                building = getattr(unit, 'building', None)
                tf = getattr(building, 'transform_unit', -1) if building is not None else -1
                for t in bird.tasks:
                    if t.action_type == 125 and tf >= 0:
                        if t.unit_id < 0 or float(t.work_value_1) <= 0.0:
                            stale_transform_slots[slot] = (
                                f'unit {slot} {unit.name!r} (act=125 '
                                f'unit_id={t.unit_id} wv1={t.work_value_1} tf={tf})'
                            )
                            break
                    elif t.action_type in (132, 136) and float(t.work_value_1) == 0.0:
                        target_relic = target_relic_tasks.get(slot)
                        if (target_relic is not None
                                and target_relic[0] == identity.unit_key(unit)
                                and (t.action_type, t.unit_id) in target_relic[1]):
                            stale_transform_slots[slot] = (
                                f'unit {slot} {unit.name!r} (act={t.action_type} '
                                f'wv1=0.0 target={target_relic[1][(t.action_type, t.unit_id)]})'
                            )
                            break
        gate.check(
            'dat/transform-tasks',
            'PASS' if not stale_transform_slots else 'FAIL',
            '0 packed-siege/relic transform tasks left at pre-8.4 placeholders'
            if not stale_transform_slots else
            f'{len(stale_transform_slots)} unit slot(s) have stale VER < 8.4 '
            f'transform task placeholders: '
            + ', '.join(stale_transform_slots[s]
                        for s in sorted(stale_transform_slots)[:6]),
        )

    # Gate F does not close because inherited records now take current-game
    # records: every unit that keeps a mod-authored record still names its
    # terrain restriction by the *mod's* row numbering, and that number has to
    # be resolved against the destination table by behaviour. The manifests are
    # produced by `tools/classify_ownership.py` (which units keep a mod record)
    # and `tools/translate_restrictions.py` (what each row resolves to). A
    # solution that leaves a row "unresolved", or carries the same number
    # forward without the comparison having been made, fails here.
    ownership_path = ROOT / 'data' / 'out' / 'ownership-manifest.json'
    translation_path = ROOT / 'data' / 'out' / 'restriction-translation.json'
    if not translation_path.is_file() or not ownership_path.is_file():
        gate.check('dat/restriction-translation', 'FAIL',
                   'cannot check: run tools/classify_ownership.py and '
                   'tools/translate_restrictions.py first (a unit that keeps a '
                   'mod record must not carry its restriction row number '
                   'forward uncompared)')
    else:
        translation = json.loads(translation_path.read_text(encoding='utf-8'))
        ownership = json.loads(ownership_path.read_text(encoding='utf-8'))
        # Every position of a generated row has to say where its value came
        # from, and every duplicate terrain identity has to be classified -
        # either resolved with evidence or declared as coverage the comparison
        # did not reach.
        unacknowledged = []
        unclassified = [group for group
                        in translation.get('ambiguous_terrain_identities', [])
                        if group.get('status') not in ('resolved', 'unresolved')]
        source_gaps = []
        for entry in translation['restrictions']:
            for item in entry.get('source_coverage', {}).get('entries', []):
                if not item.get('policy'):
                    source_gaps.append(
                        f'source row {entry["source_restriction"]} position '
                        f'{item.get("position")}: no policy')
                elif item['policy'] not in ('mapped_to_target',
                                            'demonstrably_irrelevant',
                                            'accepted_divergence',
                                            'raw_owned_carried'):
                    source_gaps.append(
                        f'source row {entry["source_restriction"]} position '
                        f'{item.get("position")}: policy {item["policy"]!r}')
                elif item['policy'] == 'accepted_divergence' \
                        and not item.get('justification'):
                    source_gaps.append(
                        f'source row {entry["source_restriction"]} position '
                        f'{item.get("position")} '
                        f'({item.get("terrain")!r}): accepted divergence '
                        f'without a justification')
            if entry['resolution'] != 'translated':
                continue
            policy = entry['translation']['per_terrain_policy']
            if policy['positions'] != len(policy['entries']):
                unacknowledged.append(
                    f'source row {entry["source_restriction"]}: '
                    f'{policy["positions"]} positions but '
                    f'{len(policy["entries"])} policies')
            for item in policy['entries']:
                if not item.get('policy'):
                    unacknowledged.append(
                        f'source row {entry["source_restriction"]} position '
                        f'{item.get("position")}: no policy')
                elif item['policy'] == 'accepted_divergence' \
                        and not item.get('justification'):
                    unacknowledged.append(
                        f'source row {entry["source_restriction"]} position '
                        f'{item.get("position")}: accepted divergence without '
                        f'a justification')
        resolved = {entry['source_restriction']: entry
                    for entry in translation['restrictions']}
        # Rows the manifest can generate are appended to the restriction table
        # in manifest order; a candidate that generated them has them past the
        # target's own rows.
        generated_rows: dict[int, int] = {}
        next_row = len(target.dat.terrain_restrictions)
        for row in sorted(resolved):
            if resolved[row]['resolution'] == 'translated':
                generated_rows[row] = next_row
                next_row += 1
        # Provenance, not the candidate's current value: what row did this
        # record come from in the mod, and what does the manifest say that row
        # resolves to? Deriving the expectation from the candidate's own
        # restriction destroys the evidence once a migration has succeeded.
        source_units: dict[tuple, object] = {}
        provenance = Dataset.load(source_dir) if source_dir else None
        for unit in (provenance.entries('unit') if provenance else []):
            if unit is not None:
                source_units.setdefault(identity.unit_key(unit), unit)
        unresolved = translation.get('unresolved') or []
        worklist = ownership['summary']['unit']['terrain_restriction_worklist']
        # Provenance only. Ownership is read from the candidate's own emitted
        # `unit_ownership` block (I-13/I-14): raw records follow the source row
        # through the manifest, target records are authoritative, empty slots
        # expect no record, and a record with no provenance entry is a hard
        # failure. No name, id or byte comparison decides ownership here.
        provenance_entries = ownership_entries
        owner, source_id_of = provenance_ownership(provenance_entries)
        # The four states below are mutually exclusive over the RaW-owned
        # records that are subject to restriction semantics, and each is an
        # enumerated set rather than arithmetic over other totals. Target-owned
        # and empty records are separate authority checks, so a target record
        # that happens to equal a manifest mapping can never be counted as
        # migration work.
        buckets: dict[str, set] = {'resolved_by_translation': set(),
                                   'no_change_required': set(),
                                   'outstanding_translation': set(),
                                   'not_applicable': set()}
        census: dict[int, dict] = {}
        wrong, uncompared, missing_provenance = [], [], []
        record_missing, record_spurious, target_mismatch = [], [], []
        kept_in_place = 0
        mixed_checked = 0
        mixed_slots = {
            entry['destination_unit_id']
            for entry in provenance_entries or []
            if entry.get('target_owned_civs') or entry.get('raw_owned_civs')
        }
        # A provenance entry has to describe a whole civilization range, or its
        # exception lists cannot be read at all: that invariant is what makes
        # `default_owner` plus the smaller list mean anything.
        civ_count = len(built.dat.civs)
        provenance_shape = [
            f'slot {entry["destination_unit_id"]}: records '
            f'{entry["records"]} + empty {len(entry.get("empty_civs", []))} '
            f'!= {civ_count} civilizations'
            for entry in provenance_entries or []
            if entry['records'] + len(entry.get('empty_civs', [])) != civ_count]
        for civ_index, civ in enumerate(built.dat.civs):
            for index, unit in enumerate(civ.units):
                if unit is None:
                    # A slot the placement filled in no civilization gets no
                    # provenance entry at all - that is an ordinary empty slot,
                    # not a record that went missing. Only a `raw` or `target`
                    # position promises a physical record.
                    if owner.get((civ_index, index)) not in ('raw', 'target'):
                        continue
                    record_missing.append((civ_index, index))
                    continue
                kind = owner.get((civ_index, index))
                if kind is None:
                    missing_provenance.append((civ_index, index, unit.name))
                    continue
                if kind == 'empty':
                    record_spurious.append((civ_index, index, unit.name))
                    continue
                source_row = None
                entry = None
                if kind == 'raw':
                    # The placement's own source id, never an identity lookup:
                    # names and types are many-to-one after an uplift (I-13).
                    old_id = source_id_of.get((civ_index, index))
                    if old_id is None:
                        # The placement kept this record at its own index, so
                        # the source slot is the destination slot. Recorded as
                        # its own category rather than left as "no provenance".
                        old_id = index
                        kept_in_place += 1
                    # Per civilization, always: a canonical (civ 0) copy hides
                    # per-civ differences in the source record.
                    source_unit = None
                    if provenance is not None \
                            and civ_index < len(provenance.dat.civs) \
                            and 0 <= old_id < len(
                                provenance.dat.civs[civ_index].units):
                        source_unit = provenance.dat.civs[civ_index].units[old_id]
                    source_row = (getattr(source_unit, 'terrain_restriction', None)
                                  if source_unit is not None else None)
                    if source_row == -1:
                        if getattr(unit, 'type', None) in \
                                verify.NEGATIVE_RESTRICTION_ALLOWED_TYPES:
                            # Vanilla DE only allows terrain_restriction = -1
                            # on Animated trail sprites (type=20).
                            buckets['not_applicable'].add((civ_index, index))
                            continue
                        # Non-Animated units (e.g. type=80 dummy buildings)
                        # crash AoE2:DE at AoE2DE_s+0x14eb06c when tr=-1; the
                        # uplift normalises them to row 0 (All).
                        if unit.terrain_restriction == 0:
                            buckets['resolved_by_translation'].add(
                                (civ_index, index))
                            continue
                        buckets['outstanding_translation'].add(
                            (civ_index, index))
                        wrong.append((unit.name, unit.terrain_restriction,
                                      'source row -1 on non-Animated unit '
                                      'must be normalised to 0 (All)'))
                        continue
                    entry = resolved.get(source_row)
                    if entry is None or entry['resolution'] == 'unresolved':
                        uncompared.append({'unit': unit.name,
                                           'source_row': source_row})
                        continue
                    row = census.setdefault(source_row, {
                        'source_row': source_row, 'semantic_identities': set(),
                        'records': 0, 'resolved': 0, 'outstanding': 0,
                        'translated': 0, 'unchanged': 0,
                        'raw_owned': 0, 'target_owned': 0, 'expected': None})
                    row['records'] += 1
                    row['semantic_identities'].add(identity.unit_key(unit))
                    row['raw_owned'] += 1
                    expected = (entry['destination_restriction']
                                if entry['resolution']
                                == 'equivalent_destination'
                                else generated_rows.get(source_row))
                    row['expected'] = expected
                    if unit.terrain_restriction == expected:
                        row['resolved'] += 1
                        if source_row == expected:
                            row['unchanged'] += 1
                            buckets['no_change_required'].add(
                                (civ_index, index))
                        else:
                            row['translated'] += 1
                            buckets['resolved_by_translation'].add(
                                (civ_index, index))
                        continue
                    buckets['outstanding_translation'].add((civ_index, index))
                    row['outstanding'] += 1
                    wrong.append((unit.name, unit.terrain_restriction,
                                  f'source row {source_row} resolves to '
                                  f'{expected}'))
                    continue
                # target-owned: the game's own record is authoritative.
                theirs = (target.dat.civs[civ_index].units[index]
                          if civ_index < len(target.dat.civs)
                          and index < len(target.dat.civs[civ_index].units)
                          else None)
                if theirs is None:
                    target_mismatch.append(
                        (unit.name, 'provenance calls this target-owned but '
                                    'the target has no record here'))
                    continue
                if unit.terrain_restriction != theirs.terrain_restriction:
                    target_mismatch.append(
                        (unit.name, f'target-owned record no longer agrees '
                                    f'with the game\'s '
                                    f'({theirs.terrain_restriction})'))
                if index in mixed_slots:
                    mixed_checked += 1
        wrong = wrong + [
            (f'<empty slot {index}>', None,
             'no physical record where provenance expects one')
            for _civ, index in record_missing] + [
            (name, None, 'record present in a slot provenance calls empty')
            for _civ, _index, name in record_spurious] + [
            (name, None, why) for name, why in target_mismatch]
        bucket_counts = {name: len(members) for name, members in buckets.items()}
        gate.check('dat/restriction-translation',
                   'FAIL' if (unresolved or wrong or uncompared
                              or missing_provenance or unclassified
                              or unacknowledged or source_gaps
                              or provenance_shape) else 'PASS',
                   f'ownership from provenance over {len(owner)} (civ, slot) '
                   f'positions; RaW-owned records subject to restriction '
                   f'semantics: {bucket_counts["resolved_by_translation"]} resolved '
                   f'by translation, {bucket_counts["no_change_required"]} needing no '
                   f'change, {bucket_counts["outstanding_translation"]} outstanding, '
                   f'{bucket_counts["not_applicable"]} not applicable (source row -1); '
                   f'{kept_in_place} kept at their source slot by the '
                   f'placement; separate authority checks: '
                   f'{len(missing_provenance)} with MISSING PROVENANCE, '
                   f'{len(record_missing)} provenance position(s) with no '
                   f'record, {len(record_spurious)} record(s) in a slot '
                   f'provenance calls empty, {len(target_mismatch)} target-owned '
                   f'record(s) not agreeing with the game, '
                   f'{len(uncompared)} with no manifest entry, '
                   f'{len(unresolved)} rows unresolved, '
                   f'{len(unclassified)} duplicate terrain identities '
                   f'unclassified, {len(unacknowledged)} generated-row '
                   f'positions without a policy, {len(source_gaps)} '
                   f'source-coverage positions not accounted for, '
                   f'{len(provenance_shape)} provenance entries whose '
                   f'civilization range does not add up; '
                   f'{mixed_checked} mixed-slot branch(es) verified')
        for civ_index, index, name in missing_provenance[:6]:
            gate.check('dat/restriction-translation/no-provenance', 'NOTE',
                       f'civ {civ_index} slot {index} {name!r} has a physical '
                       f'record but no provenance entry')
        for gap in source_gaps[:6]:
            gate.check('dat/restriction-translation/source', 'NOTE', gap)
        for entry in provenance_shape[:6]:
            gate.check('dat/restriction-translation/shape', 'NOTE',
                       f'provenance entry does not span the civilizations: '
                       f'{entry}')
        for civ_index, index in record_missing[:6]:
            gate.check('dat/restriction-translation/missing-record', 'NOTE',
                       f'civ {civ_index} slot {index}: provenance says the '
                       f'placement put a record here, the built table has none')
        for civ_index, index, name in record_spurious[:6]:
            gate.check('dat/restriction-translation/spurious-record', 'NOTE',
                       f'civ {civ_index} slot {index} {name!r}: provenance '
                       f'calls the slot empty, the built table has a record')
        for name, why in target_mismatch[:6]:
            gate.check('dat/restriction-translation/target', 'NOTE',
                       f'{name!r}: {why}')
        for source_row in sorted(census):
            row = census[source_row]
            gate.check(
                'dat/restriction-translation/row', 'NOTE',
                f'source row {source_row}: {len(row["semantic_identities"])} '
                f'semantic identit(ies), {row["records"]} physical record(s) '
                f'-> {row["translated"]} resolved by translation, '
                f'{row["unchanged"]} needing no change, '
                f'{row["outstanding"]} outstanding (destination '
                f'{row["expected"]}); '
                f'ownership: {row["raw_owned"]} RaW record(s), target-owned '
                f'records on this row are authoritative and not counted')
        for name, row, why in wrong[:8]:
            gate.check('dat/restriction-translation/one', 'NOTE',
                       f'{name!r} names restriction row {row}: {why}')

        # 3a: the carried RaW terrains have to have behaviour in *every* row.
        # The reader sizes each row from one global count taken from the header
        # and the writer emits it from row 0, so a partial widening corrupts the
        # file; the shape is checked before any value is.
        carried = translation.get('raw_owned_carried')
        if carried:
            width = len(target.dat.terrain_restrictions[0]
                        .passable_buildable_dmg_multiplier)
            extra = len(carried['terrains'])
            source_row_of = {
                entry['destination_restriction']: entry['source_restriction']
                for entry in translation['restrictions']
                if entry['resolution'] == 'equivalent_destination'}
            source_row_of.update({row: source_row
                                  for source_row, row in generated_rows.items()})
            source_dat = Dataset.load(source_dir).dat if source_dir else None
            coverage: list[str] = []
            lengths = {len(item.passable_buildable_dmg_multiplier)
                       for item in built.dat.terrain_restrictions}
            graphics = {len(item.terrain_pass_graphics)
                        for item in built.dat.terrain_restrictions}
            if lengths != {width + extra}:
                coverage.append(f'restriction vectors are {sorted(lengths)} '
                                f'long, not {width + extra}: every row must be '
                                f'widened together')
            if graphics != {width + extra}:
                coverage.append(f'pass-graphic lists are {sorted(graphics)} '
                                f'long, not {width + extra}')
            if len(built.dat.terrain_restrictions) \
                    != len(target.dat.terrain_restrictions) \
                    + len(generated_rows):
                coverage.append('the restriction row count changed')
            if len(built.dat.float_ptr_terrain_tables) \
                    != len(built.dat.terrain_restrictions) \
                    or len(built.dat.terrain_pass_graphic_pointers) \
                    != len(built.dat.terrain_restrictions):
                coverage.append('the pointer runs no longer match the row count')
            if built.dat.terrain_block.terrains_used_2 != width + extra:
                coverage.append(
                    f'terrain_block.terrains_used_2 is '
                    f'{built.dat.terrain_block.terrains_used_2}, not '
                    f'{width + extra} (must match terrains_used_1)'
                )
            for index, item in enumerate(built.dat.terrain_restrictions):
                if lengths != {width + extra} or graphics != {width + extra}:
                    # The shape is already reported; indexing past a row that
                    # was never widened would only crash the gate, and a crash
                    # is not a verdict.
                    break
                if index < len(target.dat.terrain_restrictions) \
                        and item.passable_buildable_dmg_multiplier[:width] \
                        != target.dat.terrain_restrictions[index] \
                        .passable_buildable_dmg_multiplier:
                    coverage.append(f'row {index}: positions 0-{width - 1} were '
                                    f'not left alone')
                source_row = source_row_of.get(index)
                for terrain in carried['terrains']:
                    offset = terrain['destination_position'] - width
                    policy = terrain['patch_only_rows']
                    if source_dat is not None and source_row is not None:
                        origin = source_dat.terrain_restrictions[source_row]
                        want = origin.passable_buildable_dmg_multiplier[
                            terrain['source_position']]
                        want_graphic = origin.terrain_pass_graphics[
                            terrain['source_position']]
                        want_graphic = (want_graphic.exit_tile_sprite_id,
                                        want_graphic.enter_tile_sprite_id,
                                        want_graphic.walk_tile_sprite_id,
                                        want_graphic.walk_sprite_rate)
                    else:
                        column = (policy['proxy_column']
                                  if policy['policy'] == 'behavioral_proxy'
                                  else policy['multiplier_policy']
                                  ['proxy_column'])
                        want = item.passable_buildable_dmg_multiplier[column]
                        if policy['policy'] == 'behavioral_proxy':
                            source = item.terrain_pass_graphics[column]
                            want_graphic = (
                                source.exit_tile_sprite_id,
                                source.enter_tile_sprite_id,
                                source.walk_tile_sprite_id,
                                source.walk_sprite_rate)
                        else:
                            want_graphic = tuple(
                                policy['pass_graphic_policy']['value'])
                    have = item.passable_buildable_dmg_multiplier[
                        width + offset]
                    have_graphic = item.terrain_pass_graphics[width + offset]
                    if abs(have - want) > 1e-6:
                        coverage.append(
                            f'row {index} position '
                            f'{terrain["destination_position"]}: multiplier '
                            f'{have} != {want}')
                    if (have_graphic.exit_tile_sprite_id,
                        have_graphic.enter_tile_sprite_id,
                        have_graphic.walk_tile_sprite_id,
                        have_graphic.walk_sprite_rate) != want_graphic:
                        coverage.append(
                            f'row {index} position '
                            f'{terrain["destination_position"]}: pass graphic '
                            f'does not match the recorded policy')
            gate.check('dat/restriction-coverage',
                       'FAIL' if coverage else 'PASS',
                       f'{len(carried["terrains"])} carried RaW terrain(s); '
                       f'{len(built.dat.terrain_restrictions)} row(s) at '
                       f'{width + extra} positions; '
                       f'{len(source_row_of)} source-backed row(s); '
                       f'{len(coverage)} problem(s)')
            for item in coverage[:8]:
                gate.check('dat/restriction-coverage/one', 'NOTE', item)
            for terrain in carried['terrains']:
                policy = terrain['patch_only_rows']
                gate.check(
                    'dat/restriction-coverage/evidence', 'NOTE',
                    f'RaW terrain {terrain["source_position"]} '
                    f'{terrain["source_terrain"]!r} -> destination '
                    f'{terrain["destination_position"]}: patch-only policy '
                    f'{policy["policy"]}'
                    + (f', proxy column {policy["proxy_column"]}'
                       if policy['policy'] == 'behavioral_proxy'
                       else f', multiplier proxy column '
                            f'{policy["multiplier_policy"]["proxy_column"]} '
                            f'({policy["multiplier_policy"]["evidence"]}), '
                            f'pass graphic '
                            f'{policy["pass_graphic_policy"]["policy"]}')
                    + (', RUNTIME VALIDATION REQUIRED'
                       if policy['runtime_sensitive'] else ''))

    # Pointing at nothing: an animation that names a sprite file no mod and not
    # the game ships draws nothing, so a unit that alternates into it seems to
    # vanish at random - Rome at War's sheep wired its second idle
    # (`Sheep (IdleB)`, `a_herd_sheep_idleB_x1`) into `standing_graphic`, and
    # nobody ships that sprite. The uplift blanks such slots; this is the check
    # that would have caught it before release.
    art_roots: list[Path] = []
    if len(target_dir.parents) >= 3:
        art_roots.append(target_dir.parents[2])
    for mods_folder in (MODS, MODS.parent / 'subscribed'):
        if mods_folder.is_dir():
            art_roots.extend(sorted(path for path in mods_folder.iterdir()
                                    if path.is_dir()))
    # The patch's own art is its own business: the engine resolves its graphics
    # by name, so `n_tree_oak_b_x1` is drawn although no folder ships a file
    # under that name, and the target's `Hulk` says `W`. A graphic the target
    # animates *anywhere* is therefore the patch's art, whatever its file name
    # says. What is left is what this build introduced: an animation pointing
    # at art nothing ships, which is the sheep's second idle.
    patch_animates = {key[3] for key in animation_references(target.dat)}
    undrawable = [entry for entry
                  in undrawable_animations(built.dat, art_roots)
                  if entry['graphic'] not in patch_animates]
    # Advisory, and deliberately so: `a_herd_sheep_idleB_x1` (the sheep's
    # second idle, which draws nothing) and `n_tree_oak_b_x1` (the Blue Tree,
    # which the game draws) are *both* named by the game's own records and
    # *both* absent as files, so this data alone cannot tell packed art the
    # engine finds from art that does not exist. Turning it into a hard gate
    # needs the engine's own art index (the packed `.drs`/`.slp` inventory).
    # The uplift acts on what it can prove; this reports what it cannot.
    gate.check('dat/art-files', 'PASS' if not undrawable else 'NOTE',
               f'{len(art_roots)} mod and game folders searched for sprite '
               f'files; {len(undrawable)} unit animation(s) point at art '
               f'nothing ships')
    for entry in undrawable[:6]:
        where = (f'{entry["field"]}[{entry["position"]}]'
                 if entry['position'] is not None else entry['field'])
        gate.check('dat/art-files/one', 'NOTE',
                   f'{entry["unit"]}: {where} -> {entry["graphic"]} '
                   f'({entry["file"]})')

    # Every string id the DAT and `civilizations.json` point at has to resolve,
    # or the entry shows "NO VALUE FOR LOCSTRINGID ..." in the game. The game's
    # own data is a poor yardstick - it leaves hundreds of thousands of its own
    # references unresolved - so the check is whether text the mod used to show
    # still resolves. An id the patch renumbered is exactly this failure, and it
    # is what `inherit_string_ids` repairs.
    have_strings = jsondata.known_string_ids(mod_dir, target_dir)
    build_refs = referenced_string_ids(built.dat, line_up)
    absolute = sorted(value for value in build_refs
                      if value not in have_strings)
    if source_dir is None:
        gate.check('dat/strings', 'NOTE',
                   f'not checked: {len(absolute)} referenced string ids resolve '
                   f'to nothing; pass --source <mod> to tell the ones the mod '
                   f'used to name from the game\'s own dead ids')
    else:
        source_known = jsondata.known_string_ids(source_dir, base_dir)
        lost = [value for value in absolute if value in source_known]
        gate.check('dat/strings', 'PASS' if not lost else 'FAIL',
                   f'{len(lost)} string ids the mod used to name no longer '
                   f'resolve (of {len(absolute)} dead ids in the build)')
        for value in lost[:8]:
            gate.check('dat/strings/one', 'NOTE',
                       f'string id {value} used to resolve and does not now')
    gate.check('dat/strings/absolute', 'NOTE',
               f'{len(absolute)} string ids the build points at resolve to '
               f'nothing, mostly ids the game\'s own data leaves dead too')

    if base is not None:
        from types import SimpleNamespace
        context = SimpleNamespace(base=base, target=target)
        additions = {}
        for name in ('unit', 'graphic', 'tech', 'effect', 'sound'):
            keys = {}
            for index in sorted(introduced_by_patch(context, name)):
                entry = target.entries(name)[index]
                if entry is not None:
                    keys.setdefault(identity.key_for(name, entry), index)
            additions[name] = keys
        missing = {name: items for name, items in
                   verify.lost_since(additions, built.dat, skip=('civ',),
                                     in_place=True).missing.items() if items}
        total = sum(len(items) for items in missing.values())
        gate.check('dat/patch-content', 'PASS' if not total else 'FAIL',
                   f'{sum(len(v) for v in additions.values())} entries the '
                   f'patch added since the base; {total} no longer at their id')
        for name, items in missing.items():
            gate.check('dat/patch-content/one', 'NOTE',
                       f'{name}: {len(items)} missing, e.g. '
                       + ', '.join(f'{key[0]} [{index}]'
                                   for key, index in items[:3]))

        # The patch's gather/hunt rows have to reach the mod's own workers.
        patch_units = introduced_by_patch(context, 'unit')
        wanted: dict[int, list] = {}
        for civ in target.dat.civs:
            for unit in civ.units:
                if unit is None or unit.id in wanted:
                    continue
                bird = getattr(unit, 'bird', None)
                if bird is None or not bird.tasks:
                    continue
                rows = [task for task in bird.tasks
                        if task.resource_in >= 0 and task.unit_id in patch_units]
                if rows:
                    wanted[unit.id] = rows
        absent = []
        for civ in built.dat.civs:
            for index, unit in enumerate(civ.units):
                if unit is None or index not in wanted:
                    continue
                bird = getattr(unit, 'bird', None)
                if bird is None:
                    continue
                have = {(task.action_type, task.unit_id, task.class_id)
                        for task in (bird.tasks or [])}
                kinds = {task.action_type for task in (bird.tasks or [])}
                for task in wanted[index]:
                    if task.action_type in kinds and \
                            (task.action_type, task.unit_id,
                             task.class_id) not in have:
                        absent.append((index, task.unit_id))
        gate.check('dat/worker-rows', 'PASS' if not absent else 'FAIL',
                   f'{len(wanted)} workers in the game have gather/hunt rows '
                   f'for patch content; {len(absent)} rows missing from the '
                   f'mod\'s own workers')
        for unit_id, target_id in sorted(set(absent))[:6]:
            gate.check('dat/worker-rows/one', 'NOTE',
                       f'unit {unit_id} is missing its row for {target_id}')

    # --- side data ----------------------------------------------------
    if line_up is not None:
        names = {entry.get('internal_name')
                 for entry in line_up.get('civilization_list', [])}
        dat_names = {civ.name for civ in built.dat.civs}
        gate.check('side/civ-lineup',
                   'PASS' if names == dat_names else 'FAIL',
                   f'{len(names)} civilizations in civilizations.json, '
                   f'{len(dat_names)} in the DAT; '
                   f'only in side data: {sorted(names - dat_names)[:4]}, '
                   f'only in DAT: {sorted(dat_names - names)[:4]}')

    unreadable = []
    out_of_range: list[str] = []
    checked_ids = 0
    tree_files = sorted((mod_dir / 'CivTechTrees').glob('*.json'))
    documents: list[tuple[str, Path]] = []
    for name in SIDE_DATA_FILES:
        if name == 'civTechTrees.json':
            continue
        path = mod_dir / name
        if path.is_file():
            documents.append((name, path))
    documents.extend((f'CivTechTrees/{path.name}', path) for path in tree_files)
    for name, path in documents:
        try:
            document, _ = jsondata.load_json(path)
        except Exception as error:  # noqa: BLE001 - an unreadable file is the finding
            unreadable.append(f'{name}: {error}')
            continue
        for space, value, where in declared_ids(document, jsondata.keys_for(name)):
            checked_ids += 1
            length = counts.get(space, 0)
            if value >= length or value < -1:
                other = 'unit' if space == 'tech' else 'tech'
                if 0 <= value < counts.get(other, 0):
                    out_of_range.append(
                        f'{name}:{where} = {value} is not a {space} id '
                        f'(table has {length}) but is a {other} id - '
                        f'remapped through the wrong table')
                else:
                    gate.check('side/ids-in-range/one', 'NOTE',
                               f'{name}:{where} = {value} is not a {space} id '
                               f'and no {other} id either: the mod\'s own '
                               f'value, carried through unchanged')
    gate.check('side/readable', 'PASS' if not unreadable else 'FAIL',
               f'{len(documents)} side-data files read; '
               f'{len(unreadable)} unreadable')
    for item in unreadable[:4]:
        gate.check('side/readable/one', 'NOTE', item)
    gate.check('side/ids-in-range', 'PASS' if not out_of_range else 'FAIL',
               f'{checked_ids} declared ids checked against the DAT tables; '
               f'{len(out_of_range)} out of range')
    for item in out_of_range[:8]:
        gate.check('side/ids-in-range/one', 'NOTE', item)

    tree_names = {path.stem.upper() for path in tree_files}
    if line_up is not None:
        game_trees = {path.stem.upper()
                      for path in (target_dir / 'CivTechTrees').glob('*.json')}
        wanted_trees = {entry.get('tech_tree_name', '').upper()
                        for entry in line_up.get('civilization_list', [])
                        if entry.get('tech_tree_name')}
        # A civilization the game itself ships no tree for (Gaia) is not a gap.
        missing_trees = sorted(name for name in wanted_trees
                               if name and name not in tree_names)
        unjustified = [name for name in missing_trees if name in game_trees]
        for name in missing_trees:
            if name not in game_trees:
                gate.check('side/tree-files/one', 'NOTE',
                           f'{name}: no tree file, and the game ships none '
                           f'either')
        gate.check('side/tree-files',
                   'PASS' if not unjustified else 'FAIL',
                   f'{len(tree_files)} CivTechTrees files for '
                   f'{len(wanted_trees)} civilizations declared; '
                   f'{len(unjustified)} missing that the game has: '
                   f'{unjustified[:6]}')

    # --- what each civilization is called and described ---------------
    # The engine reads a civilization's name and tech-tree description from the
    # string ids the *vanilla* civ that holds its slot carries, not from the
    # mod's own fields. An uplift that moves a civilization to another slot
    # therefore has to move the text with it, or every civilization shows
    # another one's name and blurb - a defect this project has shipped twice.
    shown = dict(game_strings)
    shown.update(mod_strings)

    def display_of(civ: dict) -> tuple[str | None, str | None]:
        return (shown.get(civ.get('name_string_id')),
                shown.get(civ.get('tech_tree_description_string_id')))

    shared: dict[str, list[str]] = {}
    for civ in built_civs:
        name, description = display_of(civ)
        for text in (name, description):
            if text:
                shared.setdefault(text, []).append(
                    str(civ.get('internal_name')))
    collisions = {text: names for text, names in shared.items()
                  if len(names) > 1}
    gate.check('side/civ-text-unique', 'PASS' if not collisions else 'FAIL',
               f'{len(built_civs)} civilizations, {len(collisions)} pieces of '
               f'display text shared by more than one')
    for text, names in list(collisions.items())[:6]:
        gate.check('side/civ-text-unique/one', 'NOTE',
                   f'{names}: {" ".join(text.split())[:60]}')

    if source_dir is None:
        gate.check('side/civ-display', 'NOTE',
                   'not checked: pass --source <mod> to compare every '
                   'civilization\'s name and description with the source')
    else:
        source_text = dict(base_strings)
        source_text.update(jsondata.load_strings(
            source_root / jsondata.STRINGS_DIR / jsondata.MODDED_STRINGS))
        by_name = {civ.get('internal_name'): civ for civ in built_civs}
        source_civs = civ_list(source_dir)
        mismatched: list[str] = []
        absent: list[str] = []
        for index, civ in enumerate(source_civs):
            name = civ.get('internal_name')
            twin = by_name.get(name)
            if twin is None:
                absent.append(str(name))
                continue
            want_name = source_text.get(civ.get('name_string_id'))
            own_id = (game_civs[index].get('tech_tree_description_string_id')
                      if index < len(game_civs) else None)
            want_desc = source_text.get(own_id) if own_id else None
            if want_desc is None:
                # The civilization has no blurb of its own: its slot keeps the
                # game's text, so that is what the source showed too.
                want_desc = game_strings.get(
                    twin.get('tech_tree_description_string_id'))
            got_name, got_desc = display_of(twin)
            if want_name != got_name:
                mismatched.append(f'{name}: name {got_name!r} for {want_name!r}')
            if want_desc != got_desc:
                mismatched.append(f'{name}: description '
                                  f'{" ".join(str(got_desc or "").split())[:48]!r} '
                                  f'for '
                                  f'{" ".join(str(want_desc or "").split())[:48]!r}')
        gate.check('side/civ-display',
                   'PASS' if not (mismatched or absent) else 'FAIL',
                   f'{len(source_civs)} civilizations in the source; '
                   f'{len(mismatched)} show different text in the build, '
                   f'{len(absent)} missing from it')
        for item in (absent + mismatched)[:8]:
            gate.check('side/civ-display/one', 'NOTE', item)

    # --- did anything the source ships go missing ---------------------
    if source_root is None:
        gate.check('side/source-inventory', 'NOTE',
                   'not checked: pass --source <mod>')
    else:
        # The uplift regenerates these, and the GUI layer travels in its own
        # mod, so their absence from the data mod is by design.
        generated = {'info.json', 'thumbnail.png'}
        moved = {'widgetui'}
        replaced = {Path('resources/_common/dat/civTechTrees.json')}
        dropped: list[str] = []
        for path in sorted(source_root.rglob('*')):
            if not path.is_file():
                continue
            relative = path.relative_to(source_root)
            if relative.name in generated or relative.parts[0] in moved:
                continue
            if relative in replaced:
                continue
            if (mod_root / relative).is_file():
                continue
            if args.companion and (Path(args.companion) / relative).is_file():
                continue
            dropped.append(str(relative))
        stale = sorted(str(path.relative_to(mod_root))
                       for path in replaced if (mod_root / path).is_file())
        gate.check('side/source-inventory',
                   'PASS' if not (dropped or stale) else 'FAIL',
                   f'{len(dropped)} files the source ships are in neither the '
                   f'build nor the companion, {len(stale)} replaced files left '
                   f'behind')
        for item in (dropped + stale)[:8]:
            gate.check('side/source-inventory/one', 'NOTE', item)

    # --- the companion ------------------------------------------------
    if args.companion:
        check_companion(gate, Path(args.companion), target_dir, line_up)

    print()
    failures = gate.failed
    print(f'{len(gate.rows)} checks: '
          f'{len(gate.rows) - len(failures) - sum(1 for r in gate.rows if r["status"] == "NOTE")} '
          f'pass, {sum(1 for r in gate.rows if r["status"] == "NOTE")} note, '
          f'{len(failures)} fail')
    for row in failures:
        print(f'   FAIL {row["check"]}: {row["detail"]}')
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'mod': str(mod_dir), 'target': str(target_dir),
                               'base': str(base_dir), 'checks': gate.rows},
                              indent=1, sort_keys=True), encoding='utf-8')
    print(f'report: {out}')
    return 1 if failures else 0


def cli() -> int:
    """Run the gate so that a crash can never be mistaken for a pass."""
    try:
        return main()
    except Exception as error:  # noqa: BLE001 - the whole point of a gate
        import traceback
        traceback.print_exc()
        print(f'\ngate crashed: {type(error).__name__}: {error}', file=sys.stderr)
        return 3


if __name__ == '__main__':
    raise SystemExit(cli())
