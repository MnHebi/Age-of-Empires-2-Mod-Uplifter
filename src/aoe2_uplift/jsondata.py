"""The JSON files the game reads alongside the DAT, and their ID references.

Post-Chronicles the tech tree moved from one `civTechTrees.json` holding every
civilization to a `CivTechTrees/` folder with one file per civilization, and
`linkedTechs.json` grew a set of mutually-exclusive/toggleable tech groups.
A mod built before that has to be converted, not just copied.

Two things this module deliberately does:

* It reads these files leniently. At least one shipped mod file
  (`unitcategories.json`) is not well-formed JSON — it closes its top-level
  object early and then continues — and the game accepts it anyway. The reader
  repairs such files and records what it changed instead of refusing to work.
* It only rewrites keys listed in `KEY_REFS`. `audit_keys()` lists every other
  numeric key so an unhandled reference is visible rather than silently stale.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from aoe2_uplift.dataset import CIV_TECH_TREE_DIR
from aoe2_uplift import tolerant_json

#: Per-file mapping of JSON key name -> ID space. Key names are matched at any
#: depth, so one entry covers nested lists without path bookkeeping.
KEY_REFS: dict[str, dict[str, str]] = {
    'linkedTechs.json': {
        'StartingTech': 'tech',
        'Techs': 'tech',
    },
    'linkedUnits.json': {
        'Units': 'unit',
    },
    'unitlines.json': {
        'IDChain': 'unit',
    },
    'unitcategories.json': {
        'ID': 'unit',
    },
    'sharedbuildings.json': {
        'FirstUnitID': 'unit',
        'SecondUnitID': 'unit',
        'FirstBuildingID': 'unit',
        'SecondBuildingID': 'unit',
    },
    'dropsites.json': {
        'building_id': 'unit',
    },
    'objreplacement.json': {
        'object_id': 'unit',
        'replacement_object': 'unit',
        # The technologies a replacement is conditional on are DAT ids too;
        # `replacement_attribute` / `required_attribute` are attribute ids.
        'technology': 'tech',
    },
    # `ID` means a unit id inside Buildings/Units and a tech id inside Techs, so
    # these entries are path-qualified: the walker matches the longest path
    # suffix. Without the qualifier the tech ids would be run through the unit
    # map (and the other way round), which silently corrupts both lists.
    'futuravailableunits.json': {
        'Buildings[].ID': 'unit',
        'Units[].ID': 'unit',
        'Units[].RequiredUnitID': 'unit',
        'Units[].PrereqTech': 'tech',
        'Units[].RequiredTechID': 'tech',
        'Techs[].ID': 'tech',
        'Techs[].RequiredTechID': 'tech',
    },
    # Hotkey entries name the units a group applies to; the rest of the file is
    # UI action and string ids, which are not DAT ids and must not be touched.
    'hotkeys.json': {
        'unit_list': 'unit',
    },
    # The Chronicles civs' version of the same table (keys are AoE1 civ names).
    'paphosfutureavailableunits.json': {
        'Buildings[].ID': 'unit',
        'Units[].ID': 'unit',
        'Units[].RequiredUnitID': 'unit',
        'Units[].PrereqTech': 'tech',
        'Units[].RequiredTechID': 'tech',
        'Techs[].ID': 'tech',
        'Techs[].RequiredTechID': 'tech',
    },
    # Ages and their per-technology display overrides. `NameId`, `IconId` and
    # the description ids are string/icon indexes, not array positions; only the
    # technology references are rewritten.
    'eras.json': {
        'TechDisplayOverrides[].TechId': 'tech',
        'EraExclusiveTechs': 'tech',
    },

    # Both the monolithic file and the per-civilization files share a schema.
    'civTechTrees.json': {
        'Building ID': 'unit',
        'Building upgraded from ID': 'unit',
        'Node ID': 'unit',
        'Link ID': 'unit',
        'Trigger Tech ID': 'tech',
        'Prerequisite IDs': 'tech',
    },
    'CivTechTrees/*.json': {
        'Building ID': 'unit',
        'Building upgraded from ID': 'unit',
        'Node ID': 'unit',
        'Link ID': 'unit',
        'Trigger Tech ID': 'tech',
        'Prerequisite IDs': 'tech',
    },
    'civilizations.json': {
        'unique_tech_id_1': 'tech',
        'unique_tech_id_2': 'tech',
        # Values here (360 for the Britons) differ from the elite unique unit
        # (530) and match the upgrade technology's id, so this is a tech.
        'unique_unit_upgrade_id': 'tech',
        'unique_unit_id': 'unit',
        'elite_unique_unit_id': 'unit',
    },
}

#: Side-data files whose numbers are deliberately *not* id references, with the
#: reason. The reachability scan reports these as a stated verdict instead of an
#: open "no declared schema" question, and nothing here is ever rewritten.
NOT_DAT_IDS: dict[str, str] = {
    'AIConsts.json': 'AI tuning constants, not array positions',
    'adapterblacklist.json': 'no numeric values at all',
    'airesourcetypes.json': 'AI resource-type enum values, not array positions',
    'buttons.json': 'UI button-action, icon and string ids',
    'chronicles_selection_group_def.json': 'OBJECT_GROUP_* enum ids',
    'maps.json': 'string ids and internal map storage ids',
    'paphos_campaign.json': 'campaign presentation geometry and text values',
    'peru_campaign.json': 'campaign presentation geometry and text values',
    'providence_campaign.json': 'campaign presentation geometry and text values',
    'selection_group_def.json': 'OBJECT_GROUP_* enum ids',
    'sounds.json': 'no numeric values at all',
}

#: Side-data files the tool knows about but does not rewrite.
#: Side-data files the tool knows are present but cannot rewrite. Both files
#: that used to be listed here (futuravailableunits.json, hotkeys.json) are now
#: read through the structural repair in tolerant_json.repair() and rewritten
#: like any other schema file.
UNSUPPORTED_FILES: tuple[str, ...] = ()


@dataclass
class JsonFile:
    name: str
    path: Path
    document: object
    #: Human-readable notes about anything repaired or unusual.
    issues: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues


def _scan_object_members(text: str, issues: list[str]) -> dict:
    """Read a top-level object whose members may lack separators.

    Some exporters emit `{"A": [...]}` followed by more `"B": [...]` members
    with no comma between them, and occasionally an extra closing brace. The
    game tolerates it, so read members one at a time and note what was fixed.
    """
    decoder = json.JSONDecoder()
    index = 0
    while index < len(text) and text[index].isspace():
        index += 1
    if index >= len(text) or text[index] != '{':
        raise ValueError('not a JSON object')
    index += 1

    members: dict = {}
    while True:
        while index < len(text) and (text[index].isspace() or text[index] == ','):
            index += 1
        if index >= len(text):
            break
        if text[index] == '}':
            end = index
            probe = index + 1
            while probe < len(text) and text[probe].isspace():
                probe += 1
            if probe < len(text) and text[probe] == '"':
                issues.append(f'ignored a premature closing brace at offset {end}')
                index = probe
                continue
            break
        if text[index] != '"':
            break
        key, index = decoder.raw_decode(text, index)
        while index < len(text) and text[index].isspace():
            index += 1
        if index >= len(text) or text[index] != ':':
            raise ValueError(f'expected ":" after key {key!r}')
        index += 1
        while index < len(text) and text[index].isspace():
            index += 1
        value, index = decoder.raw_decode(text, index)
        members[key] = value

    if not members:
        raise ValueError('no members could be read')
    return members


def load_json(path: Path) -> tuple[object, list[str]]:
    """Read a DE JSON file, tolerating the shapes the game itself accepts."""
    text = path.read_text(encoding='utf-8-sig')
    try:
        document, repairs = tolerant_json.loads(text)
    except (tolerant_json.TolerantJSONError, ValueError) as error:
        # Some shipped files are short a closing bracket (the datamod's
        # futuravailableunits.json and hotkeys.json each miss exactly one).
        # Close what was never closed and carry on, reporting the insertion.
        repaired, notes = tolerant_json.repair(text)
        if not notes:
            raise ValueError(f'{path}: cannot be read as JSON: {error}') from None
        try:
            document, repairs = tolerant_json.loads(repaired)
        except (tolerant_json.TolerantJSONError, ValueError):
            raise ValueError(f'{path}: cannot be read as JSON: {error}') from None
        note = tolerant_json.describe_repairs(repairs)
        detail = '; '.join(notes[:6])
        return document, [f'repaired: {len(notes)} structural fix(es) - {detail}'
                          + (f' | {note}' if note else '')]
    note = tolerant_json.describe_repairs(repairs)
    return document, ([note] if note else [])


def load(directory: Path, name: str) -> JsonFile | None:
    path = directory / name
    if not path.is_file():
        return None
    document, issues = load_json(path)
    return JsonFile(name=name, path=path, document=document, issues=issues)


def keys_for(name: str) -> dict[str, str]:
    if name in KEY_REFS:
        return KEY_REFS[name]
    if '/' in name:
        return KEY_REFS['CivTechTrees/*.json']
    return {}


def report_issues(name: str, issues: list[str], result: 'SideDataResult') -> None:
    """Route a file's notes: repairs are notes, tolerated defects are problems."""
    for issue in issues:
        if issue.startswith('repaired:'):
            result.notes.append(f'{name}: {issue}')
        else:
            result.problems.append(f'{name}: {issue}')


def space_for_key(node: dict, path: tuple[str, ...], key: str,
                  key_refs: dict[str, str]) -> str | None:
    """Resolve the ID space for `key` inside `node` at `path`.

    Uses longest matching path suffix in `key_refs`, then refines tech-tree
    polymorphic fields whose space depends on a sibling type tag:
    * `Node ID` is a `tech` on research nodes (`Node Type` in `RESEARCH_NODE_TYPES`)
      and a `unit` otherwise;
    * `Link ID` is a `tech` when `Link Node Type` is in `RESEARCH_NODE_TYPES`
      and a `unit` otherwise.
    """
    full = path + (key,)
    space = None
    for start in range(len(full)):
        candidate = key_refs.get('.'.join(full[start:]))
        if candidate is not None:
            space = candidate
            break
    if space is None:
        return None
    if key == 'Node ID' and node.get('Node Type') in RESEARCH_NODE_TYPES:
        return 'tech'
    if key == 'Link ID' and node.get('Link Node Type') in RESEARCH_NODE_TYPES:
        return 'tech'
    return space


def remap_document(document: object, key_refs: dict[str, str],
                   space_maps: dict[str, dict[int, int]]) -> int:
    """Rewrite referenced IDs in a parsed JSON document, in place.

    A schema entry is either a bare key (`unit_list`) or a path suffix that
    pins down an ambiguous key (`Units[].ID`); the longest matching suffix wins.
    Polymorphic tech-tree keys (`Node ID`, `Link ID`, `Prerequisite IDs`)
    dispatch by their sibling type tag in a single pass so no ID is remapped
    twice or sent through the wrong table.
    """
    changed = 0

    def visit(node: object, path: tuple[str, ...] = ()) -> None:
        nonlocal changed
        if isinstance(node, dict):
            for key, value in node.items():
                space = space_for_key(node, path, key, key_refs)
                if key == 'Prerequisite IDs' and isinstance(value, list) \
                        and isinstance(node.get('Prerequisite Types'), list):
                    types = node['Prerequisite Types']
                    for index, item in enumerate(value):
                        if index >= len(types) or not isinstance(item, int) \
                                or isinstance(item, bool):
                            continue
                        elem_space = PREREQUISITE_SPACES.get(str(types[index]))
                        mapping = (space_maps.get(elem_space) or {}) \
                            if elem_space else {}
                        if item in mapping and mapping[item] != item:
                            value[index] = mapping[item]
                            changed += 1
                    visit(value, path + (key,))
                    continue
                if space is not None:
                    mapping = space_maps.get(space) or {}
                    if isinstance(value, list):
                        for index, item in enumerate(value):
                            if isinstance(item, int) and not isinstance(item, bool) \
                                    and item in mapping:
                                value[index] = mapping[item]
                                changed += 1
                    elif isinstance(value, int) and not isinstance(value, bool) \
                            and value in mapping:
                        node[key] = mapping[value]
                        changed += 1
                visit(value, path + (key,))
        elif isinstance(node, list):
            for item in node:
                visit(item, path[:-1] + (path[-1] + '[]',) if path else ('[]',))

    visit(document)
    return changed


#: `Prerequisite Types` says what each entry of `Prerequisite IDs` is, so a tree
#: node's requirement can be a *unit* (an upgrade requiring its base unit) or a
#: technology. The key-based schema can only name one space, and it names tech -
#: which is wrong for every unit prerequisite whose value happens to be a mod
#: tech id, and that is a silently corrupted arrow in the tree.
PREREQUISITE_SPACES = {'Unit': 'unit', 'Tech': 'tech', 'Research': 'tech',
                       'Building': 'unit'}


def remap_prerequisite_ids(document: object,
                           space_maps: dict[str, dict[int, int]]) -> int:
    """Rewrite `Prerequisite IDs` through the space `Prerequisite Types` names."""
    changed = 0

    def visit(node: object) -> None:
        nonlocal changed
        if isinstance(node, dict):
            ids = node.get('Prerequisite IDs')
            types = node.get('Prerequisite Types')
            if isinstance(ids, list) and isinstance(types, list):
                for index, value in enumerate(ids):
                    if index >= len(types) or not isinstance(value, int):
                        continue
                    space = PREREQUISITE_SPACES.get(str(types[index]))
                    mapping = (space_maps.get(space) or {}) if space else {}
                    if value in mapping and mapping[value] != value:
                        ids[index] = mapping[value]
                        changed += 1
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(document)
    return changed


#: Side-data files the *game* owns and a mod may not ship: when it does not, the
#: game's copy applies to the mod's data, and any id it names that the uplift
#: replaced now points at the wrong entry. They are taken from the game and
#: pruned rather than written whole, so the file stays the game's.
#:
#: `objreplacement.json` is deliberately **not** here. Writing a remapped copy
#: of the game's object-replacement table into the mod *overrides* the game's
#: own copy, so the game then swaps objects using the game's rules against the
#: mod's ids: Rome at War's Julius Caesar campaign failed to launch with an AI
#: error (`Promisory\customConstants`) while this file was shipped, and the mod
#: the build came from, and the reference rebuild of it, both ship no such file
#: at all. A file the mod ships itself is still converted and carried normally;
#: only inventing one from the game is dropped.
GAME_OWNED_SIDE_DATA: dict[str, str] = {
    'eras.json': 'tech',
}


def prune_eras(document: object, used_eras: set[str],
               stale_techs: set[int]) -> tuple[int, list[str]]:
    """Drop era data that no longer describes this data set's technologies.

    `eras.json` names technologies twice: a set of era-exclusive technologies,
    and per-technology display overrides (name, icon, description). Both are the
    *game's* technologies at the ids they name. Once an uplift has put the mod's
    own technologies at those ids - or moved the game's out of the way - the
    list excludes content the mod's civilizations need and the overrides label
    somebody else's tech with the game's name and icon. That is the "some techs
    do not work" failure, and the fix for it is to drop what no longer applies.

    An era set only matters to a civilization that uses it, so
    `EraExclusiveTechs` is dropped for the sets the mod's own civilizations
    declare (`used_eras`); the game's civilization sets are left alone.
    """
    if not isinstance(document, list):
        return 0, []
    removed = 0
    notes: list[str] = []
    for era in document:
        if not isinstance(era, dict):
            continue
        name = era.get('Name')
        if name in used_eras and era.get('EraExclusiveTechs'):
            count = len(era['EraExclusiveTechs'])
            era.pop('EraExclusiveTechs')
            removed += count
            notes.append(
                f'eras.json: {name}: dropped {count} era-exclusive '
                f'technologies, which the mod\'s own civilizations do not '
                f'have')
        overrides = era.get('TechDisplayOverrides')
        if not isinstance(overrides, list):
            continue
        kept = [entry for entry in overrides
                if not (isinstance(entry, dict)
                        and entry.get('TechId') in stale_techs)]
        dropped = len(overrides) - len(kept)
        if dropped:
            era['TechDisplayOverrides'] = kept
            removed += dropped
            notes.append(
                f'eras.json: {name}: dropped {dropped} display overrides '
                f'whose technology the uplift replaced')
    return removed, notes


def prune_replacements(document: object,
                       stale_units: set[int]) -> tuple[int, list[str]]:
    """Drop object replacements that name a unit the uplift replaced.

    A replacement says "show this other object instead of that one"; if either
    side is now the mod's content rather than the game's, the game would swap in
    something the file's author never saw.
    """
    if not isinstance(document, dict):
        return 0, []
    objects = document.get('objects')
    if not isinstance(objects, list):
        return 0, []
    kept = []
    for entry in objects:
        override = entry.get('object_override') if isinstance(entry, dict) else None
        stale = isinstance(entry, dict) and (
            entry.get('object_id') in stale_units
            or (isinstance(override, dict)
                and override.get('replacement_object') in stale_units))
        if stale:
            continue
        kept.append(entry)
    dropped = len(objects) - len(kept)
    if not dropped:
        return 0, []
    document['objects'] = kept
    return dropped, [f'objreplacement.json: dropped {dropped} object '
                     f'replacements whose object the uplift replaced']


def _unit_line_list(document: object) -> list | None:
    """The list of unit lines inside a `unitlines.json` document."""
    if isinstance(document, list):
        return document
    if isinstance(document, dict):
        for value in document.values():
            if isinstance(value, list) and all(
                    isinstance(item, dict) for item in value):
                return value
    return None


def _identifier_key(entry: object) -> object:
    """A hashable key for a unit line's `Identifier`.

    One of the game's own lines names two identifiers in a list
    (`["longboat-line", "longship-line"]`), so the key has to tolerate that.
    """
    value = entry.get('Identifier') if isinstance(entry, dict) else None
    if isinstance(value, list):
        return tuple(str(item) for item in value)
    return value


def carry_game_unit_lines(document: object, game_document: object,
                          key_refs: dict[str, str],
                          space_maps: dict[str, dict[int, int]],
                          ) -> tuple[int, int]:
    """Add the game's unit lines that the mod's own file does not define.

    The AI framework the game ships (`ai/Promisory/customConstants.per`) names
    identifiers such as `rocket-cart-line`, and the engine resolves them from
    `unitlines.json`. A mod that ships only its own lines leaves every
    identifier it never happened to use undefined, and the campaign AI then
    fails to parse: "AI Script Error ... File: Promisory\\customConstants.per2
    Line 892: ERR2005: Invalid identifier". The reference rebuild of Rome at
    War carries the game's lines alongside its own for that reason - 114 where
    the mod's own file has 84 - so every identifier the game's own AI asks for
    exists. Identifiers the mod defines itself win.
    """
    ours = _unit_line_list(document)
    theirs = _unit_line_list(game_document)
    if ours is None or theirs is None:
        return 0, 0
    known = {_identifier_key(entry) for entry in ours
             if isinstance(entry, dict)}
    # `LineID` is the one finite field here: the game's own lines occupy a
    # window of negative ids, and two lines must not claim the same one. An
    # added line keeps its own id when it is free and takes the next free slot
    # below the lowest one in use when it is not.
    used = {entry.get('LineID') for entry in ours
            if isinstance(entry.get('LineID'), int)}
    next_free = min(used) if used else -1

    def take_free_id() -> int:
        nonlocal next_free
        while next_free in used:
            next_free -= 1
        used.add(next_free)
        return next_free

    added = 0
    renumbered = 0
    for entry in theirs:
        if not isinstance(entry, dict):
            continue
        key = _identifier_key(entry)
        if key in known:
            continue
        copied = json.loads(json.dumps(entry))
        remap_document(copied, key_refs, space_maps)
        if isinstance(copied.get('LineID'), int):
            if copied['LineID'] in used:
                copied['LineID'] = take_free_id()
                renumbered += 1
            else:
                used.add(copied['LineID'])
        ours.append(copied)
        known.add(key)
        added += 1
    return added, renumbered


def _same_line(one: dict, other: dict) -> bool:
    """Two entries that describe the same line, verbatim."""
    fields = ('Name', 'Identifier', 'IDChain', 'LineID')
    return all(json.dumps(one.get(field), sort_keys=True)
               == json.dumps(other.get(field), sort_keys=True)
               for field in fields)


def deduplicate_unit_line_ids(document: object, game_document: object,
                              ) -> tuple[int, int]:
    """Give every unit line its own `LineID`.

    `LineID` is the one finite field in this file and two lines must not claim
    one. Rome at War's own `unitlines.json` has five collisions: an entry whose
    display name is one line and whose identifier is another, sharing the id
    with the entry that owns that identifier, and one entry repeated verbatim.

    The id the *game* assigns to an identifier wins - it is the game's own
    numbering, and the reference rebuild keeps exactly those - the other entry
    moves to a free id, and a verbatim repetition is dropped rather than moved.
    Nothing else about the mod's lines is touched: no name is rewritten and no
    id is invented for a line the game already names.
    """
    lines = _unit_line_list(document)
    if lines is None:
        return 0, 0
    owner: dict[int, str] = {}
    for entry in _unit_line_list(game_document) or []:
        if not isinstance(entry, dict):
            continue
        line_id, identifier = entry.get('LineID'), entry.get('Identifier')
        if isinstance(line_id, int) and isinstance(identifier, str):
            owner.setdefault(line_id, identifier)
    by_id: dict[int, list[int]] = {}
    for index, entry in enumerate(lines):
        line_id = entry.get('LineID') if isinstance(entry, dict) else None
        if isinstance(line_id, int):
            by_id.setdefault(line_id, []).append(index)
    if not by_id:
        return 0, 0
    used = set(by_id)
    free = (candidate for candidate in range(min(by_id), -1)
            if candidate not in used)

    def take_free_id() -> int:
        candidate = next(free, None)
        if candidate is None:                     # the window is exhausted
            candidate = min(used) - 1
        used.add(candidate)
        return candidate

    dropped: set[int] = set()
    moved = 0
    for line_id, group in sorted(by_id.items()):
        if len(group) == 1:
            continue
        kept_so_far: list[dict] = []
        for index in group:
            entry = lines[index]
            if any(_same_line(entry, other) for other in kept_so_far):
                dropped.add(index)
            else:
                kept_so_far.append(entry)
        survivors = [index for index in group if index not in dropped]
        if len(survivors) <= 1:
            continue
        keeper = next((index for index in survivors
                       if lines[index].get('Identifier') == owner.get(line_id)),
                      survivors[0])
        for index in survivors:
            if index == keeper:
                continue
            lines[index]['LineID'] = take_free_id()
            moved += 1
    if dropped:
        lines[:] = [entry for index, entry in enumerate(lines)
                    if index not in dropped]
    return moved, len(dropped)


def audit_keys(document: object) -> Counter:
    """Every numeric key in a document, for spotting unhandled references."""
    counts: Counter = Counter()

    def visit(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, bool):
                    continue
                if isinstance(value, int):
                    counts[key] += 1
                elif isinstance(value, list) and value and all(
                        isinstance(item, int) and not isinstance(item, bool)
                        for item in value):
                    counts[key] += 1
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(document)
    return counts


# -- tech tree layouts --------------------------------------------------


@dataclass
class TechTreeLayout:
    """Which tech-tree layout a data directory uses."""

    directory: Path
    monolithic: Path | None = None
    per_civ: list[Path] = field(default_factory=list)

    @property
    def kind(self) -> str:
        if self.per_civ:
            return 'per_civ'
        if self.monolithic is not None:
            return 'monolithic'
        return 'none'

    def describe(self) -> str:
        if self.kind == 'per_civ':
            return f'per-civilization ({len(self.per_civ)} files in {CIV_TECH_TREE_DIR}/)'
        if self.kind == 'monolithic':
            return 'single civTechTrees.json'
        return 'absent'


def detect_layout(directory: Path) -> TechTreeLayout:
    folder = directory / CIV_TECH_TREE_DIR
    monolithic = directory / 'civTechTrees.json'
    return TechTreeLayout(
        directory=directory,
        monolithic=monolithic if monolithic.is_file() else None,
        per_civ=sorted(folder.glob('*.json')) if folder.is_dir() else [],
    )


def split_civ_tech_trees(document: dict) -> dict[str, dict]:
    """Turn a monolithic civTechTrees.json into one document per civilization."""
    civs = document.get('civs')
    if not isinstance(civs, list):
        raise ValueError('civTechTrees.json has no "civs" list')
    split: dict[str, dict] = {}
    for entry in civs:
        civ_id = entry.get('civ_id')
        if not isinstance(civ_id, str) or not civ_id:
            raise ValueError(f'civ entry without a civ_id: {entry!r:.120}')
        split[civ_id] = {key: value for key, value in entry.items() if key != 'civ_id'} 
        split[civ_id]['civ_id'] = civ_id
    return split


def merge_civ_tech_trees(documents: dict[str, dict]) -> dict:
    """Combine per-civilization documents back into the monolithic shape."""
    civs = []
    for name, document in sorted(documents.items()):
        entry = dict(document)
        entry.setdefault('civ_id', name)
        civs.append(entry)
    return {'civs': civs}


def write_document(document: object, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + '\n', encoding='utf-8')
    return path


def civ_tech_tree_filename(civ_id: str) -> str:
    """File name the game looks for, given a civ's tech tree name."""
    return f'{civ_id}.json'


#: Node types whose `Node ID` is a technology rather than a unit or building.
#: `RegionalTech` is the post-Chronicles spelling of the regional research node;
#: every other type the shipped trees use (`Unit`, `UnitUpgrade`,
#: `BuildingNonTech`, `BuildingTech`, `RegionalUnit`, `UniqueUnit`,
#: `UniqueBuilding`, `RegionalBuilding`) names a unit or a building.
RESEARCH_NODE_TYPES = ('Research', 'UniqueTech', 'RegionalTech')

#: Node types whose `Node ID` is a unit (or a building, which is one).
UNIT_NODE_TYPES = ('Unit', 'UnitUpgrade', 'BuildingNonTech', 'BuildingTech',
                   'RegionalUnit', 'UniqueUnit', 'UniqueBuilding',
                   'RegionalBuilding')


def _tree_nodes(document: dict) -> list[dict]:
    """Every node of one tech-tree document, monolithic or per-civ."""
    entries = document.get('civs')
    if not isinstance(entries, list):
        entries = [document]
    nodes: list[dict] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for key in ('civ_techs_buildings', 'civ_techs_units'):
            for node in entry.get(key) or []:
                if isinstance(node, dict):
                    nodes.append(node)
    return nodes


def tech_ids_named_by_tree(document: dict, node_move=None,
                           tech_move=None) -> set[int]:
    """Technology ids a tech-tree document names.

    `Node ID` carries a technology only on research nodes (unit and building
    nodes carry those ids), while `Trigger Tech ID` and `Prerequisite IDs` are
    technologies on every node. The two callables are the ID remaps the writer
    applies to each kind, so the result is what the shipped file names.
    """
    def moved_node(value: int) -> int:
        return value if node_move is None else node_move(value)

    def moved_tech(value: int) -> int:
        return value if tech_move is None else tech_move(value)

    named: set[int] = set()
    for node in _tree_nodes(document):
        node_id = node.get('Node ID')
        if node.get('Node Type') in RESEARCH_NODE_TYPES \
                and isinstance(node_id, int) and node_id >= 0:
            named.add(moved_node(node_id))
        for field in ('Trigger Tech ID',):
            value = node.get(field)
            if isinstance(value, int) and value >= 0:
                named.add(moved_tech(value))
        for value in node.get('Prerequisite IDs') or []:
            if isinstance(value, int) and value >= 0:
                named.add(moved_tech(value))
    return named


def unit_ids_named_by_tree(document: dict, node_move=None) -> set[int]:
    """Unit and building ids a tech-tree document names.

    Only a *research* node carries a technology in its `Node ID`; every other
    node names the unit or building it draws. `node_move` is the unit-space
    remap the writer applies, so the result is what the shipped file names.
    """
    moved = (lambda value: value) if node_move is None else node_move
    named: set[int] = set()
    for node in _tree_nodes(document):
        if node.get('Node Type') in RESEARCH_NODE_TYPES:
            continue
        node_id = node.get('Node ID')
        if isinstance(node_id, int) and node_id >= 0:
            named.add(moved(node_id))
    return named


@dataclass(frozen=True)
class TechTreeMap:
    """What the game's and the mod's civilizations say they can research.

    The current game does not hand every `civ = -1` technology to every
    civilization: regional content is gated by the node lists in
    `CivTechTrees/`, so a technology only some of the game's civilizations
    name is *per-civ* content. 'Heavy Rocket Cart' is named by 4 of 62
    civilizations and by none of the mod's own trees, which is what makes it a
    leak rather than content the mod means its civilizations to have.
    """

    #: Technology ids the mod's own civilization trees name, after remapping.
    named_by_mod: frozenset[int]
    #: Technology id -> how many of the game's civilizations name it.
    mentioned_by_game: dict[int, int]
    #: Unit (and building) ids the mod's own civilization trees name, after
    #: remapping. A unit whose id is here is content some mod civilization
    #: declares, so a rule about leaking units must leave it alone.
    units_named_by_mod: frozenset[int]
    #: Unit id -> how many of the game's civilizations name it. Regional
    #: content - `Varangian Guard`, `Mounted Crossbowman`, a Champi scout - is
    #: named by a handful of the game's trees and by none of the mod's.
    units_mentioned_by_game: dict[int, int]
    #: How many civilization tech trees the game ships.
    game_civs: int

    def named_by_mod_tree(self, tech_id: int) -> bool:
        return tech_id in self.named_by_mod

    def is_per_civ(self, tech_id: int) -> bool:
        """True when the game does not name this technology for every civ."""
        return self.mentioned_by_game.get(tech_id, 0) < self.game_civs

    def unit_named_by_mod_tree(self, unit_id: int) -> bool:
        return unit_id in self.units_named_by_mod

    def unit_is_per_civ(self, unit_id: int) -> bool:
        """True when the game does not name this unit for every civ."""
        return self.units_mentioned_by_game.get(unit_id, 0) < self.game_civs

    def leaks_unit(self, unit_id: int) -> bool:
        """A unit the game gates per civ that no mod civilization names.

        The game's civilizations are in one group and the mod's in neither, so
        anything that hands this unit to a mod civilization hands it to a
        civilization that never declared it.
        """
        return (self.unit_is_per_civ(unit_id)
                and not self.unit_named_by_mod_tree(unit_id))


def tech_tree_map(source_dir: Path, target_dir: Path,
                  space_maps: dict[str, dict[int, int]]) -> TechTreeMap:
    """Read the mod's and the game's civilization trees into a `TechTreeMap`."""
    tech_map = space_maps.get('tech', {})
    unit_map = space_maps.get('unit', {})

    def moved_tech(value: int) -> int:
        return tech_map.get(value, value)

    def moved_unit(value: int) -> int:
        return unit_map.get(value, value)

    named: set[int] = set()
    named_units: set[int] = set()
    layout = detect_layout(source_dir)
    documents: list[dict] = []
    if layout.kind == 'per_civ':
        for path in layout.per_civ:
            documents.append(load_json(path)[0])
    elif layout.kind == 'monolithic':
        documents.append(load_json(layout.monolithic)[0])
    for document in documents:
        named |= tech_ids_named_by_tree(document, node_move=moved_tech,
                                       tech_move=moved_tech)
        named_units |= unit_ids_named_by_tree(document, node_move=moved_unit)

    mentions: dict[int, int] = {}
    unit_mentions: dict[int, int] = {}
    game_civs = 0
    for path in sorted((target_dir / CIV_TECH_TREE_DIR).glob('*.json')):
        try:
            document, _ = load_json(path)
        except Exception:  # noqa: BLE001 - an unreadable tree names nothing
            continue
        game_civs += 1
        for tech_id in tech_ids_named_by_tree(document):
            mentions[tech_id] = mentions.get(tech_id, 0) + 1
        for unit_id in unit_ids_named_by_tree(document):
            unit_mentions[unit_id] = unit_mentions.get(unit_id, 0) + 1
    return TechTreeMap(named_by_mod=frozenset(named),
                       mentioned_by_game=mentions,
                       units_named_by_mod=frozenset(named_units),
                       units_mentioned_by_game=unit_mentions,
                       game_civs=game_civs)


def vanilla_slot_trees(base_civilizations: dict) -> dict[str, str]:
    """Map a civilization slot (`data_name`) to its vanilla tech tree name."""
    table: dict[str, str] = {}
    for entry in base_civilizations.get('civilization_list', []):
        data_name = entry.get('data_name')
        tree = entry.get('tech_tree_name')
        if data_name and tree:
            table[data_name] = tree
    return table


#: Civilization metadata can come from the base data *and* from every mode the
#: game ships (Chronicles lives in `modes/Pompeii`). The same slot can be
#: defined by more than one of them with different name string ids - the
#: Persian slot is defined by the base (10278) and by Pompeii (310279) - and the
#: game may resolve the mode's id, which has no string in a standard game. All
#: of them have to be redefined, or one civilization shows
#: "NO VALUE FOR LOCSTRINGID".
def slot_sources(target_data_dir: Path) -> dict[str, list[dict]]:
    """Every civilization entry that defines a given tech tree name."""
    sources: dict[str, list[dict]] = {}
    candidates: list[Path] = []

    install = target_data_dir
    while install.name and not (install / 'modes').is_dir() \
            and install.parent != install:
        install = install.parent
    if (install / 'resources' / '_common' / 'dat').is_dir():
        candidates.append(install / 'resources' / '_common' / 'dat'
                          / 'civilizations.json')
    modes = install / 'modes'
    if modes.is_dir():
        candidates.extend(sorted(modes.glob(
            '*/resources/_common/dat/civilizations.json')))

    for path in candidates:
        if not path.is_file():
            continue
        try:
            document, _ = load_json(path)
        except Exception:  # noqa: BLE001 - a mode we cannot read is reported elsewhere
            continue
        for entry in document.get('civilization_list', []):
            tree = entry.get('tech_tree_name')
            if tree:
                sources.setdefault(tree, []).append(entry)
    return sources


def realign_tech_tree_names(civs: list[dict],
                            slot_trees: dict[str, str]) -> tuple[dict, list[str]]:
    """Point each civilization's `tech_tree_name` at its vanilla slot.

    The current game resolves a civilization by its tech tree name, and only
    knows the vanilla ones. A mod that reuses the vanilla slots - which is what
    `data_name` names, e.g. `FRANKISH-CIV` - must therefore keep the vanilla
    tech tree name (`FRANKS`) and take its *display* name from
    `name_string_id`. Ship the mod's own tree name (`GAULS`) instead and the
    civilization does not resolve and the lobby falls back to vanilla.

    Verified against an install-local Rome at War data set built for the
    current patch: 60 of 60 civilizations follow this rule.
    """
    renames: dict[str, str] = {}
    problems: list[str] = []
    for entry in civs:
        current = entry.get('tech_tree_name')
        if not current:
            continue
        vanilla = slot_trees.get(entry.get('data_name') or '')
        if vanilla is None:
            problems.append(
                f'{entry.get("internal_name")}: no vanilla slot for '
                f'data_name={entry.get("data_name")!r}; left as {current!r}')
            continue
        if vanilla != current:
            renames[current] = vanilla
            entry['tech_tree_name'] = vanilla
    return renames, problems


def apply_tree_renames(documents: dict[str, dict],
                       renames: dict[str, str]) -> dict[str, dict]:
    """Rename tech-tree documents and their internal `civ_id` together."""
    renamed: dict[str, dict] = {}
    for name, document in documents.items():
        new_name = renames.get(name, name)
        if 'civ_id' in document:
            document['civ_id'] = new_name
        renamed[new_name] = document
    return renamed


#: The string files the engine loads by name, per the executable's own literals.
STRINGS_DIR = 'resources/en/strings/key-value'
MODDED_STRINGS = 'key-value-modded-strings-utf8.txt'

#: The game's own key-value file, which the modded one only adds to or overrides.
BASE_STRINGS = 'key-value-strings-utf8.txt'


def base_strings_path(target_data_dir: Path) -> Path:
    """`<game>/resources/_common/dat` -> `<game>/resources/en/strings/key-value`."""
    return Path(target_data_dir).parents[1] / 'en' / 'strings' / 'key-value' / BASE_STRINGS


def mod_strings_path(source_data_dir: Path) -> Path:
    """`<mod>/resources/_common/dat` -> the mod's own key-value file."""
    root = Path(source_data_dir)
    if root.name == 'dat' and root.parent.name == '_common':
        root = root.parents[2]
    return root / STRINGS_DIR / MODDED_STRINGS


def _key_value_files(data_dir: Path) -> list[Path]:
    """Every key-value file the install around `data_dir` ships."""
    install = Path(data_dir)
    if len(install.parents) > 2 and (install.parents[2] / 'resources').is_dir():
        folder = install.parents[2] / 'resources'
        files = sorted(folder.glob('*/strings/key-value/*.txt'))
        if files:
            return files
    return sorted(base_strings_path(install).parent.glob('*.txt'))


def texts_by_id(data_dir: Path) -> dict[int, set[str]]:
    """Every text each key-value id defines, over the install's own languages.

    A reference patch level is often captured in a different language from the
    install being uplifted onto (the Pre-Chronicles reference is a Chinese
    capture), so a renumbered id is recognised by the text it holds in *some*
    language rather than by comparing two particular language files.
    """
    table: dict[int, set[str]] = {}
    for path in _key_value_files(data_dir):
        for identifier, text in load_strings(path).items():
            table.setdefault(identifier, set()).add(text)
    return table


def known_string_ids(source_data_dir: Path,
                     game_data_dir: Path | None = None) -> set[int]:
    """Every key-value id the mod and the game it runs on can resolve.

    The game ships more than one key-value file (the base one plus the campaign
    packs), and the mod's own file adds the ids its content uses. An id in
    neither is one the game draws as "NO VALUE FOR LOCSTRINGID".
    """
    ids = set(load_strings(mod_strings_path(source_data_dir)))
    ids |= set(texts_by_id(game_data_dir or source_data_dir))
    return ids


def moved_string_ids(reference: dict[int, set[str]],
                     current: dict[int, set[str]]) -> dict[int, int]:
    """Map each id whose text this game defines somewhere else.

    A patch renumbers key-value ids, and a mod that names one of them points at
    text that no longer exists. An id maps here only when every text it held on
    the reference patch level is now defined by *one* id on this one, so a
    string that is ambiguous or that several ids share is never re-pointed.
    """
    homes: dict[str, set[int]] = {}
    for identifier, texts in current.items():
        for text in texts:
            homes.setdefault(text, set()).add(identifier)
    moved: dict[int, int] = {}
    for identifier, texts in reference.items():
        found: set[int] = set()
        for text in texts:
            found |= homes.get(text, set())
        if len(found) == 1:
            moved[identifier] = found.pop()
    return moved


def load_strings(path: Path) -> dict[int, str]:
    """Read an `id "text"` key-value file into a table."""
    table: dict[int, str] = {}
    path = Path(path)
    if not path.is_file():
        return table
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        head, _, tail = line.strip().partition(' ')
        if head.isdigit():
            table[int(head)] = tail.strip().strip('"')
    return table


def slot_name_overrides(source_civs: list[dict], slot_trees: dict[str, str],
                        mod_strings: dict[int, str],
                        base_by_tree: dict[str, dict],
                        slot_sources_by_tree: dict[str, list[dict]] | None = None,
                        base_strings: dict[int, str] | None = None,
                        target_civs_by_index: list[dict] | None = None,
                        ) -> tuple[dict[int, str], list[str]]:
    """Work out which *vanilla* civ name and description ids must be redefined.

    The current game names a civilization from the vanilla civ whose tech tree
    it occupies, so a mod's own `name_string_id` is never consulted. Renaming a
    civilization therefore means redefining the name string of the slot:
    `BERBERS-CIV` -> string id 10297 -> "Armenians".

    The replacement text is the mod's own intended name, read from its strings
    file at whatever id it declared, so no name is invented here. Where the
    mod's file does not define its own name id at all (Gaia, whose name is the
    same in every dataset), the game's own text for that id is written
    explicitly instead: same string as before, but the output file then defines
    every id it relies on. Messages starting with `note:` are informational.

    The tech-tree description is read from the slot the same way, and a mod's
    `civilizations.json` may not carry `tech_tree_description_string_id` at all
    (Rome at War's does not): its descriptions sit at the id the game numbers
    by *civilization index*, so every civilization ends up showing the text of
    whichever one holds that index now. The mod's own text for the
    civilization at index `i` is read from the id the game's civ at that index
    declares, and written onto the slot's description id.

    Ids the modes bring are only claimed where the base data leaves them free:
    a mode may reuse a base id for a different civilization, and the base data
    is what the mod's own civilization list is read from.
    """
    # One string id can mean one thing in the base data and another in a mode.
    # Chronicles' Pompeii dataset gives its Persian civilization the very id
    # the base game gives the Saracens' description (120158), and Rome at War
    # has a civilization on each - so a mode's numbering must never displace an
    # id the base data's own slot reads, or the Persian text lands on the
    # Saracens slot and one of the two civilizations shows the other's
    # description. Base ids are claimed first; a mode id that names one of them
    # is dropped and reported, because the id cannot hold two texts at once.
    overrides: dict[int, str] = {}
    problems: list[str] = []
    base_claims: list[tuple[int, str, str]] = []
    mode_claims: list[tuple[int, str, str]] = []

    def string_ids(entries: list[dict], field: str) -> list[int]:
        found: list[int] = []
        for candidate in entries:
            identifier = candidate.get(field)
            if isinstance(identifier, int) and identifier not in found:
                found.append(identifier)
        return found

    def offer(into: list[tuple[int, str, str]], identifiers: list[int],
              value: str, who: str) -> None:
        for identifier in identifiers:
            into.append((identifier, value, who))

    for index, entry in enumerate(source_civs):
        tree = entry.get('tech_tree_name')
        if not tree:
            continue
        slot = base_by_tree.get(tree)
        if slot is None:
            problems.append(
                f'{entry.get("internal_name")}: no vanilla civ uses tech tree '
                f'{tree!r}, so there is no name string to redefine')
            continue
        who = str(entry.get('internal_name')
                  or entry.get('data_name') or f'civilization {index}')
        wanted = mod_strings.get(entry.get('name_string_id'))
        if not wanted and base_strings:
            wanted = base_strings.get(entry.get('name_string_id'))
            if wanted:
                problems.append(
                    f'note: {entry.get("internal_name")}: its own strings file '
                    f'does not define name id {entry.get("name_string_id")}, so '
                    f'the game\'s own text {wanted!r} is written explicitly')
        if not wanted:
            problems.append(
                f'{entry.get("internal_name")}: its own strings file does not '
                f'define name id {entry.get("name_string_id")}')
            continue
        # Redefine the name on *every* dataset that defines this slot: the base
        # data and each mode, which may use different ids for the same civ.
        sources = list((slot_sources_by_tree or {}).get(tree, []))
        base_ids = string_ids([slot], 'name_string_id')
        all_ids = string_ids(([slot] if slot else []) + sources, 'name_string_id')
        if not all_ids:
            problems.append(
                f'{entry.get("internal_name")}: no name_string_id on any '
                f'dataset defining tech tree {tree!r}')
            continue
        offer(base_claims, base_ids, wanted, who)
        offer(mode_claims, [i for i in all_ids if i not in base_ids], wanted, who)
        # --- the tech-tree description, read from the same slot ----------
        own = None
        if target_civs_by_index and index < len(target_civs_by_index):
            own = target_civs_by_index[index].get(
                'tech_tree_description_string_id')
        description = mod_strings.get(own) if isinstance(own, int) else None
        if description is None:
            if target_civs_by_index is not None:
                problems.append(
                    f'note: {entry.get("internal_name")}: its own strings file '
                    f'does not define the tech-tree description id for its '
                    f'index ({own}), so the slot keeps the game\'s text')
            continue
        base_desc = string_ids([slot], 'tech_tree_description_string_id')
        all_desc = string_ids(([slot] if slot else []) + sources,
                              'tech_tree_description_string_id')
        offer(base_claims, base_desc, description, who)
        offer(mode_claims, [i for i in all_desc if i not in base_desc],
              description, who)

    claimed: dict[int, str] = {}
    for identifier, value, who in base_claims:
        owner = claimed.get(identifier)
        if owner is not None and owner != who:
            problems.append(
                f'{who}: string id {identifier} is also read by {owner}\'s '
                f'slot, so only one of the two can be shown')
            continue
        claimed[identifier] = who
        overrides[identifier] = value
    for identifier, value, who in mode_claims:
        owner = claimed.get(identifier)
        if owner is not None and owner != who:
            problems.append(
                f'note: {who}: a mode dataset gives string id {identifier} to '
                f'this civilization, but the base game reads it for {owner}, '
                f'so {owner}\'s text is kept')
            continue
        claimed[identifier] = who
        overrides[identifier] = value
    return overrides, problems


def merge_strings(text: str, overrides: dict[int, str]) -> tuple[str, int]:
    """Merge `id "text"` overrides into a key-value string file."""
    lines = text.replace('\r\n', '\n').split('\n')
    index_of: dict[int, int] = {}
    for position, line in enumerate(lines):
        head = line.strip().split(' ')[0]
        if head.isdigit():
            index_of[int(head)] = position
    changed = 0
    appended: list[str] = []
    for identifier, value in sorted(overrides.items()):
        entry = f'{identifier} "{value}"'
        if identifier in index_of:
            if lines[index_of[identifier]] != entry:
                lines[index_of[identifier]] = entry
                changed += 1
        else:
            appended.append(entry)
            changed += 1
    if appended:
        lines.extend(['', '// added by aoe2-uplift: vanilla civ names the mod '
                          'reuses'])
        lines.extend(appended)
    return '\r\n'.join(lines), changed


# -- end-to-end processing ---------------------------------------------


@dataclass
class SideDataResult:
    written: list[str] = field(default_factory=list)
    #: file name -> number of IDs rewritten
    remapped: dict[str, int] = field(default_factory=dict)
    #: old tech tree name -> vanilla name the civilization had to adopt
    tech_tree_renames: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [f'layouts: {note}' for note in self.notes]
        if self.tech_tree_renames:
            lines.append(f'  {len(self.tech_tree_renames)} civilization tech '
                         f'trees re-aliased to their vanilla slot name')
        for name in self.written:
            count = self.remapped.get(name, 0)
            lines.append(f'  wrote {name:<34} {count:>6} IDs rewritten')
        for problem in self.problems:
            lines.append(f'  PROBLEM {problem}')
        return '\n'.join(lines)


def process(source_dir: Path, target_dir: Path, out_dir: Path,
            space_maps: dict[str, dict[int, int]],
            layout: str | None = None,
            stale_ids: dict[str, set[int]] | None = None) -> SideDataResult:
    """Rewrite a mod's JSON side data for a new patch level."""
    result = SideDataResult()
    stale_ids = stale_ids or {}
    source_layout = detect_layout(source_dir)
    target_layout = detect_layout(target_dir)
    result.notes.append(
        f'source={source_layout.describe()} target={target_layout.describe()}')
    chosen = layout or (target_layout.kind
                        if target_layout.kind != 'none' else source_layout.kind)
    if chosen == 'none':
        result.problems.append('no tech-tree data found in source or target')
        return result
    result.notes.append(f'output={chosen}')

    # --- civilization identity ----------------------------------------
    # The game resolves a civilization by its tech tree name and only knows
    # the vanilla ones, so a mod reusing vanilla slots must keep the vanilla
    # tree name and take its display name from name_string_id.
    slot_trees: dict[str, str] = {}
    target_civs = load(target_dir, 'civilizations.json')
    if target_civs is not None:
        slot_trees = vanilla_slot_trees(target_civs.document)
    source_civs = load(source_dir, 'civilizations.json')
    renames: dict[str, str] = {}
    if source_civs is not None and slot_trees:
        renames, problems = realign_tech_tree_names(
            source_civs.document['civilization_list'], slot_trees)
        for problem in problems:
            result.problems.append(f'civilizations.json: {problem}')
        if renames:
            result.tech_tree_renames = renames
            result.notes.append(
                f're-aliased {len(renames)} civilization tech trees onto the '
                f'vanilla name of the slot they occupy')
    elif source_civs is not None:
        result.problems.append(
            'civilizations.json: no slot table available from the target, so '
            'tech tree names were left as the mod wrote them')

    # Which era sets the mod's own civilizations use: the era data of those
    # sets describes the mod's civilizations, so the game's alone cannot.
    used_eras: set[str] = set()
    if source_civs is not None:
        for civ in source_civs.document.get('civilization_list') or []:
            era = civ.get('era') if isinstance(civ, dict) else None
            if isinstance(era, str) and era:
                used_eras.add(era)

    # --- tech trees, converting layout if needed -----------------------
    civ_documents: dict[str, dict] = {}
    if source_layout.kind == 'per_civ':
        for path in source_layout.per_civ:
            name = f'{CIV_TECH_TREE_DIR}/{path.name}'
            document, issues = load_json(path)
            report_issues(name, issues, result)
            civ_documents[path.stem] = document
    elif source_layout.kind == 'monolithic':
        document, issues = load_json(source_layout.monolithic)
        report_issues('civTechTrees.json', issues, result)
        civ_documents = split_civ_tech_trees(document)
        if chosen == 'per_civ':
            result.notes.append('converting the monolithic tech tree into '
                                f'{CIV_TECH_TREE_DIR}/, one file per civilization')

    if renames:
        civ_documents = apply_tree_renames(civ_documents, renames)

    if not civ_documents:
        result.problems.append('no civilization tech-tree documents were read')

    if chosen == 'per_civ':
        # Remap each civilization's document on its own so the report shows a
        # real rewritten-ID count per file rather than one lumped total.
        folder = out_dir / CIV_TECH_TREE_DIR
        for civ_id, document in civ_documents.items():
            name = f'{CIV_TECH_TREE_DIR}/{civ_tech_tree_filename(civ_id)}'
            result.remapped[name] = remap_document(
                document, keys_for(name), space_maps)
            path = write_document(document, folder / civ_tech_tree_filename(civ_id))
            result.written.append(name)
    else:
        merged = merge_civ_tech_trees(civ_documents)
        result.remapped['civTechTrees.json'] = remap_document(
            merged, keys_for('civTechTrees.json'), space_maps)
        path = write_document(merged, out_dir / 'civTechTrees.json')
        result.written.append(path.name)

    # --- the remaining side-data files ---------------------------------
    for name, key_refs in KEY_REFS.items():
        if name in ('civTechTrees.json', 'CivTechTrees/*.json'):
            continue
        if name == 'civilizations.json':
            # Already loaded and re-aligned above; write that document rather
            # than re-reading the file and losing the change.
            if source_civs is None:
                continue
            report_issues(name, source_civs.issues, result)
            result.remapped[name] = remap_document(
                source_civs.document, key_refs, space_maps)
            write_document(source_civs.document, out_dir / name)
            result.written.append(name)
            continue
        loaded = load(source_dir, name)
        if loaded is None:
            game_owned = GAME_OWNED_SIDE_DATA.get(name)
            if game_owned is None:
                continue
            # The mod does not ship this file, so the game's copy applies to
            # the mod's data. Take the game's, prune what the uplift replaced,
            # and write it only if anything had to go: the file stays the
            # game's, and a build that changed nothing leaves it alone.
            loaded = load(target_dir, name)
            if loaded is None:
                continue
            pruned, notes = (prune_eras(loaded.document, used_eras,
                                        stale_ids.get('tech', set()))
                             if name == 'eras.json'
                             else prune_replacements(
                                 loaded.document,
                                 stale_ids.get('unit', set())))
            if not pruned:
                continue
            result.notes.extend(notes)
            write_document(loaded.document, out_dir / name)
            result.written.append(name)
            result.remapped[name] = 0
            continue
        report_issues(name, loaded.issues, result)
        result.remapped[name] = remap_document(loaded.document, key_refs, space_maps)
        if name == 'unitlines.json':
            game_document = load(target_dir, name)
            if game_document is not None:
                filled, renumbered = carry_game_unit_lines(
                    loaded.document, game_document.document, key_refs,
                    space_maps)
                if filled:
                    result.notes.append(
                        f'unitlines.json: added {filled} of the game\'s unit '
                        f'lines, whose identifiers the game\'s own AI names '
                        f'and an undefined one is a parse error'
                        + (f'; {renumbered} took a free LineID because the '
                           f'game\'s id was already in use here'
                           if renumbered else ''))
            moved, dropped = deduplicate_unit_line_ids(
                loaded.document, game_document.document
                if game_document is not None else None)
            if moved or dropped:
                result.notes.append(
                    f'unitlines.json: {moved} line(s) moved to a free LineID '
                    f'and {dropped} verbatim repetition(s) dropped, so no two '
                    f'lines share an id; the id the game assigns to an '
                    f'identifier stays with it')
        write_document(loaded.document, out_dir / name)
        result.written.append(name)

    for name in UNSUPPORTED_FILES:
        if (source_dir / name).is_file():
            result.problems.append(
                f'{name} is present but this tool does not rewrite it yet; '
                'its unit references will be stale')
    return result
