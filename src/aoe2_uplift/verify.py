"""Structural checks on a DAT, run before and after an uplift.

These catch the failure modes that are otherwise invisible until the game
misbehaves: references pointing outside their array, self-index fields that no
longer match their position, and duplicate claims on one destination ID.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from genieutils.datfile import DatFile

from aoe2_uplift import refs, spaces
from aoe2_uplift import identity


#: Unit types where AoE2:DE permits `terrain_restriction = -1`.
#: Vanilla VER 8.9 uses `-1` exclusively on `type=20` Animated trail sprites
#: (`Trail Smoke`, `Trail Smoke (Fire)`, `Trail Poison`, `Trail Rope`).
#: Other types (in particular `type=80` buildings) hit `AoE2DE_s+0x12512f1`,
#: which sign-extends `terrain_restriction` and indexes `terrain_restrictions[-1]`
#: out of bounds without a `< 0` check, crashing at `AoE2DE_s+0x14eb06c`.
NEGATIVE_RESTRICTION_ALLOWED_TYPES = frozenset({20})


@dataclass
class VerifyReport:
    #: (space, field path prefix) -> out-of-range occurrences.
    out_of_range: Counter = field(default_factory=Counter)
    #: Values below -1 in a declared reference field. The engine treats these
    #: as sentinels rather than IDs (base data uses e.g. terrain_id = -32), so
    #: they are reported for review but are not failures.
    negative_sentinels: Counter = field(default_factory=Counter)
    #: Examples for each out-of-range group, for readable reporting.
    examples: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    #: space -> indices whose self-index fields do not match.
    self_index: dict[str, list[int]] = field(default_factory=dict)
    #: Civilizations whose tech-tree or team-bonus effect is missing or too
    #: small to be one: [{'civ', 'field', 'id', 'problem'}].
    civ_effects: list[dict] = field(default_factory=list)
    #: Unit slots where non-empty civilization records disagree on `Unit.type`
    #: (e.g. Gaia EyeCandy `type=10` paired with playable Building `type=80`).
    #: Causes an immediate Scenario Editor crash on load in AoE2:DE.
    unit_type_mismatches: list[dict] = field(default_factory=list)
    #: Non-empty when `terrains_used_1` (restriction-row width) disagrees with
    #: `terrain_block.terrains_used_2`. Desynchronised terrain counts crash the
    #: engine when a map renders tiles on carried terrain slots >= terrains_used_2.
    terrain_count_mismatch: str | None = None
    #: Unit slots with `terrain_restriction < 0` on a `Unit.type` outside
    #: `NEGATIVE_RESTRICTION_ALLOWED_TYPES`. Crashes modern AoE2:DE when the
    #: engine indexes `terrain_restrictions[-1]` without bounds checking.
    negative_restrictions: list[dict] = field(default_factory=list)
    refs_checked: int = 0

    @property
    def ok(self) -> bool:
        return (not self.out_of_range and not self.self_index
                and not self.unit_type_mismatches
                and self.terrain_count_mismatch is None
                and not self.negative_restrictions)

    def summary(self, limit: int = 8) -> str:
        lines = [f'references checked: {self.refs_checked}']
        if self.self_index:
            for space, indices in self.self_index.items():
                lines.append(f'{space}: {len(indices)} entries with a stale '
                             f'self-index field, e.g. {indices[:limit]}')
        else:
            lines.append('self-index invariants: OK')
        if self.unit_type_mismatches:
            lines.append(f'cross-civ unit type mismatches: '
                         f'{len(self.unit_type_mismatches)}')
            for entry in self.unit_type_mismatches[:limit]:
                parts = ', '.join(
                    f'type={unit_type} ({info["example_name"]!r} x{info["count"]})'
                    for unit_type, info in sorted(entry['types'].items()))
                lines.append(f'  slot {entry["slot"]}: {parts}')
        else:
            lines.append('cross-civ unit types: OK')
        if self.terrain_count_mismatch:
            lines.append(f'terrain count mismatch: {self.terrain_count_mismatch}')
        else:
            lines.append('terrain counts: OK')
        if self.negative_restrictions:
            lines.append(
                f'negative terrain restrictions on non-Animated units: '
                f'{len(self.negative_restrictions)} slot(s)')
            for entry in self.negative_restrictions[:limit]:
                lines.append(
                    f'  slot {entry["slot"]} ({entry["example_name"]!r}, '
                    f'type={entry["type"]}): tr={entry["terrain_restriction"]} '
                    f'x{entry["civ_count"]}')
        else:
            lines.append('negative terrain restrictions: OK')
        if not self.out_of_range:
            lines.append('reference ranges: OK')
        else:
            lines.append(f'out-of-range references: {sum(self.out_of_range.values())} '
                         f'across {len(self.out_of_range)} fields')
            for (space, where), count in self.out_of_range.most_common(limit):
                sample = ', '.join(self.examples.get((space, where), [])[:3])
                lines.append(f'  {space:<18} {where:<40} x{count:<6} e.g. {sample}')
        if self.negative_sentinels:
            total = sum(self.negative_sentinels.values())
            lines.append(f'negative sentinel values: {total} '
                         '(treated as non-references)')
            for (space, where), count in self.negative_sentinels.most_common(limit):
                lines.append(f'  {space:<18} {where:<40} x{count}')
        for entry in self.civ_effects:
            lines.append(f'  {entry["civ"]}: {entry["field"]}={entry["id"]} '
                         f'- {entry["problem"]}')
        return '\n'.join(lines)


def civ_effect_indexes(dat: DatFile, *, minimum_tree_commands: int = 3) -> list[dict]:
    """Civilizations whose effect index is out of range or points at nothing much.

    `Civ.tech_tree_id` and `Civ.team_bonus_id` index the *effects* table, and
    the effect each names is the civilization's whole tech tree or team bonus.
    An id past the end of the table, or a *tech tree* that lands on an effect
    with almost nothing in it, is the difference between "this civilization
    cannot be read from this data" and "this civilization is not in scope", and
    it is worth naming rather than clamping or skipping: a remap that moves the
    wrong table's ids leaves the value *in range* often enough that nothing else
    complains.

    Only the tree is judged by size, and only from three commands up. Measured
    across the game's data and both Rome at War data sets: every playable civ's
    tree effect has at least 18 commands (Gaia's is empty - a civilization with
    no tree at all, which is not reported), while team-bonus effects run from 0
    to a handful, so a small team bonus says nothing.
    """
    problems: list[dict] = []
    effects = dat.effects
    for index, civ in enumerate(dat.civs):
        if getattr(civ, 'player_type', 1) != 1:
            continue
        for field in ('tech_tree_id', 'team_bonus_id'):
            wanted = getattr(civ, field, None)
            if wanted is None or wanted < 0:
                continue
            if wanted >= len(effects) or effects[wanted] is None:
                problems.append({
                    'civ': civ.name, 'created': index, 'field': field,
                    'id': wanted,
                    'problem': f'past the end of the effects table '
                               f'({len(effects)} entries)'})
                continue
            commands = len(effects[wanted].effect_commands or [])
            if field == 'tech_tree_id' and 0 < commands < minimum_tree_commands:
                problems.append({
                    'civ': civ.name, 'created': index, 'field': field,
                    'id': wanted,
                    'problem': f'the effect at that id has {commands} '
                               f'command(s)'})
    return problems


def cross_civ_unit_type_mismatches(dat: DatFile) -> list[dict]:
    """Unit slots where two non-empty civilizations disagree on `Unit.type`.

    AoE2:DE assumes every civilization's copy of a unit ID shares one `Unit.type`
    (subclass struct layout). Mixing e.g. a Gaia-only EyeCandy (`type=10`) with
    playable civilizations' Building (`type=80`) at the same slot causes an
    immediate Scenario Editor load crash (`c0000005` at `AoE2DE_s+0x12690c5`).
    """
    mismatches: list[dict] = []
    civs = getattr(dat, 'civs', ())
    limit = max((len(civ.units) for civ in civs), default=0)
    for slot in range(limit):
        by_type: dict[int, list[tuple[int, str]]] = {}
        for civ_index, civ in enumerate(civs):
            if slot >= len(civ.units):
                continue
            unit = civ.units[slot]
            if unit is None:
                continue
            unit_type = getattr(unit, 'type', None)
            if unit_type is None:
                continue
            by_type.setdefault(unit_type, []).append(
                (civ_index, str(getattr(unit, 'name', ''))))
        if len(by_type) > 1:
            mismatches.append({
                'slot': slot,
                'types': {
                    unit_type: {
                        'count': len(items),
                        'example_civ': items[0][0],
                        'example_name': items[0][1],
                    }
                    for unit_type, items in sorted(by_type.items())
                },
            })
    return mismatches


def negative_terrain_restrictions(dat: DatFile) -> list[dict]:
    """Find unit slots with `terrain_restriction < 0` on unsafe `Unit.type`s.

    Modern AoE2:DE (`AoE2DE_s+0x12512f1`) indexes `terrain_restrictions[tr]`
    as a signed int16 without checking `tr >= 0` when building an object's
    passability layer. Only `type=20` (Animated trail sprites) use `-1` in
    vanilla VER 8.9; any `type=80` building or other non-Animated unit with
    `tr < 0` performs an out-of-bounds read before `terrain_restrictions[0]`.
    """
    civs = getattr(dat, 'civs', None) or ()
    by_slot: dict[int, dict] = {}
    for civ in civs:
        for slot, unit in enumerate(getattr(civ, 'units', None) or ()):
            if unit is None:
                continue
            row = getattr(unit, 'terrain_restriction', None)
            unit_type = getattr(unit, 'type', None)
            if (not isinstance(row, int) or row >= 0
                    or unit_type in NEGATIVE_RESTRICTION_ALLOWED_TYPES):
                continue
            entry = by_slot.get(slot)
            if entry is None:
                by_slot[slot] = {
                    'slot': slot,
                    'type': unit_type,
                    'terrain_restriction': row,
                    'example_name': getattr(unit, 'name', ''),
                    'civ_count': 1,
                }
            else:
                entry['civ_count'] += 1
    return [by_slot[slot] for slot in sorted(by_slot)]


def _field_key(path: str) -> str:
    """Collapse an indexed path to `container.field` for readable grouping."""
    parts = re.sub(r'\[\d+\]', '', path).split('.')
    if len(parts) == 1:
        return parts[0]
    return '.'.join(parts[-2:])


def verify_dat(dat: DatFile, *, collect_examples: int = 3) -> VerifyReport:
    report = VerifyReport()
    lengths = spaces.space_lengths(dat)

    for ref in refs.iter_refs(dat):
        report.refs_checked += 1
        value = ref.value
        if not isinstance(value, int):
            continue
        limit = lengths.get(ref.space, 0)
        if value < -1:
            report.negative_sentinels[(ref.space, _field_key(ref.path))] += 1
            continue
        if value >= limit:
            key = (ref.space, _field_key(ref.path))
            report.out_of_range[key] += 1
            bucket = report.examples.setdefault(key, [])
            if len(bucket) < collect_examples:
                bucket.append(f'{ref.path}={value}')

    for space_name, field_names in spaces.SELF_INDEX_FIELDS.items():
        bad: list[int] = []
        for container in spaces.get(space_name).containers(dat):
            for index, entry in enumerate(container):
                if entry is None:
                    continue
                if any(getattr(entry, name, index) != index for name in field_names):
                    bad.append(index)
        if bad:
            report.self_index[space_name] = bad
    report.civ_effects = civ_effect_indexes(dat)
    report.unit_type_mismatches = cross_civ_unit_type_mismatches(dat)
    report.negative_restrictions = negative_terrain_restrictions(dat)
    restrictions = getattr(dat, 'terrain_restrictions', None) or ()
    terrain_block = getattr(dat, 'terrain_block', None)
    if restrictions and terrain_block is not None and hasattr(terrain_block, 'terrains_used_2'):
        used1 = len(restrictions[0].passable_buildable_dmg_multiplier)
        used2 = terrain_block.terrains_used_2
        if used1 != used2:
            report.terrain_count_mismatch = (
                f'terrains_used_1 ({used1}) != terrain_block.terrains_used_2 ({used2})'
            )
    return report


@dataclass
class LostContent:
    """Entries a data set has that another no longer does, per ID space."""

    #: space -> [(identity, one example index)] for what went missing.
    missing: dict[str, list[tuple[tuple, int]]] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(len(items) for items in self.missing.values())

    def summary(self, limit: int = 8) -> str:
        if not self.total:
            return 'content kept: every entry of the compared data set is there'
        lines = [f'content LOST: {self.total} entries across '
                 f'{len(self.missing)} spaces']
        for space, items in sorted(self.missing.items(),
                                   key=lambda item: -len(item[1])):
            sample = ', '.join(f'{key[0] if key else "?"} [{index}]'
                               for key, index in items[:limit])
            lines.append(f'  {space:<18} {len(items):<6} e.g. {sample}')
        return '\n'.join(lines)


def content_snapshot(dat: DatFile, *,
                     skip: tuple[str, ...] = ()) -> dict[str, dict[tuple, int]]:
    """Every entry of every ID space, by identity.

    Taken *before* a build, because a build mutates the data it lifts onto: the
    arrays are edited in place, so the only honest way to ask "is the patch's
    content still here?" afterwards is to have written down what was here
    first. The index recorded is the ID an entry sits at - the first table that
    has it, for a space spread over several (one unit table per civilization).
    """
    snapshot: dict[str, dict[tuple, int]] = {}
    for name in spaces.SPACES:
        if name in skip or name not in identity.KEY_FUNCTIONS:
            continue
        seen: dict[tuple, int] = {}
        for container in spaces.get(name).containers(dat):
            for index, entry in enumerate(container):
                if entry is not None:
                    seen.setdefault(identity.key_for(name, entry), index)
        snapshot[name] = seen
    return snapshot


def lost_since(snapshot: dict[str, dict[tuple, int]], dat: DatFile,
               *, skip: tuple[str, ...] = (),
               in_place: bool = False) -> LostContent:
    """What a snapshot still has and `dat` no longer does, by identity.

    This is the check a *file* has to pass beyond looking consistent: an uplift
    that only walks its own spaces can leave an entry out without any reference
    going out of range - it is simply gone, and the game notices when something
    addresses it by ID (a map placing a tree, a neutral animal, a unit the patch
    added). Counted per identity, not per index: an entry that moved is not
    lost, and an entry that stayed with different stats is not either.

    A space the plan hands to the mod (`skip`) owns its array by decision, so
    its entries are expected to differ.

    `in_place` asks the stricter question: is the entry still at the ID the game
    addresses it by? An entry that merely moved is not lost for a space read
    through references, but content addressed by absolute ID - a tree a map
    places, a unit a scenario spawns - has to be where it was.
    """
    report = LostContent()
    for name, wanted in snapshot.items():
        if name in skip:
            continue
        present = set()
        for entry in entries_of(dat, name):
            if entry is not None:
                present.add(identity.key_for(name, entry))
        if in_place:
            containers = spaces.get(name).containers(dat)
            missing = [(key, index) for key, index in wanted.items()
                       if not any(
                           index < len(container) and container[index] is not None
                           and identity.key_for(name, container[index]) == key
                           for container in containers)]
        else:
            missing = [(key, index) for key, index in wanted.items()
                       if key not in present]
        if missing:
            report.missing[name] = missing
    return report


def entries_indexed(dat: DatFile, space: str) -> list:
    """One array of a space, indexed the way the game addresses an entry."""
    containers = spaces.get(space).containers(dat)
    return list(containers[0]) if containers else []


def index_identities(dat: DatFile, space: str) -> dict[int, tuple]:
    """What sits at each ID of a space, by identity.

    Taken *before* a build for the files that name IDs the uplift may replace -
    the era lists and the object replacement table - so a later comparison can
    say which IDs no longer hold the patch's own entry. An ID counts as holding
    the entry if any table of the space has it (units live in one table per
    civilization).
    """
    seen: dict[int, tuple] = {}
    if space not in identity.KEY_FUNCTIONS:
        return seen
    for container in spaces.get(space).containers(dat):
        for index, entry in enumerate(container):
            if entry is not None:
                seen.setdefault(index, identity.key_for(space, entry))
    return seen


def entries_of(dat: DatFile, space: str) -> list:
    """Every container of a space, flattened for the unit-table case."""
    description = spaces.get(space)
    containers = description.containers(dat)
    if space == 'unit':
        # One table per civilization: a unit counts as present if any has it.
        return [entry for container in containers for entry in container]
    return list(containers[0]) if containers else []
