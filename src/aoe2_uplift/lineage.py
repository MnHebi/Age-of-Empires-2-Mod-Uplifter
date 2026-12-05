"""Reconstruct how one version's IDs correspond to another version's.

Given the same ID space from two datasets (typically an older base data set
and a newer one), align them on identity keys. Matched pairs are the anchors;
everything between anchors is either an insertion (new-only) or a deletion
(old-only). A shift function is then derived so an ID that no longer matches
exactly can still be placed, with the position marked as inferred rather than
confirmed.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field

from aoe2_uplift import identity
from aoe2_uplift.identity import key_for


@dataclass
class SpaceLineage:
    space: str
    old_length: int
    new_length: int
    #: Confirmed old index -> new index pairs, in ascending old order.
    matches: list[tuple[int, int]]
    #: Old indices with no counterpart in the new data.
    old_only: list[int]
    #: New indices that are additions (free slots from the mod's perspective).
    new_only: list[int]
    #: old index -> new index, including inferred placements.
    mapping: dict[int, int] = field(default_factory=dict)
    #: Subset of `mapping` keys whose placement was inferred, not matched.
    inferred: set[int] = field(default_factory=set)
    #: False when the space has no identity key, so alignment is meaningless.
    has_keys: bool = True

    @property
    def added(self) -> int:
        return len(self.new_only)

    @property
    def removed(self) -> int:
        return len(self.old_only)

    def net_shift(self) -> int:
        return self.new_length - self.old_length

    def summary(self) -> str:
        if not self.has_keys:
            return (f'{self.space}: {self.old_length} -> {self.new_length} '
                    '(no identity key: not alignable, kept as target)')
        return (f'{self.space}: {self.old_length} -> {self.new_length} '
                f'({self.added} added, {self.removed} removed, '
                f'{len(self.matches)} matched, {len(self.inferred)} inferred)')


def _keys(space: str, entries: list) -> list[tuple]:
    return [key_for(space, entry) for entry in entries]


def compute(
    space: str,
    old_entries: list,
    new_entries: list,
    *,
    infer_positions: bool = True,
) -> SpaceLineage:
    """Align two arrays of the same ID space and derive an old -> new mapping."""
    return compute_from_keys(space, _keys(space, old_entries),
                             _keys(space, new_entries),
                             infer_positions=infer_positions)


def compute_from_keys(
    space: str,
    old_keys: list[tuple],
    new_keys: list[tuple],
    *,
    infer_positions: bool = True,
) -> SpaceLineage:
    """The same alignment, given the identity keys instead of the entries.

    A caller measuring a data set that is not loaded - a triage run working
    from cached keys, say - has the keys but not the entries, and the keys are
    all the alignment needs. `compute` is this function plus `key_for`.
    """

    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    matches: list[tuple[int, int]] = []
    old_seen: set[int] = set()
    new_seen: set[int] = set()
    for old_start, new_start, size in matcher.get_matching_blocks():
        for offset in range(size):
            old_index = old_start + offset
            new_index = new_start + offset
            matches.append((old_index, new_index))
            old_seen.add(old_index)
            new_seen.add(new_index)

    old_only = [i for i in range(len(old_keys)) if i not in old_seen]
    new_only = [i for i in range(len(new_keys)) if i not in new_seen]

    lineage = SpaceLineage(
        space=space,
        old_length=len(old_keys),
        new_length=len(new_keys),
        matches=matches,
        old_only=old_only,
        new_only=new_only,
        has_keys=space in identity.KEY_FUNCTIONS,
    )
    lineage.mapping = {old: new for old, new in matches}

    if infer_positions and lineage.has_keys:
        _infer(lineage)
    return lineage


def _infer(lineage: SpaceLineage) -> None:
    """Place unmatched old IDs between their neighbouring anchors.

    A candidate that another anchor or inference already claimed is left
    unplaced rather than colliding: a wrong guess that silently overwrites a
    real entry is worse than an entry the author has to place by hand.
    """
    anchors = lineage.matches
    used = {new for _, new in anchors}
    if not anchors:
        if lineage.old_length == lineage.new_length:
            # Nothing matched but the space is the same size: assume identity.
            for index in range(lineage.old_length):
                lineage.mapping[index] = index
                lineage.inferred.add(index)
        return

    for old_index in lineage.old_only:
        previous = None
        following = None
        for old_anchor, new_anchor in anchors:
            if old_anchor < old_index:
                previous = (old_anchor, new_anchor)
            elif old_anchor > old_index:
                following = (old_anchor, new_anchor)
                break

        if previous is not None:
            candidate = previous[1] + (old_index - previous[0])
        elif following is not None:
            candidate = following[1] - (following[0] - old_index)
        else:  # pragma: no cover - anchors exist so one branch always applies
            continue

        if 0 <= candidate < lineage.new_length and candidate not in used:
            lineage.mapping[old_index] = candidate
            lineage.inferred.add(old_index)
            used.add(candidate)


def shifts(lineage: SpaceLineage) -> dict[int, int]:
    """Distinct (old -> new) deltas, for a compact report of what moved."""
    deltas: dict[int, int] = {}
    for old_index, new_index in sorted(lineage.mapping.items()):
        delta = new_index - old_index
        deltas[delta] = deltas.get(delta, 0) + 1
    return dict(sorted(deltas.items()))
