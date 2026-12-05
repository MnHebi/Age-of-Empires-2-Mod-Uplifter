"""The author's decisions about where a mod's content lands.

A plan is a reviewable, editable JSON document. It never contains data copied
out of a DAT: only policies and per-ID overrides, so it stays small, diffable,
and safe to keep in version control next to the mod.

Three levels of control, from general to specific:

``policy``
    What happens to a whole ID space: ``follow`` (use the patch lineage),
    ``source`` (keep the mod's array as-is) or ``target`` (take the new base's).
``overrides``
    Per entry: an explicit new ID, ``"keep"`` to pin an entry at its current
    ID, or ``"drop"`` to leave it out.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from aoe2_uplift import spaces

#: Values an override may take.
KEEP = 'keep'
DROP = 'drop'

POLICIES = ('follow', 'source', 'target')

#: Spaces whose array the mod wholly owns by default: a data mod defines its
#: own civilization line-up, and reordering units must not silently add the
#: patch's civilizations back on the end.
DEFAULT_SOURCE_SPACES = ('civ',)


@dataclass
class SpacePlan:
    space: str
    policy: str = 'follow'
    #: old ID -> new ID, or the strings "keep" / "drop".
    overrides: dict[int, int | str] = field(default_factory=dict)

    def validate(self) -> None:
        if self.policy not in POLICIES:
            raise ValueError(
                f'{self.space}: policy must be one of {POLICIES}, got {self.policy!r}')
        for old, new in self.overrides.items():
            if isinstance(new, str) and new not in (KEEP, DROP):
                raise ValueError(
                    f'{self.space}: override for {old} must be an ID, '
                    f'"{KEEP}" or "{DROP}", got {new!r}')

    def to_json(self) -> dict:
        return {
            'policy': self.policy,
            'overrides': {str(old): new for old, new in sorted(self.overrides.items())},
        }

    @classmethod
    def from_json(cls, space: str, payload: dict) -> 'SpacePlan':
        overrides: dict[int, int | str] = {}
        for old, new in (payload.get('overrides') or {}).items():
            overrides[int(old)] = new if isinstance(new, str) else int(new)
        return cls(space=space, policy=payload.get('policy', 'follow'),
                   overrides=overrides)


@dataclass
class Plan:
    """A complete uplift plan for one mod against one patch level."""

    source: str
    target: str
    #: The base game data the mod was built against, when the author supplied
    #: it. Lineage is then computed between two real game versions instead of
    #: being inferred from the mod, which makes every placement exact.
    base: str = ''
    spaces: dict[str, SpacePlan] = field(default_factory=dict)
    notes: str = ''
    #: Neutralise technologies inherited from the patch that name a
    #: civilization the mod does not have. They belong to nobody, so leaving
    #: them as-is keeps a dangling index; `civ` therefore goes to -1 *and* the
    #: record loses its research location, because -1 in that field means "not
    #: civ-specific" (available to every civilization), not "unavailable". The
    #: mod's own records are never touched unless `neutralise_owned_civ_refs`
    #: asks.
    neutralise_foreign_civ_refs: bool = True
    #: The mod's *own* out-of-range `civ` indices (techs it inherited from the
    #: base it was built on, naming civilizations its own line-up dropped) are
    #: inert as shipped, so the default leaves them exactly as the mod wrote
    #: them. Setting this makes them consistent with the foreign ones: `civ`
    #: becomes -1, the research location is dropped (otherwise the record
    #: becomes researchable by every civilization) and `verify` reports no
    #: out-of-range reference at all.
    neutralise_owned_civ_refs: bool = False

    @classmethod
    def blank(cls, source: str, target: str, base: str = '') -> 'Plan':
        plan = cls(source=source, target=target, base=base)
        for name in spaces.SPACES:
            policy = 'source' if name in DEFAULT_SOURCE_SPACES else 'follow'
            plan.spaces[name] = SpacePlan(space=name, policy=policy)
        return plan

    def space(self, name: str) -> SpacePlan:
        if name not in self.spaces:
            policy = 'source' if name in DEFAULT_SOURCE_SPACES else 'follow'
            self.spaces[name] = SpacePlan(space=name, policy=policy)
        return self.spaces[name]

    def pin(self, space: str, old_id: int, new_id: int) -> None:
        """Send one entry to an explicit ID."""
        self.space(space).overrides[old_id] = int(new_id)

    def keep(self, space: str, old_id: int) -> None:
        """Hold one entry at its current ID, ignoring the patch lineage."""
        self.space(space).overrides[old_id] = KEEP

    def drop(self, space: str, old_id: int) -> None:
        """Leave one entry out of the uplifted data."""
        self.space(space).overrides[old_id] = DROP

    def validate(self) -> None:
        for space_plan in self.spaces.values():
            space_plan.validate()

    def to_json(self) -> dict:
        return {
            'source': self.source,
            'target': self.target,
            'base': self.base,
            'notes': self.notes,
            'neutralise_foreign_civ_refs': self.neutralise_foreign_civ_refs,
            'neutralise_owned_civ_refs': self.neutralise_owned_civ_refs,
            'spaces': {name: plan.to_json()
                       for name, plan in sorted(self.spaces.items())},
        }

    @classmethod
    def from_json(cls, payload: dict) -> 'Plan':
        plan = cls(source=payload.get('source', ''),
                   target=payload.get('target', ''),
                   base=payload.get('base', ''),
                   notes=payload.get('notes', ''))
        plan.neutralise_foreign_civ_refs = payload.get(
            'neutralise_foreign_civ_refs', True)
        plan.neutralise_owned_civ_refs = payload.get(
            'neutralise_owned_civ_refs', False)
        for name, space_payload in (payload.get('spaces') or {}).items():
            plan.spaces[name] = SpacePlan.from_json(name, space_payload)
        plan.validate()
        return plan

    def save(self, path: Path | str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_json(), indent=2) + '\n',
                          encoding='utf-8')
        return target

    @classmethod
    def load(cls, path: Path | str) -> 'Plan':
        return cls.from_json(json.loads(Path(path).read_text(encoding='utf-8')))

    def resolve(self, lineages: dict) -> dict[str, 'ResolvedSpace']:
        """Concrete per-ID decisions for this plan given computed lineages."""
        return resolve(self, lineages)


@dataclass
class ResolvedSpace:
    """A plan entry turned into concrete per-ID decisions for one space."""

    space: str
    policy: str
    #: old ID -> new ID for entries that are placed.
    mapping: dict[int, int]
    #: old IDs deliberately left out.
    dropped: set[int]
    #: old IDs whose placement came from lineage interpolation, not a match.
    inferred: set[int]
    #: old IDs the author pinned explicitly.
    pinned: set[int]
    #: old ID -> the free slot it had to move to, for an entry whose lineage
    #: placement landed on content the patch added (`uplift.resolve_placement`).
    displaced: dict[int, int] = field(default_factory=dict)

    @property
    def unresolved(self) -> list[int]:
        """Entries that would collide and need an author decision."""
        counts: dict[int, list[int]] = {}
        for old, new in self.mapping.items():
            counts.setdefault(new, []).append(old)
        return sorted(new for new, olds in counts.items() if len(olds) > 1)


def resolve(plan: Plan, lineages: dict) -> dict[str, ResolvedSpace]:
    """Turn a plan plus computed lineages into concrete mapping tables."""
    plan.validate()
    resolved: dict[str, ResolvedSpace] = {}
    for name in spaces.SPACES:
        space_plan = plan.space(name)
        lineage = lineages.get(name)
        mapping: dict[int, int] = {}
        inferred: set[int] = set()
        dropped: set[int] = set()
        pinned: set[int] = set()

        if space_plan.policy == 'follow' and lineage is not None:
            mapping.update(lineage.mapping)
            inferred.update(lineage.inferred)

        for old_id, decision in space_plan.overrides.items():
            pinned.add(old_id)
            inferred.discard(old_id)
            if decision == DROP:
                mapping.pop(old_id, None)
                dropped.add(old_id)
            elif decision == KEEP:
                mapping[old_id] = old_id
            else:
                mapping[old_id] = int(decision)

        resolved[name] = ResolvedSpace(
            space=name,
            policy=space_plan.policy,
            mapping=mapping,
            dropped=dropped,
            inferred=inferred,
            pinned=pinned,
        )
    return resolved
