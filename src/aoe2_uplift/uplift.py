"""Build an uplifted data set by re-placing a mod's content on a new patch.

The output skeleton is the *target* (new) data, so everything the patch added —
new fields, new units, new tech-tree data — survives. The mod's own entries are
placed on top at the IDs the plan assigns them, with every internal reference
rewritten through the same ID mappings.

Four rules are encoded here because getting them wrong corrupts a mod silently:

* A space the mod owns is **permuted**, not overlaid. When the mod owns an
  array, the source and destination are the same list, so writing entries to
  their new slots without clearing first would leave every moved entry in two
  places at once.
* The legacy unit-command table (`unit_headers`) is indexed by unit ID, so it
  follows the *unit* mapping instead of being aligned on its own.
* Self-index fields (`Unit.id`, `copy_id`, `base_id`, `Graphic.id`,
  `Sound.id`) must keep matching their array position, so they are rewritten
  from the destination index.
* References are rewritten only inside entries moved from the source. Entries
  inherited from the target are already expressed in the target's ID space, and
  running an old-to-new map over them could alias them onto something else.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path

from genieutils.datfile import DatFile

from aoe2_uplift import jsondata, lineage, refs, spaces
from aoe2_uplift import identity
from aoe2_uplift.dataset import Dataset
from aoe2_uplift.jsondata import TechTreeMap
from aoe2_uplift.plan import Plan, ResolvedSpace


@dataclass
class SpaceOutcome:
    space: str
    policy: str
    placed: int = 0
    inherited: int = 0
    dropped: int = 0
    inferred: int = 0
    #: Entries with no assigned ID that were held at their current slot.
    kept_in_place: list[int] = field(default_factory=list)
    #: Empty slots added so the array spans every assigned ID.
    padded: int = 0
    #: Target IDs more than one source entry claimed (first claim wins).
    collisions: list[int] = field(default_factory=list)
    #: Source IDs whose assigned target ID falls outside the destination array.
    overflowing: list[int] = field(default_factory=list)
    #: Source IDs that hold data but ended up with nowhere to go.
    unplaced: list[int] = field(default_factory=list)
    #: Source IDs the author pinned whose slot could not be claimed.
    pinned_failed: list[int] = field(default_factory=list)
    #: Source IDs moved off a slot the patch introduced content at, so the
    #: patch's own entry keeps the ID the game (and its maps) address it by.
    displaced: list[int] = field(default_factory=list)

    def summary(self) -> str:
        return (f'{self.space:<18} policy={self.policy:<7} placed={self.placed:<7} '
                f'inherited={self.inherited:<7} dropped={self.dropped:<5} '
                f'kept={len(self.kept_in_place):<5} padded={self.padded:<5} '
                f'collisions={len(self.collisions)} '
                f'overflow={len(self.overflowing)} unplaced={len(self.unplaced)} '
                f'displaced={len(self.displaced)}')


@dataclass
class UpliftReport:
    outcomes: dict[str, SpaceOutcome] = field(default_factory=dict)
    remapped_refs: int = 0
    self_index_fixed: int = 0
    #: Technologies whose `civ` index named a civilization the mod does not
    #: have and was therefore made unreachable: `civ` set to -1 (not
    #: civ-specific) *and* every research location removed, because -1 alone
    #: means available to all, not unavailable.
    civ_refs_neutralised: list[dict] = field(default_factory=list)
    #: Map objects (herdables, huntables, forage bushes, mines, relics, trees)
    #: whose record the mod inherited from an older patch unchanged, and which
    #: were therefore re-pointed at the patch's current record. The map scripts
    #: place these by number, so a stale record is a record the current
    #: generator may refuse to place at all.
    map_objects_modernised: list[dict] = field(default_factory=list)
    #: RaW-owned terrains the destination has no identity for, carried to the
    #: end of the destination terrain table so the identity survives. Their
    #: restriction behaviour is *not* carried in the same change: the
    #: destination's restriction vectors do not cover the new indices.
    raw_owned_terrains_carried: list[dict] = field(default_factory=list)
    #: Restriction references resolved by identity or by a generated row.
    restriction_references_resolved: list[dict] = field(default_factory=list)
    #: Non-Animated mod-owned units whose `terrain_restriction < 0` was
    #: normalised to row `0` (All) to prevent AoE2:DE out-of-bounds reads on
    #: `terrain_restrictions[-1]` (measured at `AoE2DE_s+0x14eb06c`).
    negative_restrictions_normalised: list[dict] = field(default_factory=list)
    #: Pre-VER-8.4 mod-owned units whose `Type50.garrison_firepower` (introduced
    #: in VER 8.4) was populated from the matching target record or pre-8.4
    #: class defaults so garrisoned Town Centers, Towers, Castles and Docks
    #: fire arrows as intended.
    garrison_firepower_populated: dict = field(default_factory=dict)
    #: Pre-VER-8.4 transform tasks (`action_type=125` Unpack & Attack on packed
    #: siege units, `132`/`136` Pickup/Drop Relic on Monks) whose VER 8.x
    #: target-unit and work-value fields were migrated from legacy placeholders.
    transform_tasks_migrated: dict = field(default_factory=dict)
    #: Behaviour given to the carried RaW terrains in every restriction row:
    #: the source value for rows the mod has a counterpart for, the manifest's
    #: calibrated proxy or composite policy for rows only the patch has.
    raw_owned_terrain_behavior: list[dict] = field(default_factory=list)
    #: Physical per-civilization unit ownership, emitted where the placement
    #: decided it: id-level provenance is not sufficient on its own, because 34
    #: destination slots hold a RaW record for some civilizations and the
    #: target's own record for others.
    unit_ownership: list[dict] = field(default_factory=list)
    #: Whether the RaW-owned terrain migration ran. A replica built to
    #: reproduce a historical artifact switches it off, and that is recorded
    #: here so the artifact can never be mistaken for a normal candidate.
    terrain_migration: str = 'enabled'
    #: Which ownership decision the restriction translation used. The default
    #: reads the placement's recorded decision (I-14); the only other value is
    #: a diagnostic that reproduces the historical equality-based decision so a
    #: historical artifact can be reconstructed byte for byte. The release gate
    #: rejects the diagnostic value.
    restriction_ownership: str = 'placement-provenance'
    #: Unit animation slots blanked because no mod and not the game ships the
    #: sprite file they name. The engine draws nothing for such a slot, so a
    #: herdable that alternates into one appears to vanish at random.
    animations_cleared: list[dict] = field(default_factory=list)
    #: Graphics the mod introduced whose sprite file was shipped under a
    #: slightly different name, repointed at the file that exists.
    sprites_repointed: list[dict] = field(default_factory=list)
    #: Worker task rows inherited from the patch, for content the mod has never
    #: seen (see `inherit_worker_tasks`).
    worker_tasks_inherited: dict = field(default_factory=dict)
    #: String ids taken from the patch where it moved the text the mod's entry
    #: still names (see `inherit_string_ids`).
    string_ids_inherited: dict = field(default_factory=dict)

    def summary(self) -> str:
        lines = [outcome.summary() for outcome in self.outcomes.values()]
        lines.append(f'references rewritten: {self.remapped_refs}')
        lines.append(f'self-index fields corrected: {self.self_index_fixed}')
        if self.civ_refs_neutralised:
            lines.append(f'foreign civ references neutralised: '
                         f'{len(self.civ_refs_neutralised)}')
        if self.negative_restrictions_normalised:
            lines.append(
                f'negative terrain restrictions normalised to 0 (All): '
                f'{len(self.negative_restrictions_normalised)} slot(s)')
        if self.garrison_firepower_populated.get('records'):
            gf = self.garrison_firepower_populated
            lines.append(
                f'garrison_firepower populated (VER <8.4 -> >=8.4): '
                f'{gf["units"]} unit slot(s) ({gf["records"]} records; '
                f'{gf["from_target"]} from target, '
                f'{gf["from_class_default"]} from class defaults)')
        if self.worker_tasks_inherited.get('rows'):
            inherited = self.worker_tasks_inherited
            lines.append(
                f'worker task rows inherited from the patch: '
                f'{inherited["rows"]} rows over {inherited["units"]} unit ids '
                f'(targets {inherited.get("targets", [])[:8]})')
        if self.string_ids_inherited.get('fields'):
            taken = self.string_ids_inherited
            lines.append(
                f'string ids inherited from the patch: {taken["fields"]} '
                f'fields over {taken["entries"]} entries')
        return '\n'.join(lines)

    @property
    def has_problems(self) -> bool:
        return any(outcome.collisions or outcome.overflowing or outcome.unplaced
                   for outcome in self.outcomes.values())

    def problems(self) -> list[str]:
        messages: list[str] = []
        for name, outcome in self.outcomes.items():
            if outcome.pinned_failed:
                messages.append(
                    f'{name}: the plan pinned {outcome.pinned_failed[:8]} to slots '
                    f'that could not be claimed, so those entries are unplaced and '
                    f'no reference was rewritten to the pinned id')
            if outcome.collisions:
                messages.append(f'{name}: {len(outcome.collisions)} collisions '
                                f'(first claim wins), e.g. {outcome.collisions[:8]}')
            if outcome.overflowing:
                messages.append(f'{name}: {len(outcome.overflowing)} entries '
                                f'assigned past the end of the array, '
                                f'e.g. {outcome.overflowing[:8]}')
            if outcome.unplaced:
                messages.append(f'{name}: {len(outcome.unplaced)} source entries '
                                f'have no destination ID, e.g. {outcome.unplaced[:8]}')
        return messages


class UpliftContext:
    """A source mod and a target patch level, with their cross-version lineage.

    When the base game data the mod was built against is supplied, lineage is
    computed between two *real* game versions and every placement is exact,
    rather than being inferred from the mod's own contents.

    Building an uplift mutates the target's in-memory data and adopts objects
    from the source, so create one context per run and do not reuse it.
    """

    def __init__(self, source: Dataset, target: Dataset,
                 base: Dataset | None = None):
        self.source = source
        self.target = target
        self.base = base if base is not None else source
        self.based_on_supplied_base = base is not None
        self.lineages = {
            name: lineage.compute(name, self.base.entries(name),
                                  target.entries(name))
            for name in spaces.SPACES
        }

    @classmethod
    def create(cls, source_path: Path | str, target_path: Path | str,
               base_path: Path | str | None = None) -> 'UpliftContext':
        base = Dataset.load(base_path) if base_path else None
        return cls(Dataset.load(source_path), Dataset.load(target_path), base)

    def proposed_plan(self) -> Plan:
        return Plan.blank(source=str(self.source.data_dir),
                          target=str(self.target.data_dir),
                          base=str(self.base.data_dir)
                          if self.based_on_supplied_base else '')

    def base_agreement(self, space: str = 'unit', sample: int = 400) -> float:
        """How much of the base this mod still contains, as a rough sanity check.

        A mod that does not contain the base it claims to be built on produces
        a lineage that cannot be applied meaningfully, so say so rather than
        placing entries by a mapping that does not apply to them.
        """
        from aoe2_uplift.identity import key_for

        base_entries = self.base.entries(space)
        source_keys = {key_for(space, entry) for entry in self.source.entries(space)
                       if entry is not None}
        step = max(1, len(base_entries) // sample)
        checked = [entry for index, entry in enumerate(base_entries)
                   if index % step == 0 and entry is not None]
        if not checked:
            return 0.0
        found = sum(1 for entry in checked
                    if key_for(space, entry) in source_keys)
        return found / len(checked)

    def lineage_summary(self) -> str:
        return '\n'.join(result.summary() for result in self.lineages.values())


def _place_onto_target(destination: list, source: list, mapping: dict[int, int],
                       allows_empty: bool,
                       dropped: frozenset = frozenset(),
                       keep_unmapped: bool = True,
                       priority: frozenset = frozenset(),
                       slots: dict[int, int] | None = None) -> tuple:
    """Copy source entries into an array the target owns, at mapped IDs.

    Slots nothing was placed into keep the patch's own entries, which is how a
    mod inherits content the patch added.

    A source entry the lineage could not place is held at the ID it already
    has, provided nothing else claimed that slot and the plan did not drop it.
    Dropping it instead would silently discard mod content, which is the worst
    possible outcome for a file the mod ships.

    A slot the *author* asked for (a pinned target) is claimed before the
    lineage's own placements, so an explicit decision is never outvoted by a
    guess and never silently ignored.

    `slots` names the entries that may not take the slot their mapping asks for
    - a placement the lineage only *guessed* at, or an unmapped entry held at
    its own index, landing on content the mod's base never had - and the slot
    each of them goes to instead. `resolve_placement` decides that before
    anything is written, because every step downstream (this one, the reference
    rewriting, the side data) has to agree on where an entry went; a pinned
    placement is never in it, so an explicit decision still wins.

    Returns ``(placed, collisions, overflowing, kept_in_place, unplaced,
    displaced)``.
    """
    required = max([len(destination)]
                   + [new + 1 for new in mapping.values() if new >= 0])
    if required > len(destination) and allows_empty:
        destination.extend([None] * (required - len(destination)))

    placed: list = []
    collisions: list[int] = []
    overflowing: list[int] = []
    kept_in_place: list[int] = []
    unplaced: list[int] = []
    displaced: list[int] = []
    claimed: set[int] = set()
    snapshot = list(source)
    slots = slots or {}
    moved = set(slots)

    # The entries whose slot the resolution had to choose go in first, in slot
    # order: a space that cannot hold empty slots (techs, effects, sounds) can
    # only grow by appending, so its free space *is* the end of the array and
    # the appends have to happen in the order the slots were handed out.
    for old_index in sorted(moved, key=lambda index: (slots[index], index)):
        if old_index < 0 or old_index >= len(snapshot) \
                or snapshot[old_index] is None:
            continue
        slot = slots[old_index]
        if slot > len(destination):
            if not allows_empty:
                unplaced.append(old_index)
                continue
            destination.extend([None] * (slot - len(destination)))
        if slot == len(destination):
            destination.append(snapshot[old_index])
        else:
            destination[slot] = snapshot[old_index]
        claimed.add(slot)
        placed.append((snapshot[old_index], slot))
        displaced.append(old_index)

    ordered = sorted(mapping.items(), key=lambda item: (item[0] not in priority,
                                                       item[0]))
    for old_index, new_index in ordered:
        if old_index in moved:
            continue
        if new_index < 0 or new_index >= len(destination):
            overflowing.append(old_index)
            continue
        if old_index < 0 or old_index >= len(snapshot) or snapshot[old_index] is None:
            continue
        if new_index in claimed:
            collisions.append(new_index)
            # The entry that lost the claim has nowhere to go; say so rather
            # than only reporting the contested slot.
            unplaced.append(old_index)
            continue
        claimed.add(new_index)
        destination[new_index] = snapshot[old_index]
        placed.append((snapshot[old_index], new_index))

    for old_index, entry in enumerate(snapshot):
        if entry is None or old_index in mapping or old_index in dropped \
                or old_index in moved:
            continue
        if not keep_unmapped:
            unplaced.append(old_index)
            continue
        if old_index < len(destination) and old_index not in claimed:
            destination[old_index] = entry
            claimed.add(old_index)
            kept_in_place.append(old_index)
        else:
            unplaced.append(old_index)
    return placed, collisions, overflowing, kept_in_place, unplaced, displaced


def _permute_owned(container: list, mapping: dict[int, int],
                   allows_empty: bool,
                   priority: frozenset = frozenset()) -> tuple:
    """Reorder an array the mod owns, so entries *move* rather than duplicate.

    Returns ``(placed, collisions, overflowing, kept_in_place, unplaced)``.
    """
    snapshot = list(container)
    required = max([len(snapshot)]
                   + [new + 1 for new in mapping.values() if new >= 0])
    if allows_empty:
        result: list = [None] * required
    else:
        required = min(required, len(snapshot))
        result = list(snapshot)

    placed: list = []
    collisions: list[int] = []
    overflowing: list[int] = []
    unplaced: list[int] = []
    kept_in_place: list[int] = []
    claimed: set[int] = set()

    ordered = sorted(mapping.items(), key=lambda item: (item[0] not in priority,
                                                       item[0]))
    for old_index, new_index in ordered:
        if new_index < 0 or new_index >= required:
            overflowing.append(old_index)
            continue
        if old_index < 0 or old_index >= len(snapshot) or snapshot[old_index] is None:
            continue
        if new_index in claimed:
            collisions.append(new_index)
            unplaced.append(old_index)
            continue
        claimed.add(new_index)
        result[new_index] = snapshot[old_index]
        placed.append((snapshot[old_index], new_index))

    for old_index, entry in enumerate(snapshot):
        if entry is None or old_index in mapping:
            continue
        if allows_empty:
            if old_index < required and old_index not in claimed:
                result[old_index] = entry
                kept_in_place.append(old_index)
            else:
                unplaced.append(old_index)
        elif old_index in claimed:
            # A mapped entry took this slot over, so this one has nowhere to go.
            unplaced.append(old_index)

    container[:] = result
    return placed, collisions, overflowing, kept_in_place, unplaced


def _unplaced(source: list, mapping: dict[int, int]) -> list[int]:
    """Source entries that hold data but received no destination ID."""
    return [index for index, entry in enumerate(source)
            if entry is not None and index not in mapping]


def introduced_by_patch(context: UpliftContext, name: str) -> frozenset[int]:
    """Target slots holding content the mod's base did not have at all.

    A slot whose entry's identity appears nowhere in the base data is content
    the patch introduced after the mod was written - or content it renamed away
    from the base's spelling. The mod has never seen it, so a placement the
    lineage only *guessed* must not take that slot: the game addresses content
    by ID (a map places its trees and neutral animals by ID), so overwriting it
    is how a mod that knows nothing about the patch's new trees turns them into
    whatever it happened to have at those IDs.

    This is the same rule the lineage already applies between two versions - a
    guess never overwrites a match - applied to the target's own content.
    """
    if name not in identity.KEY_FUNCTIONS:
        return frozenset()
    base_keys = set()
    for entry in context.base.entries(name):
        if entry is not None:
            base_keys.add(identity.key_for(name, entry))
    introduced = set()
    for index, entry in enumerate(context.target.entries(name)):
        if entry is None:
            continue
        if identity.key_for(name, entry) not in base_keys:
            introduced.add(index)
    return frozenset(introduced)


def free_slots(tables: list[list]) -> list[int]:
    """Slots no table of a space uses: where an entry can be moved to.

    For a single-table space these are the array's empty slots. For units - one
    table per civilization - only a slot that is empty in *every* table is
    free, because the ID an entry moves to has to be the same in all of them.
    """
    length = max((len(table) for table in tables), default=0)
    return [index for index in range(length)
            if all(index >= len(table) or table[index] is None
                   for table in tables)]


def protected_slots(context: UpliftContext, name: str) -> frozenset[int]:
    """The slots of a space a guess may not take, if it can move one at all."""
    description = spaces.get(name)
    if description.fixed_length is not None or not description.allows_mixed:
        # The array cannot grow and its entries must share one shape, so an
        # entry cannot be moved out of the way: the target's entry stays only
        # for as long as nothing places over it.
        return frozenset()
    return introduced_by_patch(context, name)


def resolve_placement(context: UpliftContext,
                      plan: Plan) -> dict[str, ResolvedSpace]:
    """The plan's decisions, plus the moves the patch's own additions force.

    Everything downstream reads this one resolution: the placement into the
    arrays, the reference rewriting, the side-data remap and the tech-tree map.
    The free-space decision therefore has to be part of it rather than being
    made while the arrays are written - a mod's own reference to an entry it
    had to move has to end up pointing at where that entry went.
    """
    resolved = plan.resolve(context.lineages)
    for name, resolution in resolved.items():
        if resolution.policy != 'follow':
            continue
        protected = protected_slots(context, name)
        if not protected:
            continue
        description = spaces.get(name)
        if name == 'unit':
            targets = [civ.units for civ in context.target.dat.civs]
            sources = [civ.units for civ in context.source.dat.civs]
        else:
            targets = description.containers(context.target.dat)[:1]
            sources = description.containers(context.source.dat)[:1]
        slots = _displacement_slots(targets, sources, resolution.mapping,
                                    protected, frozenset(resolution.pinned),
                                    frozenset(resolution.dropped))
        for old_index, slot in slots.items():
            resolution.mapping[old_index] = slot
            resolution.displaced[old_index] = slot
    _unit_header_resolution(resolved)
    return resolved


def patch_additions(context: UpliftContext, name: str) -> dict[tuple, int]:
    """The identities the patch introduced, keyed for "is it still there?".

    The invariant an uplift has to keep is narrower than "every entry of the
    target survives": a total conversion legitimately replaces the base's own
    content with its own, unit for unit and graphic for graphic. What it may not
    do is lose what the patch *added* since the mod was written - the content
    the mod has never seen, which the game addresses by ID.
    """
    keys: dict[tuple, int] = {}
    entries = context.target.entries(name)
    for index in sorted(introduced_by_patch(context, name)):
        entry = entries[index]
        if entry is not None:
            keys.setdefault(identity.key_for(name, entry), index)
    return keys


def worker_rows(context: UpliftContext,
                patch_units: frozenset) -> dict[int, list]:
    """The patch's own worker tasks for units the mod has never seen.

    A worker's capabilities are its `bird` task list: which units it may gather
    from, hunt or fight, one row per target id or per target class. A mod written
    before the patch added oyster beds, forageables or dangerous animals has no
    row for them, so its villagers and fishing ships stand next to the new
    content doing nothing - which is exactly what the hand-made fixes to Rome at
    War's data repair by adding rows by hand.

    Two filters keep this to what it means to be: a row is collected only if it
    carries a resource (`resource_in`), which is what a gathering or hunting row
    does and what an attack, repair or build row does not, and only if it names
    a unit the patch introduced or a *class* one of those units belongs to.
    Without them this would copy hundreds of "attack anything" rows into every
    unit that has any task at all.

    Rows are keyed by the unit that carries them, taken from the fullest copy
    the game has of that unit (a unit's table differs per civilization), and each
    row is **copied**: the entries the game ships are placed into the output, and
    the reference rewriting then walks them in place, so a row kept by reference
    would already name its post-remap target by the time it was added - and be
    skipped as a duplicate. They are placed after that rewriting, because the ids
    they name are the target's own.
    """
    if not patch_units:
        return {}
    patch_classes = set()
    for civ in context.target.dat.civs:
        for unit in civ.units:
            if unit is not None and unit.id in patch_units:
                patch_classes.add(unit.class_)
    tasks: dict[int, list] = {}
    for civ in context.target.dat.civs:
        for index, unit in enumerate(civ.units):
            if unit is None:
                continue
            bird = getattr(unit, 'bird', None)
            if bird is None or not bird.tasks:
                continue
            if len(bird.tasks) > len(tasks.get(index, [])):
                tasks[index] = list(bird.tasks)
    def wanted(task) -> bool:
        if task.resource_in < 0:
            return False
        if task.unit_id in patch_units:
            return True
        return task.class_id in patch_classes

    return {index: [copy.copy(task) for task in entries if wanted(task)]
            for index, entries in tasks.items()
            if any(wanted(task) for task in entries)}


#: The DAT fields that name key-value text, per ID space. `language_dll_*` is
#: the id whose text the game shows; an entry whose id resolves to nothing is
#: drawn as "NO VALUE FOR LOCSTRINGID".
STRING_FIELDS = {
    'unit': ('language_dll_name', 'language_dll_creation',
             'language_dll_help', 'language_dll_hotkey_text'),
    'tech': ('language_dll_name', 'language_dll_description',
             'language_dll_help', 'language_dll_tech_tree'),
}


def capture_string_ids(dat: DatFile) -> dict[str, dict[int, dict]]:
    """The patch's own string ids per ID, read before the build edits the arrays.

    `build` places the mod's entries onto the patch's tables in place, so the
    patch's original entry for an ID is gone by the time the output can be
    compared with it. This is the comparison's other half.
    """
    captured: dict[str, dict[int, dict]] = {}
    for space, fields in STRING_FIELDS.items():
        seen: dict[int, dict] = {}
        for container in spaces.get(space).containers(dat):
            for index, entry in enumerate(container):
                if entry is None or index in seen:
                    continue
                seen[index] = {
                    'key': identity.key_for(space, entry),
                    'ids': {field: getattr(entry, field, None)
                            for field in fields},
                }
        captured[space] = seen
    return captured


def inherit_string_ids(dat: DatFile, captured: dict[str, dict[int, dict]],
                       reference: dict[int, set[str]],
                       current: dict[int, set[str]],
                       resolved: set[int]) -> dict:
    """Take the patch's string id where the patch moved the same text.

    A patch renumbers key-value ids - the hero names moved from 5xxx to 21xxx -
    and an entry the mod carries forward keeps the id it had on its own patch
    level, so its name resolves to nothing while the game's own copy of the same
    entry still shows one.

    The id is adopted only on evidence that the text *moved*: the mod's id held
    some text on the base patch the mod was built against, and the game's id for
    the same entry holds the same text in one of the languages either side
    ships. The two sides' *languages* cannot be compared directly - the
    reference capture is a different language set from the player's install, and
    a translation may be rewritten between patches - so any language agreeing is
    the evidence.

    An id that was dead on the base patch too is left exactly as the mod had it
    - filling it in would be inventing text, not restoring it - and text the mod
    defines itself resolves, so it never qualifies either. A field where the
    game's own id is dead is likewise left alone, because there is nothing
    better to point at.
    """
    fields: dict[str, int] = {}
    entries: set[tuple[str, int]] = set()
    examples: list[dict] = []
    unmoved = 0
    for space, names in STRING_FIELDS.items():
        twins = captured.get(space, {})
        for container in spaces.get(space).containers(dat):
            for index, entry in enumerate(container):
                if entry is None:
                    continue
                twin = twins.get(index)
                if twin is None:
                    continue
                if identity.key_for(space, entry) != twin['key']:
                    continue
                for name in names:
                    value = getattr(entry, name, None)
                    if not isinstance(value, int) or value <= 0 \
                            or value in resolved:
                        continue
                    replacement = twin['ids'].get(name)
                    if not isinstance(replacement, int) or replacement <= 0 \
                            or replacement not in resolved:
                        continue
                    if not (reference.get(value, set())
                            & current.get(replacement, set())):
                        unmoved += 1
                        continue
                    setattr(entry, name, replacement)
                    fields[space] = fields.get(space, 0) + 1
                    entries.add((space, index))
                    if len(examples) < 200:
                        examples.append({'space': space, 'id': index,
                                         'field': name,
                                         'was': value, 'now': replacement,
                                         'name': getattr(entry, 'name', None)})
    return {'fields': fields, 'entries': len(entries),
            'left_as_the_mod_had_them': unmoved, 'examples': examples[:12]}


def inherit_worker_tasks(dat: DatFile, rows: dict[int, list]) -> dict:
    """Give the output's workers the patch's rows for content they lack.

    A row is added only where the worker already does that *kind* of action
    (`action_type`), so a hunting row goes to a unit that hunts and never turns
    an animal's own behaviour into a villager's. Every civilization's copy of
    the unit gets it, so the tables stay identical to each other.

    The rows are keyed by the ID a unit *occupies*, which is the array position -
    not by its `id` field. A placed entry still carries the id it had in the mod
    until the self-index pass runs at the end of the build, so matching on `id`
    silently skipped every worker the lineage moved (measured: the herders and
    their patch animals, 315 rows).
    """
    added: list[dict] = []
    added_count = 0
    unit_ids: set[int] = set()
    if not rows:
        return {'rows': 0, 'units': 0, 'examples': []}
    for civ in dat.civs:
        for index, unit in enumerate(civ.units):
            if unit is None or index not in rows:
                continue
            bird = getattr(unit, 'bird', None)
            if bird is None:
                continue
            tasks = bird.tasks if bird.tasks is not None else []
            if not tasks:
                continue
            known = {(task.action_type, task.unit_id, task.class_id)
                     for task in tasks}
            kinds = {task.action_type for task in tasks}
            for task in rows[index]:
                if task.action_type not in kinds:
                    continue
                if (task.action_type, task.unit_id, task.class_id) in known:
                    continue
                bird.tasks = list(tasks) + [copy.copy(task)]
                tasks = bird.tasks
                known.add((task.action_type, task.unit_id, task.class_id))
                added_count += 1
                unit_ids.add(index)
                if len(added) < 200:
                    added.append({'unit': unit.name, 'target': task.unit_id,
                                  'class': task.class_id,
                                  'action': task.action_type})
    return {'rows': added_count, 'units': len(unit_ids),
            'targets': sorted({entry['target'] for entry in added}),
            'examples': added[:12]}


def _displacement_slots(targets: list[list], sources: list[list],
                        mapping: dict[int, int], protected: frozenset,
                        priority: frozenset = frozenset(),
                        dropped: frozenset = frozenset()) -> dict[int, int]:
    """Where the entries that must leave a patch-introduced slot go.

    Two kinds of entry need one: a placement the lineage only guessed at, and an
    entry the lineage could not place at all, which is otherwise held at its own
    index. Both would land on top of content the mod's base never had.

    Free slots first (empty in every target table), then past the end of the
    space's longest one. Decided once per space so every table of that space
    agrees on the new ID.
    """
    if not protected:
        return {}
    length = max((len(table) for table in targets), default=0)
    need: set[int] = set()
    for old_index, new_index in mapping.items():
        if new_index in protected and old_index not in priority:
            need.add(old_index)
    # An unmapped entry is held at its own index unless that index holds patch
    # content: that is a claim on the slot, and so is every slot the mapping
    # already sends an entry to. Neither may be handed to a displaced entry.
    claimed = set(mapping.values())
    held: set[int] = set()
    for old_index in range(max((len(table) for table in sources), default=0)):
        if old_index in mapping or old_index in dropped or old_index in priority:
            continue
        if not any(old_index < len(table) and table[old_index] is not None
                   for table in sources):
            continue
        if old_index in protected:
            need.add(old_index)
        else:
            held.add(old_index)
    slots: dict[int, int] = {}
    free = [slot for slot in free_slots(targets)
            if slot not in claimed and slot not in held]
    appended = length
    for old_index in sorted(need):
        if free:
            slots[old_index] = free.pop(0)
        else:
            slots[old_index] = appended
            appended += 1
    return slots


def _unit_header_resolution(resolved: dict[str, ResolvedSpace]) -> ResolvedSpace:
    """The legacy command table must land wherever its unit lands."""
    unit_plan = resolved['unit']
    header_plan = resolved['unit_header']
    limit = spaces.get('unit_header').fixed_length or 0
    if header_plan.policy == 'follow' and not header_plan.pinned:
        mapping = {old: new for old, new in unit_plan.mapping.items()
                   if old < limit and new < limit}
        header_plan.mapping = mapping
        header_plan.inferred = set(unit_plan.inferred) & set(mapping)
    return header_plan


def build(context: UpliftContext, plan: Plan, *,
          tree_map: TechTreeMap | None = None,
          translation: dict | None = None,
          restriction_rows: frozenset[int] | None = None,
          terrain_migration: bool = True,
          restriction_ownership: str = 'placement-provenance',
          resolved: dict[str, ResolvedSpace] | None = None
          ) -> tuple[DatFile, UpliftReport]:
    """Produce the uplifted DAT. Mutates `context.target.dat` in place."""
    if resolved is None:
        resolved = resolve_placement(context, plan)
    report = UpliftReport()
    dat = context.target.dat

    civs_from_source = resolved['civ'].policy == 'source'
    # Capture the patch's unit-table length before the civilization line-up is
    # swapped in. Assigning `dat.civs` replaces the very array the length would
    # be read from afterwards, and sizing the output by the mod's own table
    # would leave IDs the patch's side data uses pointing past the end.
    target_unit_length = max([len(civ.units) for civ in dat.civs] + [0])
    # Every animation reference the patch itself makes, taken now because the
    # build is about to write the mod's records over the patch's in place.
    patch_animations = animation_references(dat)
    patch_graphic_files = graphic_files_by_name(dat)
    # The patch's own unit tables, for the same reason: the mod's civilizations
    # take the patch's tables as their base, so every unit the patch added since
    # the mod was written keeps its ID instead of becoming an empty slot.
    target_units = [list(civ.units) for civ in dat.civs]
    # The patch's own string ids, for the same reason: a patch that renumbers
    # key-value ids (the hero names moved from 5xxx to 21xxx) leaves the mod's
    # carried-forward entry naming text that no longer exists.
    target_string_ids = capture_string_ids(dat)
    resolved_strings = jsondata.known_string_ids(context.source.data_dir,
                                                 context.target.data_dir)
    # The base patch is the only witness to what the mod's own string ids used
    # to say, so a build without a declared base leaves them alone rather than
    # guessing at text.
    reference_strings = (jsondata.texts_by_id(context.base.data_dir)
                         if context.based_on_supplied_base else {})
    current_strings = jsondata.texts_by_id(context.target.data_dir)
    # The patch's own worker capabilities for content the mod has never seen,
    # and which units the patch introduced - both read before the line-up swap.
    patch_units = introduced_by_patch(context, 'unit')
    patch_worker_rows = worker_rows(context, patch_units)
    if civs_from_source:
        dat.civs = list(context.source.dat.civs)
        report.outcomes['civ'] = SpaceOutcome(
            space='civ', policy='source', placed=len(dat.civs))

    roots: list = []
    ownership_state: list[dict] = []
    for name, space in spaces.SPACES.items():
        if name == 'civ' and civs_from_source:
            roots.extend(dat.civs)
            continue
        resolution = resolved[name]
        outcome = SpaceOutcome(space=name, policy=resolution.policy,
                               dropped=len(resolution.dropped),
                               inferred=len(resolution.inferred))
        report.outcomes[name] = outcome
        if resolution.policy == 'target':
            continue
        if name == 'unit':
            ownership_state = _place_units(
                dat, context, resolution, outcome, roots,
                owned=civs_from_source,
                target_unit_length=target_unit_length,
                target_units=target_units)
            continue
        _place_space(dat, context, name, resolution, outcome, roots)

    space_maps = {name: dict(resolution.mapping)
                  for name, resolution in resolved.items()
                  if resolution.policy != 'target'}
    # Before any reference is rewritten: the objects the patch scatters over a
    # map are the patch's business, not the mod's, whenever the mod inherited
    # them unchanged. The adopted records are already written in the target's
    # numbering, so they must not go through the remap below.
    report.map_objects_modernised = _adopt_map_object_records(
        dat, target_units, map_object_ids(context.target.data_dir))
    # Taking the patch's record for a map-placed object replaces what the
    # placement put there, so ownership has to move with it (I-15). The
    # placement's decision stays as lineage in the entry.
    note_adoptions(
        ownership_state,
        ((civ_index, entry['unit_id'])
         for entry in report.map_objects_modernised
         for civ_index, _slot in entry['positions']),
        'map_object_adoption')
    report.unit_ownership = ownership_entries(ownership_state)
    # RaW adds terrains the destination has no identity for. They are carried,
    # never substituted by a same-named destination terrain, and never deleted
    # for being currently unused by decoded content.
    if terrain_migration:
        report.raw_owned_terrains_carried = carry_raw_owned_terrains(
            dat, context.source.dat)
    else:
        # A replica built to reproduce a historical artifact, which predates the
        # terrain migration. Recorded prominently so no reader can mistake it
        # for a normal candidate; the release gate rejects this mode.
        report.terrain_migration = 'disabled_for_historical_replica'
    if translation is not None:
        historical = restriction_ownership == 'historical-equality-reproduction'
        if historical:
            report.restriction_ownership = 'historical-equality-reproduction'
        generated_rows: dict[int, int] = {}
        report.restriction_references_resolved = resolve_restriction_references(
            dat, raw_owned_records(report.unit_ownership), translation,
            restriction_rows, historical_equality=historical,
            target_units=target_units, generated_rows_out=generated_rows)
        # The terrains the mod adds need behaviour in every restriction row;
        # the manifest carries the evidence for how a row the mod has no
        # counterpart for inherits it.
        report.raw_owned_terrain_behavior = widen_restriction_coverage(
            dat, context.source.dat, translation, generated_rows)
    if (terrain_migration != 'off-for-historical-reproduction'
            and restriction_ownership != 'historical-equality-reproduction'):
        raw_owned = raw_owned_records(report.unit_ownership)
        report.negative_restrictions_normalised = (
            normalise_negative_restrictions(dat, raw_owned)
        )
        report.garrison_firepower_populated = populate_garrison_firepower(
            dat, target_units,
            source_version=getattr(context.source.dat, 'version', None),
            raw_owned=raw_owned,
        )
    # A civilization that came from the mod is a root, but the unit table it
    # carries is not: those tables are the patch's own with the mod's entries
    # placed on top, and only the placed entries are in `roots` above.
    skip = (frozenset({('Civ', 'units')}) if civs_from_source
            else frozenset())
    for root in roots:
        report.remapped_refs += refs.apply_remap(root, space_maps, skip)
    report.worker_tasks_inherited = inherit_worker_tasks(dat, patch_worker_rows)
    report.string_ids_inherited = inherit_string_ids(dat, target_string_ids,
                                                     reference_strings,
                                                     current_strings,
                                                     resolved_strings)
    report.self_index_fixed = _enforce_self_index(dat)
    if (terrain_migration != 'off-for-historical-reproduction'
            and restriction_ownership != 'historical-equality-reproduction'):
        report.transform_tasks_migrated = migrate_transform_tasks(
            dat, target_units,
            source_version=getattr(context.source.dat, 'version', None),
            raw_owned=raw_owned_records(report.unit_ownership),
        )
    if plan.neutralise_foreign_civ_refs:
        report.civ_refs_neutralised = _neutralise_foreign_civ_refs(
            dat, resolved.get('tech'), report.outcomes.get('tech'),
            include_owned=plan.neutralise_owned_civ_refs, tree_map=tree_map)
    graph_resolution = resolved.get('graphic')
    graph_outcome = report.outcomes.get('graphic')
    report.sprites_repointed = _repoint_missing_sprites(
        dat, _art_roots(context),
        (set(graph_resolution.mapping.values()) if graph_resolution else set())
        | (set(graph_outcome.kept_in_place) if graph_outcome else set()))
    report.animations_cleared = _clear_undrawable_animations(
        dat, _art_roots(context), patch_animations, patch_graphic_files)
    return dat, report


#: Where a graphic's sprite file lives inside a game install or a mod.
SPRITE_DIR = Path('resources') / '_common' / 'drs' / 'graphics'

#: The shape of a sprite-sheet name this build can look for on disk. The
#: game's modern artwork ships as `*_x1.sld` / `*_x2.sld`; its legacy records
#: instead name art by the graphic's own name (`ARROW_NN`) or a stub (`HULK_WNW`
#: says `W`) and the engine finds that inside the game's own archives, so those
#: names say nothing about whether a file is missing.
SPRITE_NAME = re.compile(r'.*_x\d+$')


def art_roots_for(source_dir: Path | str,
                  target_dir: Path | str | None = None) -> list[Path]:
    """Every folder whose art a build could draw from.

    The game install (taken from the target) and every mod beside the source: a
    mod's sprites ship in its own folder or in a graphics mod, never inside the
    data folder being uplifted.
    """
    roots: list[Path] = []
    if target_dir is not None:
        target = Path(target_dir)
        if len(target.parents) >= 3:
            roots.append(target.parents[2])
    source = Path(source_dir)
    if len(source.parents) >= 5:
        mods_root = source.parents[4]
        for folder in ('local', 'subscribed'):
            directory = mods_root / folder
            if directory.is_dir():
                roots.extend(sorted(path for path in directory.iterdir()
                                    if path.is_dir()))
    return roots


def sprite_candidates(file_name: object) -> list[str]:
    """The names a graphic's sprite file may be shipped under.

    The patch's artwork is not consistent about the resolution suffix or the
    variant letter its names carry: the sheep's idle is
    `a_herd_sheep_idleA_x1`, while `u_inf_hippeus_decayA_x1` is shipped as
    `u_inf_hippeus_decay_x1`. The exact name is tried first, then without the
    `_x<N>` suffix, then without the letter before it.
    """
    if not isinstance(file_name, str) or not file_name:
        return []
    stem = Path(file_name).name
    candidates = [stem]
    match = re.match(r'^(?P<base>.*?)(?P<suffix>_x\d+)$', stem)
    if match:
        base, suffix = match.group('base'), match.group('suffix')
        candidates.append(base)
        if re.search(r'[A-Za-z]$', base):
            candidates.append(base[:-1] + suffix)
            candidates.append(base[:-1])
    return list(dict.fromkeys(candidates))


def shipped_stem(file_name: object, roots: list[Path]) -> str | None:
    """The name the stack ships a graphic's sprite under, or None."""
    for candidate in sprite_candidates(file_name):
        for root in roots:
            directory = root / SPRITE_DIR
            if directory.is_dir() and any(directory.glob(f'{candidate}.*')):
                return candidate
    return None


def sprite_shipped(file_name: object, roots: list[Path]) -> bool:
    """Does any folder in the stack ship a sprite file for this graphic?"""
    return shipped_stem(file_name, roots) is not None


def _undrawable(dat: DatFile, value: object, roots: list[Path],
                probed: dict[str, bool]) -> dict | None:
    """What a graphic id names, when nothing in the stack ships its sprite."""
    if not isinstance(value, int) or value < 0 or value >= len(dat.graphics):
        return None
    graphic = dat.graphics[value]
    if graphic is None:
        return None
    file_name = graphic.file_name
    if not isinstance(file_name, str) or not SPRITE_NAME.match(file_name):
        # Only a sprite-sheet name is judged; the patch's legacy records name
        # art the engine finds in its own archives (`ARROW_NN`, or `W`).
        return None
    shipped = probed.get(file_name)
    if shipped is None:
        shipped = sprite_shipped(file_name, roots)
        probed[file_name] = shipped
    if shipped:
        return None
    return {'graphic_id': value, 'graphic': graphic.name, 'file': file_name}


def _graphic_name(dat: DatFile, value: object) -> str | None:
    if not isinstance(value, int) or value < 0 or value >= len(dat.graphics):
        return None
    graphic = dat.graphics[value]
    return None if graphic is None else str(graphic.name)


def graphic_files_by_name(dat: DatFile) -> dict[str, str]:
    """The sprite file each graphic of the patch names, by graphic name.

    Taken before the build overwrites the patch's records, so "the mod changed
    this record's art" can be told apart from "this is the patch's own record".
    """
    return {str(graphic.name): str(graphic.file_name)
            for graphic in dat.graphics
            if graphic is not None and isinstance(graphic.file_name, str)}


def animation_references(dat: DatFile) -> set[tuple]:
    """Every animation reference a data set makes, by graphic *name*.

    Keyed by name rather than by id because two data sets number their
    graphics differently. Taken from the patch being uplifted *before* the
    build mutates it, so "the patch makes this same reference" can be told
    apart from "the mod introduced this reference".
    """
    found: set[tuple] = set()
    for civ in dat.civs:
        for unit in civ.units:
            if unit is None:
                continue
            standing = unit.standing_graphic
            slots = standing if isinstance(standing, tuple) else (standing,)
            for position, value in enumerate(slots):
                name = _graphic_name(dat, value)
                if name is not None:
                    found.add((unit.name, 'standing_graphic', position, name))
            for field in ('dying_graphic', 'undead_graphic'):
                name = _graphic_name(dat, getattr(unit, field, None))
                if name is not None:
                    found.add((unit.name, field, None, name))
    return found


def undrawable_animations(dat: DatFile, roots: list[Path],
                          patch_references: set[tuple] | None = None,
                          patch_files: dict[str, str] | None = None,
                          ) -> list[dict]:
    """Every unit animation that names a sprite file nothing in the stack ships.

    The engine draws nothing for such a reference, so a unit that alternates
    into one appears to vanish: Rome at War's sheep wires its second idle
    (`Sheep (IdleB)`, file `a_herd_sheep_idleB_x1`) into `standing_graphic`, and
    neither the game nor either graphics mod ships that sprite. A reference the
    patch itself makes is left out of the answer: its own art is its business,
    and the engine resolves names like `n_tree_oak_b_x1` that no folder ships.
    """
    found: list[dict] = []
    probed: dict[str, bool] = {}
    seen: set[tuple] = set()
    patch_references = patch_references or set()

    def is_patch_own(unit_name: str, field: str, position: int | None,
                     problem: dict) -> bool:
        """The patch makes this reference.

        With `patch_files` supplied the patch's own record must carry the same
        art, which is how the uplift tells a record the mod broke from one it
        inherited; without it, the reference alone is enough, which is what a
        release check wants - the engine substitutes the patch's art by name
        for records it did not change.
        """
        key = (unit_name, field, position, problem['graphic'])
        if key not in patch_references:
            return False
        if patch_files is None:
            return True
        return patch_files.get(problem['graphic']) == problem['file']

    for civ in dat.civs:
        for unit in civ.units:
            if unit is None:
                continue
            standing = unit.standing_graphic
            slots = standing if isinstance(standing, tuple) else (standing,)
            for position, value in enumerate(slots):
                problem = _undrawable(dat, value, roots, probed)
                if problem and is_patch_own(unit.name, 'standing_graphic',
                                            position, problem):
                    problem = None
                key = (unit.name, 'standing_graphic', position,
                       problem['graphic_id'] if problem else None)
                if problem and key not in seen:
                    seen.add(key)
                    found.append({'civ': civ.name, 'unit': unit.name,
                                  'field': 'standing_graphic',
                                  'position': position, **problem})
            for field in ('dying_graphic', 'undead_graphic'):
                problem = _undrawable(dat, getattr(unit, field, None), roots,
                                      probed)
                if problem and is_patch_own(unit.name, field, None, problem):
                    problem = None
                key = (unit.name, field, None,
                       problem['graphic_id'] if problem else None)
                if problem and key not in seen:
                    seen.add(key)
                    found.append({'civ': civ.name, 'unit': unit.name,
                                  'field': field, 'position': None, **problem})
    return found


def _art_roots(context: UpliftContext) -> list[Path]:
    return art_roots_for(context.source.data_dir, context.target.data_dir)


def _repoint_missing_sprites(dat: DatFile, roots: list[Path],
                             owned: set[int]) -> list[dict]:
    """Point a graphic at the sprite file that is actually shipped.

    The patch's own records disagree about the spelling of a file name: the
    Hippeus' decay art is shipped as `u_inf_hippeus_decay_x1` while the record
    says `u_inf_hippeus_decayA_x1`, so that animation draws nothing. A record
    the *mod* introduced is repointed at the file that exists; a record the
    patch itself declares is left alone, because the engine resolves the
    patch's own art (`n_tree_oak_b_x1` ships under no such name at all) and its
    numbering is not ours to rewrite.
    """
    repointed: list[dict] = []
    for index in sorted(owned):
        graphic = dat.graphics[index] if index < len(dat.graphics) else None
        if graphic is None or not SPRITE_NAME.match(str(graphic.file_name)):
            continue
        actual = shipped_stem(graphic.file_name, roots)
        if actual is None or actual == graphic.file_name:
            continue
        repointed.append({'graphic_id': index, 'graphic': graphic.name,
                          'was': graphic.file_name, 'now': actual})
        graphic.file_name = actual
    return repointed


def _clear_undrawable_animations(dat: DatFile, roots: list[Path],
                                 patch_references: set[tuple] | None = None,
                                 patch_files: dict[str, str] | None = None,
                                 ) -> list[dict]:
    """Blank the animation slots nothing can draw, and report them.

    Only a *secondary* `standing_graphic` slot is blanked: that is the one the
    engine alternates a herdable's idle into, so blanking it leaves the unit
    with the animation that does exist. A primary slot is reported and left -
    clearing it would leave the unit with no idle at all.
    """
    found = undrawable_animations(dat, roots, patch_references, patch_files)
    cleared = [entry for entry in found
               if entry['field'] == 'standing_graphic' and entry['position']]
    if not cleared:
        return []
    wanted = {(entry['unit'], entry['position']) for entry in cleared}
    for civ in dat.civs:
        for unit in civ.units:
            if unit is None or not isinstance(unit.standing_graphic, tuple):
                continue
            slots = list(unit.standing_graphic)
            changed = False
            for position in range(1, len(slots)):
                if (unit.name, position) in wanted:
                    slots[position] = -1
                    changed = True
            if changed:
                unit.standing_graphic = tuple(slots)
    return cleared


#: Civilization a neutralised technology is parked on. 0 is Gaia: it keeps the
#: reference inside the array (`verify` stays clean) while no player can ever
#: hold it. `-1` must not be used here - in this field it means "not
#: civ-specific", i.e. *every* civilization. Measured in game: writing a patch
#: bonus technology to `civ = -1` made `C-Bonus, Razing Bounty` (the Danes'
#: razing bounty) fire for every player at match start, filling resource 291,
#: which the mod's own Town Center payout row pays out as gold
#: (`diag-gold-v31-razing-bounty`).
UNPLAYABLE_CIV = 0


#: Effect-command types that turn a unit on (`b == 1`) or off (`b == 0`) for
#: the player a technology runs for, and their team / enemy / neutral / Gaia
#: variants. A "make avail" technology is one whose effect is only these.
ENABLE_UNIT_COMMANDS = frozenset({2, 12, 22, 32, 42})


def _enabled_units(dat: DatFile, tech) -> list[int]:
    """The units a technology's effect turns on, in command order."""
    effects = getattr(dat, 'effects', ())
    effect_id = getattr(tech, 'effect_id', -1)
    if not 0 <= effect_id < len(effects):
        return []
    return [command.a for command in effects[effect_id].effect_commands
            if command.type in ENABLE_UNIT_COMMANDS and command.b == 1]


def _blank_effect_id(dat: DatFile) -> int | None:
    """The effect the base data gives a technology that must do nothing.

    Every one of the game's own `civ = 0` records - 87 `New Research`
    placeholders and `Wonder Built` - points at an effect that carries no
    commands, and the one real bonus parked that way (`C-Bonus, Docks
    garrison`) has `effect_id = -1`. Having no effect is what makes them inert.

    Parking `civ` alone does not, and that shipped: measured in game on
    `2026-09-30.38`, the patch's `C-Bonus, Razing Bounty` still added its 250 of
    resource 291 for every player with its `civ` parked on 0, and the mod's own
    Town Center row `(action_type 151, resource_out 3, resource_multiplier 291)`
    turned that into unbounded gold from the first seconds of a match - the very
    bug `.31` was meant to have retired. `Flemish Militia (make avail)` parked
    the same way still enabled its unit for every civilization, which is the
    Town Center offering Flemish Militia that was reported alongside it.
    """
    effects = getattr(dat, 'effects', ())
    fallback = None
    for index, effect in enumerate(effects):
        if getattr(effect, 'effect_commands', None):
            continue
        if fallback is None:
            fallback = index
        name = (getattr(effect, 'name', '') or '').strip().lower()
        if name in ('new effect', 'new research'):
            return index
    return fallback


def _neutralise_foreign_civ_refs(dat: DatFile, resolution, outcome,
                                 include_owned: bool = False,
                                 tree_map: TechTreeMap | None = None) -> list[dict]:
    """Make the technologies the mod's civilizations cannot have unreachable.

    A technology's `civ` indexes the civilization array, and -1 does not mean
    "no civilization": it means *not civ-specific*, i.e. every civilization.
    The base data uses it for all 601 of the game's common technologies (Loom,
    Banking, ...). A patch technology that was specific to a civilization the
    mod does not ship is unreachable as it stands - no civilization matches -
    so writing -1 alone does not make it inert, it *publishes* it: 'Elite
    Leitis' (750 food, 750 gold) appeared in every civilization's Castle.

    So the record is neutralised the way the base game writes a technology that
    exists and carries an effect but cannot be researched anywhere - 'Spearman
    (make avail)', 'STBL (make avail)', '[SCEN] Move Huskarl', 424 of them:
    `civ = -1` *and* no research location. Both halves are needed. `civ` has to
    come back into range, or `verify` reports a dangling reference; the
    research location has to go, or the record is researchable again whatever
    `civ` says.

    Neither half makes a *granted* record do nothing, and this shipped twice.
    The patch's `C-Bonus, Razing Bounty` carries no requirements and no
    research building, so the engine grants it as soon as its holder exists:
    written to -1 it filled resource 291 - which the mod's own Town Center row
    pays out as gold - for every player from the first seconds of a match, and
    parked on 0 it still did. So a retired record also has its `effect_id`
    pointed at an effect that carries no commands, which is exactly the shape
    the base data's own unreachable records have (`New Research` x 87 and
    `Wonder Built` point at an empty effect, `C-Bonus, Docks garrison` at -1).

    Only records inherited from the patch are touched. A record the mod
    provided is the mod's own and is left exactly as it is, even if its index
    is out of range - it already was that way in the raw mod, which is the
    evidence that an out-of-range index is the mod's own inert convention -
    unless `include_owned` asks for those too, which the plan does when the
    author wants one consistent rule and a `verify` with no out-of-range
    reference left.

    `civ` is not the only thing that decides who can research a technology: the
    current game also gates content by the node lists in `CivTechTrees/`, so
    two more leaks survive a `civ`-only rule and are retired here when
    `tree_map` is supplied:

    * a technology the game gives to only *some* of its civilizations (a
      regional upgrade like 'Heavy Rocket Cart', named by 4 of 62) that no mod
      tech tree names either - the mod's civilizations are in neither group;
    * a technology the game gives to one of *its* civilizations at an index
      the mod now uses for a different one ('Elite Plumed Archer' for the mod's
      Nubians). The record is the game's, not the mod's, so the index is a
      coincidence of the line-up, not a decision.

    Both rules apply only to records the plan did not claim: a record the mod's
    own data delivered is the mod's business however its trees read.
    """
    if resolution is None or outcome is None:
        return []
    # Records holding mod content: everything the plan placed, plus whatever
    # was kept at its existing slot because the lineage had no opinion.
    owned = set(resolution.mapping.values()) | set(outcome.kept_in_place)
    civ_count = len(dat.civs)
    neutralised: list[dict] = []
    blank = _blank_effect_id(dat)
    for index, tech in enumerate(dat.techs):
        mine = index in owned
        reasons: list[str] = []
        if tech.civ >= civ_count and not (mine and not include_owned):
            reasons.append('names a civilization the mod does not ship')
        if not mine and tree_map is not None:
            researchable = any(location.location_id > 0
                               for location in tech.research_locations)
            # A technology is not only researchable content. The patch gates
            # regional units with "make avail" technologies that carry no
            # research location at all: the unit reaches a civilization because
            # that civilization's tech tree names the technology's trigger.
            # Copying such a record into a build whose civilization line-up is
            # the mod's hands its unit to whoever the record's `civ` covers -
            # `-1` for most of them, i.e. every civilization - so a Varangian
            # Guard or a Champi scout appears in every mod civilization that
            # never declared it. The rule is the one already applied to
            # researchable technologies, read off the units instead.
            enabled = _enabled_units(dat, tech)
            if researchable and tree_map.is_per_civ(index) \
                    and not tree_map.named_by_mod_tree(index):
                reasons.append('the game gives it to only some civilizations '
                               'and no mod tech tree names it')
            if enabled and all(tree_map.leaks_unit(unit_id)
                               for unit_id in enabled):
                reasons.append(
                    'it exists only to enable units the game gives to some '
                    'civilizations and no mod tech tree names')
            if (researchable or enabled) and 0 < tech.civ < civ_count:
                reasons.append('it belongs to one of the game\'s civilizations '
                               'at an index the mod uses for another')
        if not reasons:
            continue
        neutralised.append({'tech_id': index, 'name': tech.name,
                            'was_civ': tech.civ,
                            'was_effect': getattr(tech, 'effect_id', -1),
                            'was_locations': [location.location_id
                                              for location in
                                              tech.research_locations],
                            'why': reasons})
        # Park the record on a civilization nobody can play. Writing -1 here
        # would *publish* it to every civilization, and dropping the research
        # location is not enough on its own: a patch bonus technology carries
        # no requirements, so the engine grants it as soon as its holder
        # exists. See UNPLAYABLE_CIV above for the measurement.
        tech.civ = UNPLAYABLE_CIV
        for location in tech.research_locations:
            location.location_id = -1
        # Parking alone is not enough either: the engine still runs an effect
        # a parked record carries, which is how `C-Bonus, Razing Bounty` went on
        # filling resource 291 for every player, and how `Flemish Militia (make
        # avail)` went on enabling its unit for every civilization. The record
        # is made inert the way the base data's own parked records are - it is
        # pointed at an effect that carries nothing. See `_blank_effect_id`.
        if blank is not None and hasattr(tech, 'effect_id') \
                and blank != tech.effect_id:
            tech.effect_id = blank
    return neutralised


def resolved_maps(context: UpliftContext,
                  plan: Plan) -> dict[str, dict[int, int]]:
    """The final old-to-new ID table for every space, for remapping side data.

    Side-data files reference the same spaces as the DAT, so they are rewritten
    with exactly the maps the DAT was built with.
    """
    resolved = resolve_placement(context, plan)
    return {name: dict(resolution.mapping)
            for name, resolution in resolved.items()
            if resolution.policy != 'target'}


def _place_space(dat: DatFile, context: UpliftContext, name: str,
                 resolution: ResolvedSpace, outcome: SpaceOutcome,
                 roots: list) -> None:
    space = spaces.get(name)
    if resolution.policy == 'source':
        adopted = list(space.containers(context.source.dat)[0])
        placed, collisions, overflowing, kept, unplaced = _permute_owned(
            adopted, resolution.mapping, space.allows_empty,
            priority=frozenset(resolution.pinned))
        space.assign(dat, [adopted])
        outcome.kept_in_place = list(kept)
    else:
        destination = space.containers(dat)[0]
        source = space.containers(context.source.dat)[0]
        before = len(destination)
        (placed, collisions, overflowing, kept, unplaced,
         displaced) = _place_onto_target(
            destination, source, resolution.mapping, space.allows_empty,
            dropped=frozenset(resolution.dropped),
            keep_unmapped=space.allows_mixed,
            priority=frozenset(resolution.pinned),
            slots=resolution.displaced)
        outcome.displaced = displaced
        outcome.kept_in_place = list(kept)
        outcome.padded = max(0, len(destination) - before)
        assigned = set(resolution.mapping.values())
        outcome.inherited = sum(
            1 for index, entry in enumerate(destination)
            if entry is not None and index not in assigned)
    # A pinned placement that could not be honoured must not stay in the mapping:
    # the reference rewrite uses it, and a target with no record behind it is a
    # dangling reference, which is worse than the collision it came from.
    # `unplaced` and `overflowing` hold source IDs (`collisions` holds destination
    # slot IDs), so intersect source-ID sets with `resolution.pinned`.
    failed = (set(unplaced) | set(overflowing)) & resolution.pinned
    for old_index in sorted(failed):
        resolution.mapping.pop(old_index, None)
    outcome.pinned_failed = sorted(failed)
    outcome.placed = len(placed)
    outcome.collisions = collisions
    outcome.overflowing = overflowing
    outcome.unplaced = sorted(set(unplaced) | failed)
    # Every entry of this space that came from the mod - placed where the
    # lineage put it, or held at its own index because the lineage had no
    # opinion - still names the mod's old IDs and has to be rewritten. Leaving
    # the held ones out is how a technology kept at its index went on naming an
    # effect the patch had displaced: 'Strogulla Fishing Ships Enabler' ended up
    # running 'Lou Chuan (make avail)', so a mod civilization gained a unit
    # nobody meant it to have. The unit space already rewrites both; this space
    # did not.
    container = space.containers(dat)[0]
    roots.extend(entry for entry, _ in placed)
    roots.extend(container[index] for index in kept
                 if index < len(container) and container[index] is not None)


def _place_units(dat: DatFile, context: UpliftContext, resolution: ResolvedSpace,
                 outcome: SpaceOutcome, roots: list, *, owned: bool,
                 target_unit_length: int,
                 target_units: list[list]) -> None:
    """Units live once per civilization, and every table must agree on IDs.

    The patch's own table is the destination either way, so every unit the
    patch added keeps its ID: when the mod owns the civilizations it starts from
    the patch's table for that civilization and the mod's entries are placed on
    top, and otherwise the table is already the patch's. Anything the mod cannot
    place without taking a patch-introduced slot is moved into free space, at
    the same ID in every civilization's table.
    """
    mapping = resolution.mapping
    source_civs = context.source.dat.civs
    highest = max([0] + [new for new in mapping.values() if new >= 0])
    required = max(target_unit_length, highest + 1) if owned else 0
    #: destination slot -> civs whose record the placement took from the mod.
    #: Ownership is recorded here, where the decision is made, because it is
    #: not uniform per id: a slot can hold a RaW record for some civilizations
    #: and the target's own record for others (measured: 34 such slots).
    raw_owned: dict[int, list[int]] = {}
    source_of_slot: dict[int, int] = {
        new: old for old, new in mapping.items() if new >= 0}

    for civ_index, civ in enumerate(dat.civs):
        source_units = (source_civs[civ_index].units
                        if civ_index < len(source_civs) else [])
        if owned:
            civ.units = list(target_units[civ_index]) \
                if civ_index < len(target_units) else []
            if len(civ.units) < required:
                civ.units.extend([None] * (required - len(civ.units)))
        before = len(civ.units)
        (placed, collisions, overflowing, kept, unplaced,
         displaced) = _place_onto_target(
            civ.units, source_units, mapping, True,
            dropped=frozenset(resolution.dropped),
            priority=frozenset(resolution.pinned),
            slots=resolution.displaced)
        if civ_index == 0:
            outcome.kept_in_place = list(kept)
            outcome.displaced = displaced
            outcome.placed = len(placed)
            outcome.collisions = collisions
            outcome.overflowing = overflowing
            outcome.unplaced = unplaced
            outcome.padded = max(0, len(civ.units) - before)
        # The entries the mod contributed - placed where the lineage put them,
        # or held at their own index - are the ones whose references move. The
        # patch's own entries stay exactly as the patch wrote them.
        roots.extend(entry for entry, _ in placed)
        roots.extend(civ.units[index] for index in kept
                     if index < len(civ.units) and civ.units[index] is not None)
        for _entry, slot in placed:
            raw_owned.setdefault(slot, []).append(civ_index)
        for index in kept:
            raw_owned.setdefault(index, []).append(civ_index)

    # A slot the mod claimed for some civilizations cannot keep an unrelated
    # target record in the remaining ones: AoE2:DE requires every non-empty
    # civilization copy of a unit ID to agree on `Unit.type` (mixing Gaia's
    # EyeCandy `type=10` on slots 2037/2039 with playable civilizations'
    # target Building `type=80` crashed the Scenario Editor on load at
    # `AoE2DE_s+0x12690c5`). Where the source itself had no record for a
    # civilization, clear the leftover target entry to `None` so per-civ
    # presence matches the source; if `dat.civs` extends beyond `source_civs`,
    # also clear Gaia-only slots or any leftover record whose `Unit.type`
    # disagrees with the mod's placed record(s).
    for slot, owners in raw_owned.items():
        claimed_civs = set(owners)
        placed_types = {
            unit_type
            for c in claimed_civs
            if slot < len(dat.civs[c].units)
            and dat.civs[c].units[slot] is not None
            and (unit_type := getattr(dat.civs[c].units[slot], 'type', None))
            is not None
        }
        gaia_only = claimed_civs == {0}
        for civ_index, civ in enumerate(dat.civs):
            if civ_index in claimed_civs or slot >= len(civ.units):
                continue
            leftover = civ.units[slot]
            if leftover is None:
                continue
            leftover_type = getattr(leftover, 'type', None)
            if (civ_index < len(source_civs)
                    or gaia_only
                    or (placed_types and leftover_type is not None
                        and leftover_type not in placed_types)):
                civ.units[slot] = None

    if dat.civs:
        assigned = set(mapping.values())
        outcome.inherited = sum(
            1 for index, unit in enumerate(dat.civs[0].units)
            if unit is not None and index not in assigned)

    civ_count = len(dat.civs)
    #: Placement-time ownership *state*, not yet a report. One entry per slot
    #: the placement filled, holding which civilizations' records the mod
    #: supplied. It is state rather than output because later passes replace
    #: records - `_adopt_map_object_records` takes the patch's record for the
    #: objects the map scripts place - and the report has to describe the
    #: *finished* artifact (I-15). `ownership_entries` renders it; a pass that
    #: replaces a record must call `note_adoptions` in the same operation.
    state: list[dict] = []
    for slot in range(max((len(civ.units) for civ in dat.civs), default=0)):
        present = [index for index, civ in enumerate(dat.civs)
                   if slot < len(civ.units) and civ.units[slot] is not None]
        if not present:
            continue
        mine = sorted(raw_owned.get(slot, []))
        state.append({
            'slot': slot,
            'present': present,
            'empty': [index for index in range(civ_count)
                      if index not in present],
            # The placement's own decision, kept as lineage even when a later
            # pass takes the record back from the target.
            'placement_raw': list(mine),
            # The final owner, which later passes may change.
            'raw': list(mine),
            # Only a slot the placement actually filled has a source relation.
            # A slot nobody placed at is the target's own record and gets no
            # source id rather than an inferred one.
            'source_unit_id': source_of_slot.get(slot) if mine else None,
            'final_owner_reason': None,
        })
    return state


def ownership_entries(state: list[dict]) -> list[dict]:
    """Render the compact `unit_ownership` block from ownership state.

    `default_owner` plus the smaller exception list describes the **final**
    owner of every civilization's physical record - what the finished artifact
    holds, which is what Gate F and the restriction translation consume. When a
    later pass replaced a record the placement had taken from the mod, the
    entry also carries the lineage, so a slot that looks target-owned can still
    be explained: `placement_raw_civs`, `adopted_civs` and
    `final_owner_reason` (`map_object_adoption` today).
    """
    entries: list[dict] = []
    for item in state:
        mine = item['raw']
        present = item['present']
        theirs = [index for index in present if index not in mine]
        if not theirs:
            entry = {'default_owner': 'raw'}
        elif not mine:
            entry = {'default_owner': 'target'}
        elif len(theirs) <= len(mine):
            entry = {'default_owner': 'raw', 'target_owned_civs': sorted(theirs)}
        else:
            entry = {'default_owner': 'target', 'raw_owned_civs': sorted(mine)}
        entry.update({
            'destination_unit_id': item['slot'],
            'source_unit_id': item['source_unit_id'],
            # `records` is the number of non-empty physical records this entry
            # represents, so `records + len(empty_civs)` is the civilization
            # count. Stated here because Gate F will rely on it.
            'records': len(present),
            'empty_civs': list(item['empty']),
            'reason': 'placement took the mod record for %d civilization(s)'
                      % len(item['placement_raw']),
        })
        adopted = [civ for civ in item['placement_raw'] if civ not in mine]
        if adopted:
            entry['placement_raw_civs'] = sorted(item['placement_raw'])
            entry['adopted_civs'] = sorted(adopted)
            entry['final_owner_reason'] = (item['final_owner_reason']
                                           or 'later transformation')
        entries.append(entry)
    return entries


def note_adoptions(state: list[dict], positions, reason: str) -> int:
    """Move ownership to the target for records a later pass replaced.

    Called by whatever replaces the record, at the moment it does so (I-15):
    ownership is a fact about which decision produced the record in the finished
    artifact, never something inferred afterwards. The placement's decision
    stays in `placement_raw` as lineage.
    """
    by_slot: dict[int, list[int]] = {}
    for civ_index, slot in positions:
        by_slot.setdefault(slot, []).append(civ_index)
    changed = 0
    for item in state:
        adopted = by_slot.get(item['slot'])
        if not adopted:
            continue
        moved = 0
        for civ in adopted:
            if civ in item['raw']:
                item['raw'].remove(civ)
                moved += 1
        if moved:
            item['final_owner_reason'] = reason
            changed += moved
    return changed


#: Objects the patch scatters over a map by number - herdables, huntables,
#: forage bushes, mines, relics, trees. The map scripts name them by id
#: (`#const SHEEP 594`, `#const BOAR 48`, `#const BERRY_BUSH 59`), so whatever
#: record the DAT holds at that id is what appears on the map - and a record
#: left over from an older patch is not always one the current generator can
#: place.
def _trainable(unit) -> bool:
    """True when a civilization can produce the unit, i.e. it is not scenery."""
    creatable = getattr(unit, 'creatable', None)
    if creatable is None:
        return False
    return any(location.unit_id > 0
               for location in creatable.train_locations)


def map_object_ids(data_dir: Path | str) -> frozenset[int]:
    """The unit ids the shipped random-map scripts place by number.

    Read from the game's own scripts (`resources/_common/drs/gamedata_x2`), so
    the set is what the maps actually address rather than a guess from unit
    classes - which would also drag in predators and heroes the mod has every
    right to have changed.

    Only object constants are returned: terrain constants (`FOREST_OAK_BUSH 20`,
    `FOREST_BUSH 89`), resource/attribute constants (`AMOUNT_WORKSHOP_TRICKLE_*`),
    and the RMS "nothing" sentinel `0` (`WILD_ANIMAL 0`) live in different
    namespaces and must never be mistaken for unit ids.
    """
    folder = (Path(data_dir).parent / 'drs' / 'gamedata_x2')
    if not folder.is_dir():
        return frozenset()
    consts: dict[str, set[int]] = {}
    terrain_names: set[str] = set()
    for path in folder.rglob('*'):
        if not path.is_file() or path.suffix.lower() not in ('.rms', '.inc'):
            continue
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:  # pragma: no cover - unreadable script is not a rule
            continue
        cleaned = RMS_BLOCK_COMMENT.sub(' ', text)
        for match in RMS_TERRAIN_OPERAND.finditer(cleaned):
            terrain_names.add(match.group(1).upper())
        for label, value in RMS_OBJECT_CONSTANT.findall(cleaned):
            upper = label.upper()
            if upper.startswith(RMS_NON_OBJECT_PREFIXES):
                continue
            if any(upper == word or upper.endswith('_' + word)
                   for word in RMS_OBJECT_WORDS):
                num = int(value)
                if num > 0:
                    consts.setdefault(upper, set()).add(num)
    found: set[int] = set()
    for label, values in consts.items():
        if label in terrain_names:
            continue
        found.update(values)
    return frozenset(found)


#: Block comments (`/* ... */`) stripped before scanning RMS constants.
RMS_BLOCK_COMMENT = re.compile(r'/\*.*?\*/', re.DOTALL)

#: `#const SHEEP 594` - the name/ id pairs the map scripts work in.
RMS_OBJECT_CONSTANT = re.compile(r'#const\s+([A-Za-z_][A-Za-z0-9_]*)\s+(\d+)')

#: RMS directives whose operand is a terrain id rather than a unit/object id.
RMS_TERRAIN_OPERAND = re.compile(
    r'\b(?:base_terrain|terrain_type|create_terrain|replace_terrain|'
    r'terrain_to_place_on|beach_terrain|terrain_cost|terrain_size)\s+'
    r'([A-Za-z_][A-Za-z0-9_]*)\b'
)

#: `#const` prefixes belonging to non-unit RMS namespaces (terrains, resources,
#: attributes, strings, civilizations, color/weather presets).
RMS_NON_OBJECT_PREFIXES = (
    'AMOUNT_', 'ATTR_', 'FOREST_', 'TERRAIN_', 'BEACH_', 'WATER_', 'SHALLOWS_',
    'GRASS_', 'DIRT_', 'SNOW_', 'ROAD_', 'UNDERBRUSH_', 'FARMLAND_',
    'PASTURE_', 'POWDER_', 'PLACEHOLDER_TERRAIN_', 'STRING_', 'CIVILISATION_',
    'CC_', 'WD_', 'MAP_',
)

#: The constant names that name an object rather than a tuning number.
RMS_OBJECT_WORDS = ('SHEEP', 'BOAR', 'FORAGE', 'BERRY', 'DEER', 'GOAT', 'COW',
                    'LLAMA', 'TURKEY', 'HUNTABLE', 'HERDABLE', 'WILD_ANIMAL',
                    'GOLD', 'STONE', 'TREE', 'RELIC', 'FISH', 'BUSH', 'PLANT',
                    'MINE')

#: Unit types that are never natural RMS map-placed Gaia objects:
#: 60 = Projectile, 80 = Building (buildings carry civ-specific architecture
#: graphics and balance that must never be overwritten from vanilla civ slots).
NON_MAP_OBJECT_UNIT_TYPES = frozenset({60, 80})


def _target_has_civ_specific_graphics(target_units: list[list],
                                      index: int) -> bool:
    """True when vanilla playable civilizations disagree on standing graphics.

    When a mod ships its own civilization line-up, `target_units[civ_index]`
    belongs to vanilla's civilization at that numeric slot, not the mod's. Any
    unit whose vanilla standing graphic varies across playable civilizations
    (such as architecture-specific buildings) cannot be copied by civ index.
    """
    graphics: set = set()
    for civ_units in target_units[1:]:
        if index >= len(civ_units):
            continue
        record = civ_units[index]
        if record is None:
            continue
        standing = getattr(record, 'standing_graphic', None)
        if standing is not None:
            graphics.add(standing)
            if len(graphics) > 1:
                return True
    return False


#: Pre-VER-8.4 AoE2:DE class-based garrison firepower rules that VER 8.4 moved
#: into `Type50.garrison_firepower` (verified against vanilla VER 8.9: 100% of
#: classes 0, 4, 23, 36, 44 carry these exact values with 0 cross-civ variance).
#: Negative values are flat DPS contributions (`-2.5` = 1 TC arrow / 0.5 Tower
#: arrow per villager; `-1.0` = fishing ship Dock garrison); positive values
#: multiply the garrisoned unit's own DPS (`1.0` for ranged classes).
CLASS_GARRISON_FIREPOWER: dict[int, float] = {
    0: 1.0,    # Archer
    4: -2.5,   # Civilian / Villager
    21: -1.0,  # Fishing Ship
    23: 1.0,   # Conquistador
    36: 1.0,   # Cavalry Archer
    44: 1.0,   # Hand Cannoneer / Slinger
}


def parse_dat_version(value: object) -> tuple[int, ...] | None:
    """Parse a DAT version string/enum (`'VER 8.9'`) into a numeric tuple."""
    if value is None:
        return None
    raw = getattr(value, 'value', value)
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.upper().startswith('VER '):
        text = text[4:].strip()
    parts = text.split('.')
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return None


def populate_garrison_firepower(
        dat: DatFile,
        target_units: list[list],
        *,
        source_version: object,
        raw_owned: set[tuple[int, int]] | None = None,
) -> dict:
    """Populate `Type50.garrison_firepower` when uplifting pre-VER-8.4 DATs.

    AoE2:DE VER 8.4 replaced hardcoded class-based garrison arrow calculations
    with the data-driven `Type50.garrison_firepower` float. When a VER 7.8
    source DAT is parsed and written out as VER 8.9, every mod-owned unit
    defaults to `0.0`, leaving all Town Centers (and extra garrison arrows on
    Towers, Castles, and Docks) completely unable to fire when garrisoned.

    Two-tier deterministic migration (runs only when source < VER 8.4 and
    target >= VER 8.4, so mods authored on VER 8.4+ keep their explicit values):
    1. If the target dataset has a same-identity unit at the same destination
       slot with non-zero `garrison_firepower`, inherit that value (covering
       all inherited Villagers `-2.5`, Archers/Cav Archers/Slingers `1.0` and
       special multipliers, Fishing Ships `-1.0`, and Projectiles `0.8`).
    2. Otherwise, for mod-added Combat (`type == 70`) units in the pre-8.4
       garrison-firing classes (`CLASS_GARRISON_FIREPOWER`), assign the exact
       pre-8.4 engine class value.
    """
    src_ver = parse_dat_version(source_version)
    dst_ver = parse_dat_version(getattr(dat, 'version', None))
    if src_ver is None or dst_ver is None or src_ver >= (8, 4) or dst_ver < (8, 4):
        return {'units': 0, 'records': 0, 'from_target': 0,
                'from_class_default': 0, 'examples': []}

    # Target `garrison_firepower` has 0 cross-civ variance in vanilla VER 8.9;
    # look up the canonical target record at each destination slot once.
    target_by_slot: dict[int, tuple[tuple, float]] = {}
    max_slot = max((len(civ_units) for civ_units in target_units), default=0)
    for slot in range(max_slot):
        for civ_units in target_units:
            if slot >= len(civ_units):
                continue
            record = civ_units[slot]
            if record is None or getattr(record, 'type_50', None) is None:
                continue
            gf = float(getattr(record.type_50, 'garrison_firepower', 0.0) or 0.0)
            if gf != 0.0:
                target_by_slot[slot] = (identity.unit_key(record), gf)
                break

    records = 0
    from_target_slots: set[int] = set()
    from_class_slots: set[int] = set()
    examples: list[dict] = []
    seen_example_slots: set[int] = set()

    for civ_index, civ in enumerate(dat.civs):
        for slot, unit in enumerate(civ.units):
            if unit is None:
                continue
            if raw_owned is not None and (civ_index, slot) not in raw_owned:
                continue
            type_50 = getattr(unit, 'type_50', None)
            if type_50 is None:
                continue
            current_gf = float(getattr(type_50, 'garrison_firepower', 0.0) or 0.0)
            if current_gf != 0.0:
                continue

            chosen: float | None = None
            source_kind: str | None = None
            target_info = target_by_slot.get(slot)
            if target_info is not None \
                    and target_info[0] == identity.unit_key(unit):
                chosen = target_info[1]
                source_kind = 'target'
            elif getattr(unit, 'type', None) == 70:
                cls_val = CLASS_GARRISON_FIREPOWER.get(getattr(unit, 'class_', -1))
                if cls_val is not None:
                    chosen = cls_val
                    source_kind = 'class_default'

            if chosen is None:
                continue
            type_50.garrison_firepower = chosen
            records += 1
            if source_kind == 'target':
                from_target_slots.add(slot)
            else:
                from_class_slots.add(slot)
            if slot not in seen_example_slots and len(examples) < 30:
                seen_example_slots.add(slot)
                examples.append({
                    'unit_id': slot,
                    'name': getattr(unit, 'name', ''),
                    'type': getattr(unit, 'type', None),
                    'class': getattr(unit, 'class_', None),
                    'garrison_firepower': chosen,
                    'source': source_kind,
                })

    return {
        'units': len(from_target_slots | from_class_slots),
        'records': records,
        'from_target': len(from_target_slots),
        'from_class_default': len(from_class_slots),
        'examples': examples,
    }


#: Action types whose target unit / work values were hardcoded in pre-VER-8.4
#: engines (leaving `-1` / `0.0` in VER 7.8 DATs) and became explicit task
#: fields in modern VER 8.x datasets.
ACTION_UNPACK_ATTACK = 125
ACTION_PICKUP_RELIC = 132
ACTION_DROP_RELIC = 136

#: Default VER 8.x parameters for `action_type=125` (Unpack & Attack) when a
#: mod-added packed siege unit has no matching vanilla target slot.
DEFAULT_UNPACK_WORK_VALUE_1 = 50.0
DEFAULT_UNPACK_WORK_VALUE_2 = 1.0
DEFAULT_UNPACK_GATHER_TYPE = 1


def migrate_transform_tasks(dat: DatFile,
                            target_units: list[list],
                            *,
                            source_version: str | None,
                            raw_owned: frozenset | None = None) -> dict:
    """Populate modern VER 8.x fields on legacy VER < 8.4 transform tasks.

    Measured between vanilla Pre-Chronicles (`VER 7.8`) and current AoE2:DE
    (`VER 8.9`), the engine stopped hardcoding transform parameters for three
    task types and moved them into the `Task` rows:

    * `action_type=125` (Unpack & Attack on packed siege units: `331 PTREB`,
      `479 PMANG`, `729 HGOSP`, `730 HBNBP`, `1691 PTREB`): `unit_id` moved
      from `-1` to `building.transform_unit`, `work_value_1` from `0.0` to
      `50.0`, `work_value_2` from `0.0` to `1.0`, and `gather_type` from `0`
      to `1`.
    * `action_type=132` (Pickup Relic on `125 MONKX`) and `action_type=136`
      (Drop Relic on `286 RMONK`): `work_value_1` moved from `0.0` to the
      partner monk unit ID (`286.0` / `125.0`).

    Must run *after* reference remapping and `_enforce_self_index` so that
    `building.transform_unit` already holds the final destination unit ID.
    Only updates rows that still hold the legacy placeholder values (`-1`/`0.0`)
    on RaW-owned records; explicitly configured mod rows and target-owned
    records are never modified.
    """
    src_ver = parse_dat_version(source_version)
    dst_ver = parse_dat_version(getattr(dat, 'version', None))
    if src_ver is None or dst_ver is None or src_ver >= (8, 4) or dst_ver < (8, 4):
        return {'units': 0, 'records': 0, 'unpack_tasks': 0,
                'relic_tasks': 0, 'examples': []}

    # Index target's canonical VER 8.x transform tasks by destination slot.
    target_unpack_by_slot: dict[int, tuple[tuple, tuple[int, float, float, int]]] = {}
    target_relic_by_slot: dict[int, tuple[tuple, dict[tuple[int, int], tuple[float, tuple]]]] = {}
    target_key_by_slot: dict[int, tuple] = {}
    max_slot = max((len(civ_units) for civ_units in target_units), default=0)
    for slot in range(max_slot):
        for civ_units in target_units:
            if slot >= len(civ_units) or civ_units[slot] is None:
                continue
            target_key_by_slot[slot] = identity.unit_key(civ_units[slot])
            break
    for slot in range(max_slot):
        for civ_units in target_units:
            if slot >= len(civ_units):
                continue
            record = civ_units[slot]
            if record is None or getattr(record, 'bird', None) is None:
                continue
            tasks = record.bird.tasks or []
            u_key = identity.unit_key(record)
            for task in tasks:
                if (task.action_type == ACTION_UNPACK_ATTACK
                        and task.unit_id >= 0 and task.work_value_1 > 0.0
                        and slot not in target_unpack_by_slot):
                    target_unpack_by_slot[slot] = (
                        u_key,
                        (task.unit_id, float(task.work_value_1),
                         float(task.work_value_2), int(task.gather_type)),
                    )
                elif (task.action_type in (ACTION_PICKUP_RELIC, ACTION_DROP_RELIC)
                        and task.work_value_1 > 0.0):
                    dest_uid = int(task.work_value_1)
                    dest_key = target_key_by_slot.get(dest_uid)
                    if dest_key is None:
                        continue
                    entry = target_relic_by_slot.get(slot)
                    if entry is None:
                        target_relic_by_slot[slot] = (u_key, {})
                        entry = target_relic_by_slot[slot]
                    entry[1].setdefault(
                        (task.action_type, task.unit_id),
                        (float(task.work_value_1), dest_key),
                    )
            if slot in target_unpack_by_slot or slot in target_relic_by_slot:
                break

    unpack_records = 0
    relic_records = 0
    touched_slots: set[int] = set()
    examples: list[dict] = []
    seen_example_keys: set[tuple[int, int]] = set()

    for civ_index, civ in enumerate(dat.civs):
        for slot, unit in enumerate(civ.units):
            if unit is None:
                continue
            if raw_owned is not None and (civ_index, slot) not in raw_owned:
                continue
            bird = getattr(unit, 'bird', None)
            if bird is None or not bird.tasks:
                continue
            u_key = identity.unit_key(unit)
            building = getattr(unit, 'building', None)
            tf = getattr(building, 'transform_unit', -1) if building is not None else -1

            for task in bird.tasks:
                if (task.action_type == ACTION_UNPACK_ATTACK
                        and task.unit_id == -1
                        and float(task.work_value_1) == 0.0
                        and float(task.work_value_2) == 0.0
                        and int(task.gather_type) == 0):
                    chosen: tuple[int, float, float, int] | None = None
                    source_kind: str | None = None
                    target_info = target_unpack_by_slot.get(slot)
                    if (target_info is not None and target_info[0] == u_key):
                        t_uid, t_wv1, t_wv2, t_gt = target_info[1]
                        if ((tf < 0 or t_uid == tf)
                                and 0 <= t_uid < len(civ.units)
                                and civ.units[t_uid] is not None):
                            chosen = (t_uid, t_wv1, t_wv2, t_gt)
                            source_kind = 'target'
                    if (chosen is None and 0 <= tf < len(civ.units)
                            and civ.units[tf] is not None):
                        chosen = (
                            tf,
                            DEFAULT_UNPACK_WORK_VALUE_1,
                            DEFAULT_UNPACK_WORK_VALUE_2,
                            DEFAULT_UNPACK_GATHER_TYPE,
                        )
                        source_kind = 'transform_unit'
                    if chosen is None:
                        continue
                    task.unit_id, task.work_value_1, task.work_value_2, task.gather_type = chosen
                    unpack_records += 1
                    touched_slots.add(slot)
                    ex_key = (slot, task.action_type)
                    if ex_key not in seen_example_keys and len(examples) < 30:
                        seen_example_keys.add(ex_key)
                        examples.append({
                            'unit_id': slot,
                            'name': getattr(unit, 'name', ''),
                            'action_type': task.action_type,
                            'target_unit_id': chosen[0],
                            'work_value_1': chosen[1],
                            'work_value_2': chosen[2],
                            'gather_type': chosen[3],
                            'source': source_kind,
                        })
                elif (task.action_type in (ACTION_PICKUP_RELIC, ACTION_DROP_RELIC)
                        and float(task.work_value_1) == 0.0):
                    target_relic = target_relic_by_slot.get(slot)
                    if target_relic is None or target_relic[0] != u_key:
                        continue
                    spec = target_relic[1].get((task.action_type, task.unit_id))
                    if spec is None:
                        continue
                    t_wv1, dest_key = spec
                    dest_uid = int(t_wv1)
                    if not (0 <= dest_uid < len(civ.units)):
                        continue
                    dest_unit = civ.units[dest_uid]
                    if dest_unit is None or identity.unit_key(dest_unit) != dest_key:
                        continue
                    task.work_value_1 = t_wv1
                    relic_records += 1
                    touched_slots.add(slot)
                    ex_key = (slot, task.action_type)
                    if ex_key not in seen_example_keys and len(examples) < 30:
                        seen_example_keys.add(ex_key)
                        examples.append({
                            'unit_id': slot,
                            'name': getattr(unit, 'name', ''),
                            'action_type': task.action_type,
                            'work_value_1': t_wv1,
                            'source': 'target',
                        })

    return {
        'units': len(touched_slots),
        'records': unpack_records + relic_records,
        'unpack_tasks': unpack_records,
        'relic_tasks': relic_records,
        'examples': examples,
    }


def _adopt_map_object_records(dat: DatFile, target_units: list[list],
                              object_ids: frozenset[int]) -> list[dict]:
    """Take the patch's record for the objects the map scripts place.

    A total conversion is built on one patch level and inherits everything that
    patch had: for a sheep or a forage bush the mod's copy is simply the *older*
    patch's record, and the mod has no opinion about it. Carrying that copy
    forward leaves the current patch's map generator - which scatters those
    objects by number and validates them against the current data - looking at
    a record written for a different table:

    * `Rome at War`'s deer names terrain-restriction row 1 where the current
      game's deer names row 7, because the mod's row numbering came from its own
      35-row table and the build ships the game's 54-row one;
    * its forage bush has `dead_unit_id = -1` and `undead_graphic = -1` where
      the current game names a stump and a dead-plant graphic;
    * its herdables carry a fifth task row the current game's herdables do not.

    Reported from the game as no herdables, no forage bushes and no boars
    appearing on random maps at all, while campaigns - which place objects
    without that validation - were fine.

    The rule is deliberately narrow, and it is the one the author asked for: a
    record is replaced only when the id is one the map scripts place *and* the
    patch still has a record of the same identity, so nothing that names this id
    changes meaning. Buildings (`type == 80`), projectiles (`type == 60`), and
    any unit with civilization-varying graphics in the target dataset are never
    adopted, so a false-positive RMS constant can never overwrite a mod's
    architecture or combat records. Everything the mod added - its own scenery,
    its own animals, its own units - is left exactly as the mod had it.

    Note that the herdables are trainable: the game gives `SHEEPG`, the cows,
    `GOAT` and `TURKYG` a Town Center train location. "Somebody can train it" is
    therefore not a test for scenery, and the script ids are the whole scope.
    """
    adopted: list[dict] = []
    for index in range(len(dat.civs[0].units)):
        current = dat.civs[0].units[index]
        if current is None or index not in object_ids:
            continue
        if getattr(current, 'type', None) in NON_MAP_OBJECT_UNIT_TYPES:
            continue
        if _target_has_civ_specific_graphics(target_units, index):
            continue
        key = identity.unit_key(current)
        records = []
        for civ_index, civ in enumerate(dat.civs):
            here = civ.units[index] if index < len(civ.units) else None
            replacement = (target_units[civ_index][index]
                           if civ_index < len(target_units)
                           and index < len(target_units[civ_index]) else None)
            if here is None or replacement is None:
                continue
            if identity.unit_key(here) != key \
                    or identity.unit_key(replacement) != key:
                continue
            records.append((civ_index, replacement))
        if not records:
            continue
        for civ_index, replacement in records:
            dat.civs[civ_index].units[index] = copy.deepcopy(replacement)
        adopted.append({'unit_id': index, 'name': current.name,
                        'civilizations': len(records),
                        'positions': [[civ_index, index]
                                      for civ_index, _record in records]})
    return adopted


#: Terrains the mod itself adds: their identity exists nowhere in the
#: destination, so deleting them would discard RaW-authored content. They are
#: carried to new destination slots; a same-named destination terrain is not an
#: acceptable substitute without a proven semantic equivalence.
def _unclaimed_placeholder(dat: DatFile, index: int) -> bool:
    """Is this destination terrain slot carrying no identity of its own?

    The destination's placeholder run is unnamed, artless and unplaced
    (`name=''`, `name_2='g_grs'`, `slp=-1`). A slot that has grown a name or an
    image is somebody's terrain and is never overwritten.
    """
    if not 0 <= index < len(dat.terrain_block.terrains):
        return False
    terrain = dat.terrain_block.terrains[index]
    return (not terrain.name and not terrain.overlay_mask_name
            and terrain.slp == -1 and terrain.terrain_unit_id.count(0)
            == len(terrain.terrain_unit_id))


def carry_raw_owned_terrains(dat: DatFile, source: DatFile) -> list[dict]:
    """Place every mod-added terrain in the earliest unclaimed destination slot.

    The terrain table is **fixed cardinality** on the read side: the parser
    consumes `TERRAIN_COUNT` (200) records and the writer emits no length, so
    appending desynchronises every field after the block. RaW-owned terrains are
    therefore placed *inside* the destination table, starting at the first slot
    beyond the current restriction-vector coverage - the earliest contiguous
    unclaimed destination terrain slots - which is also the cheapest slot set
    for a later vector extension.

    A slot is only used if it still carries no identity of its own. If a future
    game version occupies one, the search moves on rather than overwriting it,
    and the allocation fails if no such slot is left.

    The other half of the precondition - that no target-side consumer claims
    these slots - is measured rather than re-derived here: the shipped map
    scripts place on terrain ids up to 126 and the decoded scenarios up to 111,
    both below the first slot used.
    """
    known = {identity.terrain_key(terrain)
             for terrain in dat.terrain_block.terrains}
    carried: list[dict] = []
    slot = len(dat.terrain_restrictions[0].passable_buildable_dmg_multiplier) \
        if dat.terrain_restrictions else 0
    for index, terrain in enumerate(source.terrain_block.terrains):
        key = identity.terrain_key(terrain)
        if not key[0] and not key[1]:
            continue                      # unnamed placeholder, not an identity
        if key in known:
            continue
        # Bounded on purpose: without the bound the search runs forever when
        # every slot carries an identity, and the clean failure below is
        # unreachable.
        while slot < len(dat.terrain_block.terrains) \
                and not _unclaimed_placeholder(dat, slot):
            slot += 1
        if slot >= len(dat.terrain_block.terrains):
            raise SystemExit(
                f'no unclaimed destination terrain slot left for source '
                f'terrain {index} {terrain.name!r}; every slot from the end of '
                f'the restriction-vector coverage onwards carries an identity')
        dat.terrain_block.terrains[slot] = copy.deepcopy(terrain)
        known.add(key)
        carried.append({
            'source_terrain': index,
            'name': terrain.name,
            'name_2': terrain.name_2,
            'destination_terrain': slot,
            'destination_slot_was': 'unclaimed placeholder, no identity',
            'restriction_behavior': 'pending: the destination restriction '
                                    'vectors do not cover this index',
        })
        slot += 1
    return carried


def widen_restriction_coverage(dat: DatFile, source: DatFile, plan: dict,
                               generated_rows: dict[int, int]) -> list[dict]:
    """Give every restriction row behaviour for the carried RaW terrains.

    The mod adds three terrains (source positions 26, 37, 117), which
    `carry_raw_owned_terrains` places at the earliest unclaimed destination
    slots - 134-136. Until a row covers those positions a unit standing on one
    of those terrains has no defined behaviour, so every row in the table is
    widened by the same three positions.

    The reader sizes *every* row from one global count taken from the header and
    the writer emits it from row 0, so a partial widening desynchronises the
    file: all rows move together or none do.

    Values come from the manifest's plan, which is where the evidence lives:

    * a row the mod has a counterpart for takes the mod's own values at 26/37/117
      - multiplier and pass graphic - because that is the authored intent;
    * a row only the patch has takes the calibrated policy for each carried
      terrain: a behavioural proxy column for 134/135, and for 136 either the
      proxy column or, when no joint proxy exists, the recorded composite
      (multiplier from a column proven on the multiplier axis, pass graphic from
      the source invariant).
    """
    carried = (plan or {}).get('raw_owned_carried')
    if not carried or not dat.terrain_restrictions:
        return []
    source_row_of = {
        entry['destination_restriction']: entry['source_restriction']
        for entry in plan['restrictions']
        if entry['resolution'] == 'equivalent_destination'}
    for source_row, destination_row in (generated_rows or {}).items():
        source_row_of[destination_row] = source_row
    width = len(dat.terrain_restrictions[0].passable_buildable_dmg_multiplier)
    report: list[dict] = []
    for terrain in carried['terrains']:
        report.append({
            'source_terrain': terrain['source_position'],
            'name': terrain['source_terrain'],
            'destination_terrain': terrain['destination_position'],
            'patch_only_policy': terrain['patch_only_rows']['policy'],
            'runtime_sensitive':
                terrain['patch_only_rows']['runtime_sensitive'],
        })
    for index, row in enumerate(dat.terrain_restrictions):
        added_multiplier: list[float] = []
        added_graphics: list = []
        source_row = source_row_of.get(index)
        for terrain in carried['terrains']:
            policy = terrain['patch_only_rows']
            if source_row is not None:
                # The mod's own row answers for this row: source behaviour
                # always wins over an interpolation rule.
                origin = source.terrain_restrictions[source_row]
                added_multiplier.append(
                    origin.passable_buildable_dmg_multiplier[
                        terrain['source_position']])
                added_graphics.append(copy.deepcopy(
                    origin.terrain_pass_graphics[
                        terrain['source_position']]))
                continue
            if policy['policy'] == 'behavioral_proxy':
                column = policy['proxy_column']
                added_multiplier.append(
                    row.passable_buildable_dmg_multiplier[column])
                added_graphics.append(
                    copy.deepcopy(row.terrain_pass_graphics[column]))
                continue
            column = policy['multiplier_policy']['proxy_column']
            added_multiplier.append(
                row.passable_buildable_dmg_multiplier[column])
            graphic = policy['pass_graphic_policy']
            if graphic['policy'] == 'source_invariant':
                record = copy.deepcopy(row.terrain_pass_graphics[column])
                (record.exit_tile_sprite_id, record.enter_tile_sprite_id,
                 record.walk_tile_sprite_id,
                 record.walk_sprite_rate) = graphic['value']
                added_graphics.append(record)
            else:
                raise SystemExit(
                    f'the manifest records no defensible pass-graphic policy '
                    f'for carried terrain {terrain["source_position"]}; '
                    f'refusing to invent one')
        row.passable_buildable_dmg_multiplier.extend(added_multiplier)
        row.terrain_pass_graphics.extend(added_graphics)
    expected = width + len(carried['terrains'])
    assert all(len(item.passable_buildable_dmg_multiplier) == expected
               and len(item.terrain_pass_graphics) == expected
               for item in dat.terrain_restrictions), \
        'every restriction row must be widened together'
    # Keep TerrainBlock.terrains_used_2 synchronised with terrains_used_1 (the
    # restriction-row width emitted from row 0). Leaving terrains_used_2 at the
    # pre-widening count (134 vs 137) causes AoE2:DE to crash when a scenario
    # map places tiles on carried terrain slots 134-136 (measured on Julius
    # Caesar 2 - Crossing the Rhine).
    terrain_block = getattr(dat, 'terrain_block', None)
    if terrain_block is not None and hasattr(terrain_block, 'terrains_used_2'):
        terrain_block.terrains_used_2 = expected
    return report


def raw_owned_records(provenance: list[dict]) -> frozenset[tuple[int, int]]:
    """(civ, slot) pairs the placement decided are RaW-owned.

    Read from the emitted provenance, never from byte equality: a RaW-placed
    record can be byte-identical to the target's (SHEEPG is the fixture), and
    equality says nothing about which decision produced it.
    """
    owned: set[tuple[int, int]] = set()
    for entry in provenance:
        slot = entry['destination_unit_id']
        empty = set(entry.get('empty_civs', []))
        present = {civ for civ in range(entry['records'] + len(empty))
                   if civ not in empty}
        if entry['default_owner'] == 'raw':
            owned |= {(civ, slot) for civ in
                      present - set(entry.get('target_owned_civs', []))}
        else:
            owned |= {(civ, slot) for civ in entry.get('raw_owned_civs', [])}
    return frozenset(owned)


def resolve_restriction_references(dat: DatFile, ownership: frozenset,
                                   translation: dict,
                                   source_rows: frozenset[int] | None = None,
                                   historical_equality: bool = False,
                                   target_units: list[list] | None = None,
                                   generated_rows_out: dict | None = None,
                                   ) -> list[dict]:
    """Point the units that kept a mod record at the resolved restriction rows.

    The resolution comes from `tools/translate_restrictions.py`: rows compared
    by behaviour, not by number. An `equivalent_destination` row is re-pointed
    at the destination row; a `translated` row is generated here (the manifest's
    archetype row plus its explicit per-position overrides) and appended, then
    the units are pointed at it. Units the build took from the patch keep the
    patch's references and are left alone.

    `source_rows` narrows the pass to a declared set of *source* rows, which is
    how a candidate stays inside its acceptance boundary: the manifest knows
    every row whose destination is a proven equivalent, and translating all of
    them at once would silently fold an independently measurable class (row
    11 -> 8 touches 724 per-civ unit records) into a change that said it
    touched two rows. The scope is by row, never by unit name.
    """
    rows = {entry['source_restriction']: entry
            for entry in translation.get('restrictions', [])}
    if source_rows is not None:
        rows = {row: entry for row, entry in rows.items()
                if row in source_rows}
    if generated_rows_out is not None:
        generated_rows_out.clear()
    renumbered: dict[int, int] = {}
    generated: dict[int, int] = {}
    for source_row, entry in rows.items():
        if entry['resolution'] == 'equivalent_destination':
            renumbered[source_row] = entry['destination_restriction']
        elif entry['resolution'] == 'translated':
            archetype = dat.terrain_restrictions[
                entry['translation']['base_destination_restriction']]
            row = copy.deepcopy(archetype)
            for override in entry['translation']['overrides']:
                position = override['terrain_index']
                row.passable_buildable_dmg_multiplier[position] = \
                    override['to']['multiplier']
                if position < len(row.terrain_pass_graphics) \
                        and override['to']['pass_graphic'] is not None:
                    graphic = row.terrain_pass_graphics[position]
                    (graphic.exit_tile_sprite_id,
                     graphic.enter_tile_sprite_id,
                     graphic.walk_tile_sprite_id,
                     graphic.walk_sprite_rate) = override['to']['pass_graphic']
            generated[source_row] = len(dat.terrain_restrictions)
            dat.terrain_restrictions.append(row)
            # The DE format keeps one pointer run per restriction row beside
            # the table; the writer asserts they stay the same length.
            dat.float_ptr_terrain_tables.append(1)
            dat.terrain_pass_graphic_pointers.append(1)
    if generated_rows_out is not None:
        generated_rows_out.update(generated)

    resolved: list[dict] = []
    # Ownership comes from `ownership` - the placement's own decision - and
    # never from comparing the record to the target's. A RaW-placed record whose
    # bytes happen to equal the target's still follows the RaW policy; a
    # target-owned record stays authoritative even if it matches a source
    # record. `theirs == unit` used to decide this here, which silently changed
    # the meaning of ownership.
    #
    # The key is the destination *slot*, because that is the space the emitted
    # provenance is written in (`_place_units` records `destination_unit_id`,
    # `raw_owned_records()` yields slots, Gate F reads them by position). It is
    # not `unit.id`: that field still holds the record's *source* id for every
    # entry the placement moved - `_enforce_self_index` does not run until after
    # this pass - so reading it here asked the question about a different
    # record. Measured on the full build: three displaced ships per
    # civilization (STWR, SWAL, Tessarakonteres) sat on their source ids, whose
    # slots belong to the target, and 105 RaW-owned records were therefore left
    # untranslated while the provenance said `raw` (preserved as the
    # `replica-wide-current` regression fixture).
    changing = set(renumbered) | set(generated)
    for civ_index, civ in enumerate(dat.civs):
        for slot, unit in enumerate(civ.units):
            if unit is None:
                continue
            row = getattr(unit, 'terrain_restriction', None)
            if not isinstance(row, int) or row not in changing:
                continue
            if historical_equality:
                # DIAGNOSTIC ONLY. Reproduces the historical equality-based
                # ownership decision so a historical artifact can be rebuilt
                # byte for byte. It violates I-14 (equal bytes are not
                # ownership), is never the default, and the release gate
                # rejects any artifact carrying it.
                theirs = None
                if target_units is not None and civ_index < len(target_units) \
                        and unit.id < len(target_units[civ_index]):
                    theirs = target_units[civ_index][unit.id]
                if theirs is not None \
                        and identity.unit_key(theirs) == identity.unit_key(unit) \
                        and theirs == unit:
                    continue
            elif (civ_index, slot) not in ownership:
                continue                  # target-owned: leave it authoritative
            wanted = renumbered.get(row, generated.get(row))
            if wanted is None or wanted == row:
                continue
            unit.terrain_restriction = wanted
            resolved.append({'unit': unit.name, 'source_restriction': row,
                             'destination_restriction': wanted,
                             'row_kind': ('equivalent_destination'
                                          if row in renumbered else 'generated')})
    return resolved


def normalise_negative_restrictions(dat: DatFile,
                                    ownership: frozenset) -> list[dict]:
    """Replace `terrain_restriction < 0` with `0` (All) on non-Animated mod units.

    Modern AoE2:DE (`AoE2DE_s+0x12512f1`) indexes `terrain_restrictions[tr]`
    without a `< 0` bounds check when creating an object's passability grid.
    Legacy mods (such as Rome at War's 179 `type=80`, `hp=-1000` dummy
    spawner/trigger/refund buildings) used `terrain_restriction = -1` to mean
    unrestricted. Row `0` (`All`: every terrain multiplier 1.0, no pass
    graphics) has the same unrestricted semantics while staying in bounds.
    `type=20` Animated trail sprites are left alone because vanilla DE uses `-1`
    for them; target-owned records are never modified.
    """
    from .verify import NEGATIVE_RESTRICTION_ALLOWED_TYPES

    if not getattr(dat, 'terrain_restrictions', None):
        return []
    by_slot: dict[int, dict] = {}
    for civ_index, civ in enumerate(dat.civs):
        for slot, unit in enumerate(civ.units):
            if unit is None or (civ_index, slot) not in ownership:
                continue
            row = getattr(unit, 'terrain_restriction', None)
            unit_type = getattr(unit, 'type', None)
            if (not isinstance(row, int) or row >= 0
                    or unit_type in NEGATIVE_RESTRICTION_ALLOWED_TYPES):
                continue
            unit.terrain_restriction = 0
            entry = by_slot.get(slot)
            if entry is None:
                by_slot[slot] = {
                    'slot': slot,
                    'unit': getattr(unit, 'name', ''),
                    'type': unit_type,
                    'source_restriction': row,
                    'destination_restriction': 0,
                    'civ_count': 1,
                }
            else:
                entry['civ_count'] += 1
    return [by_slot[slot] for slot in sorted(by_slot)]


def _enforce_self_index(dat: DatFile) -> int:
    """Keep self-index fields matching the position they now occupy."""
    fixed = 0
    for space_name, field_names in spaces.SELF_INDEX_FIELDS.items():
        for container in spaces.get(space_name).containers(dat):
            for index, entry in enumerate(container):
                if entry is None:
                    continue
                for field_name in field_names:
                    if getattr(entry, field_name, index) != index:
                        setattr(entry, field_name, index)
                        fixed += 1
    return fixed
