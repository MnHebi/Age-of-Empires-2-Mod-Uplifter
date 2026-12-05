"""ID spaces inside an AoE2 DE DAT file.

An "ID space" is an array whose element positions *are* the IDs that other
data refers to. Uplifting a mod means deciding, for each space, how old IDs map
onto new ones.

Most spaces have exactly one backing array. `unit` is special: every
civilization carries its own copy of the unit table, and a unit ID means the
same position in *all* of them, so all containers must be permuted together.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from genieutils.datfile import DatFile


@dataclass(frozen=True)
class Space:
    """A remappable ID space backed by one or more parallel arrays."""

    name: str
    label: str
    containers: Callable[[DatFile], list[list]]
    #: Replace the backing arrays wholesale (used when a plan gives the mod
    #: ownership of a space rather than placing its entries onto the patch's).
    assign: Callable[[DatFile, list[list]], None]
    #: True when the array is sparse (entries may legitimately be None).
    sparse: bool = False
    #: True when the file format can represent an empty slot. Only the spaces
    #: read with a pointer array (units, graphics) can; writing None into the
    #: others would desync the file, because they are written as a plain run.
    allows_empty: bool = False
    #: False when the entries of this space must all share one shape, because a
    #: single header field describes the whole array. Terrain restrictions are
    #: the case that matters: `terrains_used` is taken from the *first* entry
    #: and applies to every entry, so mixing a mod entry (118 terrains) into a
    #: patch array (200 terrains) silently desyncs the entire file.
    allows_mixed: bool = True
    #: Exact length when the engine treats the array as a fixed-size legacy
    #: table: entries beyond the array cannot exist.
    fixed_length: int | None = None

    def length(self, dat: DatFile) -> int:
        lists = self.containers(dat)
        return max((len(item) for item in lists), default=0)


SPACES: dict[str, Space] = {
    space.name: space
    for space in [
        Space(
            name='unit',
            label='Units',
            containers=lambda dat: [civ.units for civ in dat.civs],
            assign=lambda dat, lists: [
                setattr(civ, 'units', lists[index])
                for index, civ in enumerate(dat.civs)
                if index < len(lists)],
            allows_empty=True,
        ),
        Space(
            name='graphic',
            label='Graphics',
            containers=lambda dat: [dat.graphics],
            assign=lambda dat, lists: setattr(dat, 'graphics', lists[0]),
            sparse=True,
            allows_empty=True,
        ),
        Space(name='sound', label='Sounds',
              containers=lambda dat: [dat.sounds],
              assign=lambda dat, lists: setattr(dat, 'sounds', lists[0])),
        Space(name='tech', label='Technologies',
              containers=lambda dat: [dat.techs],
              assign=lambda dat, lists: setattr(dat, 'techs', lists[0])),
        Space(name='effect', label='Effects',
              containers=lambda dat: [dat.effects],
              assign=lambda dat, lists: setattr(dat, 'effects', lists[0])),
        Space(
            name='terrain_restriction',
            label='Terrain restrictions',
            containers=lambda dat: [dat.terrain_restrictions],
            assign=lambda dat, lists: setattr(dat, 'terrain_restrictions', lists[0]),
            allows_mixed=False,
        ),
        Space(
            name='terrain',
            label='Terrains',
            containers=lambda dat: [dat.terrain_block.terrains],
            assign=lambda dat, lists: setattr(dat.terrain_block, 'terrains', lists[0]),
        ),
        Space(
            name='player_colour',
            label='Player colours',
            containers=lambda dat: [dat.player_colours],
            assign=lambda dat, lists: setattr(dat, 'player_colours', lists[0]),
        ),
        Space(
            name='unit_header',
            label='Unit commands (legacy table)',
            containers=lambda dat: [dat.unit_headers],
            assign=lambda dat, lists: setattr(dat, 'unit_headers', lists[0]),
            fixed_length=1701,
        ),
        Space(name='civ', label='Civilizations',
              containers=lambda dat: [dat.civs],
              assign=lambda dat, lists: setattr(dat, 'civs', lists[0])),
    ]
}

#: Fields that must always equal an entry's own array position rather than
#: referring to some *other* entry. Verified across the shipped base data, the
#: Chronicles mode data and a large total-conversion mod: every one of these
#: equalled its index in all three (`tools/probe_invariants.py`).
SELF_INDEX_FIELDS: dict[str, tuple[str, ...]] = {
    'unit': ('id', 'copy_id', 'base_id'),
    'graphic': ('id',),
    'sound': ('id',),
}


def get(name: str) -> Space:
    try:
        return SPACES[name]
    except KeyError:  # pragma: no cover - programmer error
        raise KeyError(f'unknown ID space {name!r}; known: {sorted(SPACES)}') from None


def space_lengths(dat: DatFile) -> dict[str, int]:
    """Length of every space in `dat`, for sizing remap tables."""
    return {name: space.length(dat) for name, space in SPACES.items()}
