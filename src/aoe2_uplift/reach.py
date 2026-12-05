"""Inbound reference indexes: who points at a given record, and where from.

An uplift has to hold some records at their existing ID and drop others. Both
decisions are only defensible with evidence about what those IDs are used for,
in three places: the mod's own DAT, the mod's own JSON side data, and the
current base game data. This module builds exactly those indexes, and only for
the IDs being judged, so it stays cheap.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from genieutils.datfile import DatFile

from aoe2_uplift import jsondata, refs

#: How many example locations to keep per referenced ID.
MAX_EXAMPLES = 6

#: ID spaces that are not arrays in the DAT and therefore never remapped.
NON_ARRAY_SPACES = frozenset({'resource'})

#: Fallback patterns for files whose structure cannot be recovered at all.
PAIR_PATTERN = re.compile(r'"([A-Za-z_][A-Za-z_ ]*)"\s*:\s*(-?\d+)')
LIST_PATTERN = re.compile(r'"([A-Za-z_][A-Za-z_ ]*)"\s*:\s*\[([^\]]*)\]')

#: Space name used when a file matched a number but not a known schema, so the
#: hit is evidence the ID is used without evidence of which space it is in.
_UNKNOWN_SPACE = 'unknown'


@dataclass
class InboundIndex:
    """Which records reference a given (space, id), and how often."""

    label: str
    counts: Counter = field(default_factory=Counter)
    examples: dict[tuple[str, int], list[str]] = field(default_factory=dict)

    def add(self, space: str, identifier: int, where: str) -> None:
        key = (space, identifier)
        self.counts[key] += 1
        bucket = self.examples.setdefault(key, [])
        if len(bucket) < MAX_EXAMPLES:
            bucket.append(where)

    def count(self, space: str, identifier: int) -> int:
        return self.counts.get((space, identifier), 0)

    def where(self, space: str, identifier: int) -> list[str]:
        return self.examples.get((space, identifier), [])

    def references(self, space: str, identifier: int) -> bool:
        return (space, identifier) in self.counts


def dat_inbound(dat: DatFile, interesting: dict[str, set[int]],
                label: str) -> InboundIndex:
    """Index references inside a DAT, limited to the IDs in `interesting`."""
    index = InboundIndex(label=label)
    wanted = {space: ids for space, ids in interesting.items() if ids}
    if not wanted:
        return index
    for ref in refs.iter_refs(dat):
        ids = wanted.get(ref.space)
        if not ids:
            continue
        value = ref.value
        if isinstance(value, int) and value in ids:
            index.add(ref.space, value, ref.path)
    return index


def _walk_json(node: object, key_refs: dict[str, str],
               on_reference, path: tuple[str, ...] = ()) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == 'Prerequisite IDs' and isinstance(value, list) \
                    and isinstance(node.get('Prerequisite Types'), list):
                types = node['Prerequisite Types']
                for index, item in enumerate(value):
                    if index >= len(types) or not isinstance(item, int) \
                            or isinstance(item, bool):
                        continue
                    elem_space = jsondata.PREREQUISITE_SPACES.get(
                        str(types[index]))
                    if elem_space is not None:
                        on_reference(elem_space, item, key)
                _walk_json(value, key_refs, on_reference, path + (key,))
                continue
            space = jsondata.space_for_key(node, path, key, key_refs)
            if space is not None:
                if isinstance(value, int) and not isinstance(value, bool):
                    on_reference(space, value, key)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, int) and not isinstance(item, bool):
                            on_reference(space, item, key)
            _walk_json(value, key_refs, on_reference, path + (key,))
        return
    if isinstance(node, list):
        item_path = path[:-1] + (path[-1] + '[]',) if path else ('[]',)
        for item in node:
            _walk_json(item, key_refs, on_reference, item_path)


def json_inbound(directory: Path, interesting: dict[str, set[int]],
                 label: str) -> tuple[InboundIndex, list[str]]:
    """Index ID references in the JSON side data of a data directory.

    Files whose schema is not declared are scanned too, but any hit is recorded
    under the ``unknown`` space: it is evidence that *something* uses that
    number, not evidence about which space it belongs to.
    """
    index = InboundIndex(label=label)
    problems: list[str] = []
    all_ids = set()
    for ids in interesting.values():
        all_ids |= ids

    paths = sorted(directory.glob('*.json'))
    folder = directory / jsondata.CIV_TECH_TREE_DIR
    if folder.is_dir():
        paths += sorted(folder.glob('*.json'))

    for path in paths:
        name = (f'{jsondata.CIV_TECH_TREE_DIR}/{path.name}'
                if path.parent == folder else path.name)
        try:
            document, _ = jsondata.load_json(path)
        except Exception as error:  # noqa: BLE001 - reported, not fatal
            # The structure is gone, but the key/value pairs are still in the
            # text. Scan for them so reachability is not silently unknown.
            hits = _scan_unreadable(path, jsondata.keys_for(name), interesting,
                                    all_ids)
            for space, identifier, where in hits:
                index.add(space, identifier, where)
            if not jsondata.keys_for(name):
                reason = jsondata.NOT_DAT_IDS.get(name)
                problems.append(
                    f'note: {name}: no declared schema, and none needed '
                    f'({reason}); hits from it are reported under '
                    f'"{_UNKNOWN_SPACE}"'
                    if reason else
                    f'{name}: no declared schema, so a hit is reported under '
                    f'"{_UNKNOWN_SPACE}" rather than a specific ID space')
            problems.append(
                f'{name}: {error} '
                f'({len(hits)} reference(s) recovered by pattern scan)')
            continue
        key_refs = jsondata.keys_for(name)
        if not key_refs:
            reason = jsondata.NOT_DAT_IDS.get(name)
            problems.append(
                f'note: {name}: no declared schema, and none needed ({reason}); '
                f'numeric values are only matched under "{_UNKNOWN_SPACE}"'
                if reason else
                f'{name}: readable but has no declared schema; numeric values '
                f'are only matched under "{_UNKNOWN_SPACE}"')

        def on_reference(space: str, identifier: int, key: str,
                         *, _name: str = name) -> None:
            if identifier in interesting.get(space, ()):
                index.add(space, identifier, f'{_name}:{key}')

        def on_unknown(identifier: int, key: str, *, _name: str = name) -> None:
            if identifier in all_ids:
                index.add('unknown', identifier, f'{_name}:{key}')

        if key_refs:
            _walk_json(document, key_refs, on_reference)
        else:
            # Declared-schema misses are worth knowing about on their own.
            def probe(identifier: int, key: str, *, _name: str = name) -> None:
                on_unknown(identifier, key)

            _walk_any_number(document, probe)
    return index, problems


def _walk_any_number(node: object, on_number) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, int) and not isinstance(value, bool):
                on_number(value, key)
            _walk_any_number(value, on_number)
        return
    if isinstance(node, list):
        for item in node:
            _walk_any_number(item, on_number)


def _scan_unreadable(path: Path, key_refs: dict[str, str],
                     interesting: dict[str, set[int]],
                     all_ids: set[int]) -> list[tuple[str, int, str]]:
    """Recover `"Key": value` and `"Key": [values]` pairs from broken JSON."""
    try:
        text = path.read_text(encoding='utf-8-sig')
    except OSError:
        return []
    hits: list[tuple[str, int, str]] = []
    for pattern, is_list in ((PAIR_PATTERN, False), (LIST_PATTERN, True)):
        for match in pattern.finditer(text):
            key = match.group(1)
            space = key_refs.get(key)
            body = match.group(2)
            values = ([int(part) for part in re.findall(r'-?\d+', body)]
                      if is_list else [int(body)])
            for value in values:
                if space is not None and value in interesting.get(space, ()):
                    hits.append((space, value,
                                 f'{path.name}:{key} (pattern scan)'))
                elif value in all_ids:
                    # The key is not in a schema we know, so the space is
                    # unknown: evidence the number is used, nothing more.
                    hits.append((_UNKNOWN_SPACE, value,
                                 f'{path.name}:{key} (pattern scan, untyped)'))
    return hits
