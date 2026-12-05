"""Where a DAT file stores ID references, and how to rewrite them.

Every ID-bearing field of the DAT model is declared here once. Keeping this as
one table means a remap cannot silently miss a field: `audit()` reports any
integer field in the model that is *not* declared, so gaps are visible instead
of corrupting a mod quietly.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from dataclasses import dataclass

from genieutils.effect import EffectCommand

from aoe2_uplift.effect_commands import COMMAND_REFS, RESOURCE_SPACE

#: (dataclass name, field name) -> ID space. Applies element-wise to list and
#: tuple valued fields automatically.
FIELD_REFS: dict[tuple[str, str], str] = {
    # --- units ---------------------------------------------------------
    # `Unit.id`, `copy_id` and `base_id` are intentionally absent: they are
    # self-indexing fields (spaces.SELF_INDEX_FIELDS), rewritten from the
    # destination position rather than treated as references.
    ('Unit', 'dead_unit_id'): 'unit',
    ('Unit', 'blood_unit_id'): 'unit',
    # `Unit.nothing` is AoE2:DE's `trait_piece` (transform/buildable partner
    # unit ID). Unused entries store `0` (or `-1`), never a reference to unit 0.
    ('Unit', 'nothing'): 'unit',
    ('Unit', 'standing_graphic'): 'graphic',
    ('Unit', 'dying_graphic'): 'graphic',
    ('Unit', 'undead_graphic'): 'graphic',
    ('Unit', 'train_sound'): 'sound',
    ('Unit', 'damage_sound'): 'sound',
    ('Unit', 'selection_sound'): 'sound',
    ('Unit', 'dying_sound'): 'sound',
    ('Unit', 'terrain_restriction'): 'terrain_restriction',
    ('Unit', 'civilization'): 'civ',
    ('Unit', 'placement_terrain'): 'terrain',
    ('Unit', 'placement_side_terrain'): 'terrain',
    # --- buildings -----------------------------------------------------
    ('Building', 'construction_graphic_id'): 'graphic',
    ('Building', 'snow_graphic_id'): 'graphic',
    ('Building', 'destruction_graphic_id'): 'graphic',
    ('Building', 'destruction_rubble_graphic_id'): 'graphic',
    ('Building', 'researching_graphic'): 'graphic',
    ('Building', 'research_completed_graphic'): 'graphic',
    ('Building', 'stack_unit_id'): 'unit',
    ('Building', 'head_unit'): 'unit',
    ('Building', 'transform_unit'): 'unit',
    ('Building', 'pile_unit'): 'unit',
    ('Building', 'foundation_terrain_id'): 'terrain',
    ('Building', 'transform_sound'): 'sound',
    ('Building', 'construction_sound'): 'sound',
    ('BuildingAnnex', 'unit_id'): 'unit',
    # --- creatable / combat --------------------------------------------
    ('Creatable', 'garrison_graphic'): 'graphic',
    ('Creatable', 'spawning_graphic'): 'graphic',
    ('Creatable', 'upgrade_graphic'): 'graphic',
    ('Creatable', 'hero_glow_graphic'): 'graphic',
    ('Creatable', 'idle_attack_graphic'): 'graphic',
    ('Creatable', 'special_graphic'): 'graphic',
    ('Creatable', 'charge_projectile_unit'): 'unit',
    ('Creatable', 'secondary_projectile_unit'): 'unit',
    ('TrainLocation', 'unit_id'): 'unit',
    ('Type50', 'projectile_unit_id'): 'unit',
    ('Type50', 'attack_graphic'): 'graphic',
    ('Type50', 'attack_graphic_2'): 'graphic',
    ('DamageGraphic', 'graphic_id'): 'graphic',
    ('DeadFish', 'walking_graphic'): 'graphic',
    ('DeadFish', 'running_graphic'): 'graphic',
    ('DeadFish', 'tracking_unit'): 'unit',
    ('Bird', 'drop_sites'): 'unit',
    ('Bird', 'attack_sound'): 'sound',
    ('Bird', 'move_sound'): 'sound',
    # --- tasks ---------------------------------------------------------
    ('Task', 'unit_id'): 'unit',
    ('Task', 'terrain_id'): 'terrain',
    ('Task', 'moving_graphic_id'): 'graphic',
    ('Task', 'proceeding_graphic_id'): 'graphic',
    ('Task', 'working_graphic_id'): 'graphic',
    ('Task', 'carrying_graphic_id'): 'graphic',
    ('Task', 'resource_gathering_sound_id'): 'sound',
    ('Task', 'resource_deposit_sound_id'): 'sound',
    # --- graphics / sounds ---------------------------------------------
    ('Graphic', 'sound_id'): 'sound',
    ('GraphicDelta', 'graphic_id'): 'graphic',
    ('GraphicAngleSound', 'sound_id'): 'sound',
    ('GraphicAngleSound', 'sound_id_2'): 'sound',
    ('GraphicAngleSound', 'sound_id_3'): 'sound',
    # --- techs ---------------------------------------------------------
    ('Tech', 'required_techs'): 'tech',
    ('Tech', 'effect_id'): 'effect',
    ('Tech', 'civ'): 'civ',
    ('ResearchLocation', 'location_id'): 'unit',
    # --- civilizations -------------------------------------------------
    # Both of these index `effects`, not `techs`, whatever the names suggest.
    # Every shipped data set settles it by content: the effect at a civ's
    # `tech_tree_id` is named "<Civ> Tech Tree" (the game's Britons 254 is
    # "BRITONS TECH TREE", the official Rome at War mod's Iceni 254 likewise)
    # and the effect at its `team_bonus_id` is named "<Civ> TEAM BONUS" (the
    # game's Britons 399). Remapping them through the *tech* map left the ids in
    # range often enough to look valid while pointing at somebody else's record:
    # the uplifted Han ended up on a tech index that had no effect behind it, and
    # civs whose ids happened to survive pointed at unrelated effects - a tree of
    # one command. Out-of-range is now reported too, because the space is right.
    ('Civ', 'tech_tree_id'): 'effect',
    ('Civ', 'team_bonus_id'): 'effect',
    # --- tech tree graph ----------------------------------------------
    ('TechTreeAge', 'buildings'): 'unit',
    ('TechTreeAge', 'units'): 'unit',
    ('TechTreeAge', 'techs'): 'tech',
    ('BuildingConnection', 'buildings'): 'unit',
    ('BuildingConnection', 'units'): 'unit',
    ('BuildingConnection', 'techs'): 'tech',
    ('BuildingConnection', 'enabling_research'): 'tech',
    ('UnitConnection', 'upper_building'): 'unit',
    ('UnitConnection', 'units'): 'unit',
    ('UnitConnection', 'required_research'): 'tech',
    ('UnitConnection', 'enabling_research'): 'tech',
    ('ResearchConnection', 'upper_building'): 'unit',
    ('ResearchConnection', 'buildings'): 'unit',
    ('ResearchConnection', 'units'): 'unit',
    ('ResearchConnection', 'techs'): 'tech',
    # --- terrain / random maps ----------------------------------------
    ('Terrain', 'terrain_unit_id'): 'unit',
    ('Terrain', 'sound_id'): 'sound',
    ('MapUnit', 'unit'): 'unit',
    ('MapUnit', 'host_terrain'): 'terrain',
    ('MapTerrain', 'terrain'): 'terrain',
    ('MapTerrain', 'placement_terrain'): 'terrain',
    ('MapLand', 'terrain'): 'terrain',
    ('MapInfo', 'base_terrain'): 'terrain',
    ('MapInfo', 'border_south_west'): 'terrain',
    ('MapInfo', 'border_north_west'): 'terrain',
    ('MapInfo', 'border_north_east'): 'terrain',
    ('MapInfo', 'border_south_east'): 'terrain',
}


#: Declared reference fields where `0` is an "unused" sentinel rather than
#: index 0 of the target table.
ZERO_SENTINEL_FIELDS: frozenset[tuple[str, str]] = frozenset({
    ('Unit', 'nothing'),
})


@dataclass(frozen=True)
class Ref:
    """A single mutable ID reference inside a DAT."""

    space: str
    owner: object
    field: str
    index: int | None
    path: str

    @property
    def value(self) -> int:
        value = getattr(self.owner, self.field)
        return value if self.index is None else value[self.index]

    def set(self, value: int) -> None:
        if self.index is None:
            setattr(self.owner, self.field, value)
            return
        seq = getattr(self.owner, self.field)
        if isinstance(seq, tuple):
            items = list(seq)
            items[self.index] = value
            setattr(self.owner, self.field, tuple(items))
        else:
            seq[self.index] = value


def _effect_command_refs(node: EffectCommand, path: str) -> Iterator[Ref]:
    roles = COMMAND_REFS.get(node.type)
    if not roles:
        return
    for param, space in roles.items():
        if space == RESOURCE_SPACE:
            continue
        yield Ref(space=space, owner=node, field=param, index=None,
                  path=f'{path}.{param}')


def iter_refs(root: object,
              skip: frozenset[tuple[str, str]] = frozenset()) -> Iterator[Ref]:
    """Walk `root` and yield every mutable ID reference inside it.

    `skip` names (class, field) pairs to leave out of the walk entirely. The
    one caller that needs it is the civilization list: a civilization carries a
    whole unit table, and that table is a *mix* of the mod's own entries (which
    have to be remapped) and the patch's own entries (which must not be - they
    already name the patch's ids, and the mod's map is written against the
    mod's numbering). Remapping the patch's entries points a patch unit at
    whatever the mod's content moved onto its ids: the luscious bamboo tree
    stood on the mod's Tholos graphic and died into the mod's herder.
    """
    stack: list[tuple[object, str]] = [(root, '')]
    while stack:
        node, path = stack.pop()

        if isinstance(node, EffectCommand):
            yield from _effect_command_refs(node, path)

        if dataclasses.is_dataclass(node) and not isinstance(node, type):
            for spec in dataclasses.fields(node):
                name = spec.name
                child_path = f'{path}.{name}' if path else name
                if (type(node).__name__, name) in skip:
                    continue
                space = FIELD_REFS.get((type(node).__name__, name))
                if space == RESOURCE_SPACE:
                    continue
                if space is not None:
                    value = getattr(node, name)
                    if isinstance(value, (list, tuple)):
                        for index in range(len(value)):
                            yield Ref(space=space, owner=node, field=name,
                                      index=index, path=f'{child_path}[{index}]')
                    else:
                        if (type(node).__name__, name) in ZERO_SENTINEL_FIELDS \
                                and isinstance(value, int) and value == 0:
                            continue
                        yield Ref(space=space, owner=node, field=name,
                                  index=None, path=child_path)
                    # A declared field never needs nested traversal.
                    continue
                stack.append((getattr(node, name), child_path))
            continue

        if isinstance(node, (list, tuple)):
            for index, item in enumerate(node):
                if dataclasses.is_dataclass(item) or isinstance(item, (list, tuple)):
                    stack.append((item, f'{path}[{index}]'))


def apply_remap(root: object, space_maps: dict[str, dict[int, int]],
                skip: frozenset[tuple[str, str]] = frozenset()) -> int:
    """Rewrite every reference in `root` through `space_maps`.

    References whose current value has no entry in the relevant map are left
    untouched, so sentinel values such as ``-1`` and references to data the
    author did not move survive verbatim. Returns the number of rewritten refs.
    """
    changed = 0
    for ref in iter_refs(root, skip):
        mapping = space_maps.get(ref.space)
        if not mapping:
            continue
        current = ref.value
        new = mapping.get(current)
        if new is not None and new != current:
            ref.set(new)
            changed += 1
    return changed


def audit(root: object) -> dict[tuple[str, str], int]:
    """Count occurrences of every integer field that is not declared in FIELD_REFS.

    Anything listed here is data the tool will *not* remap. Review it before
    trusting an uplift: a field that really does hold a unit or graphic ID will
    go stale while everything around it moves.
    """
    counts: dict[tuple[str, str], int] = {}
    stack: list[object] = [root]
    while stack:
        node = stack.pop()
        if dataclasses.is_dataclass(node) and not isinstance(node, type):
            class_name = type(node).__name__
            for spec in dataclasses.fields(node):
                value = getattr(node, spec.name)
                declared = (class_name, spec.name) in FIELD_REFS
                if isinstance(value, bool):
                    continue
                if isinstance(value, int) and not declared:
                    key = (class_name, spec.name)
                    counts[key] = counts.get(key, 0) + 1
                elif isinstance(value, (list, tuple)) and value and isinstance(
                        value[0], int) and not declared:
                    key = (class_name, spec.name)
                    counts[key] = counts.get(key, 0) + len(value)
                elif dataclasses.is_dataclass(value) or isinstance(value, list):
                    stack.append(value)
            continue
        if isinstance(node, (list, tuple)):
            stack.extend(node)
    return counts
