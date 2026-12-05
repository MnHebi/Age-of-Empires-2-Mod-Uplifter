"""Classify every source-mod record against the base game and the target game.

Emits the machine-readable ownership manifest the uplift contract asks for
(`docs/engineering/UPLIFT_CONTRACT.md` §2/§3, `INVARIANTS.md` I-04): for every
record the mod ships that has a counterpart by identity in the contemporary
base or the target game, what it is, what was compared, and what the
destination policy is.

    imported_game_record  no field where the mod's value is its own; the
                          patch's record is the destination record.
    modified_game_record  at least one field where the mod's value is neither
                          the base's nor the target's - i.e. a value only the
                          mod has. The field list is the candidate delta.
    raw_owned             no counterpart in the base: RaW's own content.
    ambiguous             duplicate identity, or no comparable counterpart.

Comparison rule, and why it is not "differs from the base":

The base game data supplied to the uplift (`Pre-Chronicles`, `VER 7.8`) is the
same *format* generation as the mod (`VER 7.8`), so records parse the same way,
but it is not provably the exact revision RaW was authored against - RaW's
sheep agrees with the *target* game on `Bird.drop_sites` while differing from
the base, so base-difference alone is not evidence of an authored change. Each
field is therefore judged with three witnesses: equal to the base, equal to the
target, or equal to neither. Only the last is evidence of a mod-authored value.

Usage:
  py -3.12 tools/classify_ownership.py <base-dat-dir> <source-dat-dir>
                                      <target-dat-dir> [--out FILE]
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from aoe2_uplift import identity, refs, spaces  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402

#: Spaces with a cross-version identity. `unit_header` is excluded on purpose:
#: its identity key is its own position, so there is nothing to match across
#: data sets.
CLASSIFIED_SPACES = ('unit', 'graphic', 'sound', 'tech', 'effect', 'terrain',
                     'civ')

#: Fields that *are* the record's position. They differ between data sets by
#: construction and say nothing about ownership.
SELF_INDEX_FIELDS: dict[str, frozenset[str]] = {
    'unit': frozenset({'id', 'copy_id', 'base_id'}),
    'graphic': frozenset({'id'}),
    'sound': frozenset({'id'}),
    'tech': frozenset(),
    'effect': frozenset(),
    'terrain': frozenset(),
    'civ': frozenset(),
}

#: Fields that hold another classified space wholesale. A civilization carries
#: a whole unit table; comparing it here would report every unit difference
#: twice and say nothing about the civilization record.
NESTED_TABLE_FIELDS: dict[str, frozenset[str]] = {
    'civ': frozenset({'units'}),
}


def tables(dat) -> dict[str, dict[int, object]]:
    """id -> record for every space.

    Built for all spaces, not only the classified ones: naming an id needs the
    table it points into, and several of those (`terrain_restriction`,
    `unit_header`) have no cross-version identity of their own.
    """
    out: dict[str, dict[int, object]] = {}
    for name in spaces.SPACES:
        by_id: dict[int, object] = {}
        for container in spaces.get(name).containers(dat):
            for index, entry in enumerate(container):
                if entry is not None:
                    by_id.setdefault(index, entry)
        out[name] = by_id
    return out


def named(dat, space: str, value: object) -> str:
    """What an id means in this data set, as text that survives a renumber."""
    if not isinstance(value, int) or value < 0:
        return repr(value)
    entry = TABLES[id(dat)][space].get(value)
    if entry is None:
        return f'<nothing at {value}>'
    if space == 'terrain_restriction':
        return (f'row {value} '
                f'({len(entry.passable_buildable_dmg_multiplier)} terrains)')
    if space == 'graphic':
        return f'{entry.name}<{entry.file_name}>'
    if space == 'sound':
        return ','.join(item.filename for item in entry.items[:2])
    return identity.describe_entry(space, entry).split('#')[0].strip()


TABLES: dict[int, dict[str, dict[int, object]]] = {}


def snapshot(dat, space: str, record) -> dict[str, str]:
    """Every comparable field of a record, ID references resolved by meaning."""
    refs_by_path = {ref.path: ref for ref in refs.iter_refs(record)}
    skip = (SELF_INDEX_FIELDS.get(space, frozenset())
            | NESTED_TABLE_FIELDS.get(space, frozenset()))
    out: dict[str, str] = {}
    stack: list[tuple[object, str]] = [(record, '')]
    while stack:
        node, path = stack.pop()
        if not dataclasses.is_dataclass(node) or isinstance(node, type):
            continue
        for spec in dataclasses.fields(node):
            name = spec.name
            child = f'{path}.{name}' if path else name
            if not path and name in skip:
                continue
            value = getattr(node, name)
            ref = refs_by_path.get(child)
            if ref is not None:
                out[child] = f'{ref.space}={named(dat, ref.space, ref.value)}'
                continue
            if isinstance(value, bool):
                out[child] = repr(value)
            elif isinstance(value, (int, float, str)) or value is None:
                out[child] = repr(value)
            elif isinstance(value, (list, tuple)):
                if all(isinstance(item, (int, float, str, bool)) or item is None
                       for item in value):
                    out[child] = repr(tuple(value))
                else:
                    for index, item in enumerate(value):
                        stack.append((item, f'{child}[{index}]'))
            elif dataclasses.is_dataclass(value):
                stack.append((value, child))
    return out


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def classify(base, source, game, space: str) -> tuple[list[dict], dict]:
    """One manifest entry per source record of `space`."""
    by_key: dict[str, dict[tuple, list[int]]] = {}
    for label, dat in (('base', base), ('source', source), ('game', game)):
        found: dict[tuple, list[int]] = {}
        for index, record in TABLES[id(dat)][space].items():
            found.setdefault(identity.key_for(space, record), []).append(index)
        by_key[label] = found

    entries: list[dict] = []
    counts: dict[str, int] = {}
    restriction_worklist: list[dict] = []
    for index, record in sorted(TABLES[id(source)][space].items()):
        key = identity.key_for(space, record)
        base_ids = by_key['base'].get(key, [])
        game_ids = by_key['game'].get(key, [])
        source_ids = by_key['source'].get(key, [])
        entry: dict = {
            'space': space,
            'source_id': index,
            'source_identity': list(key),
            'base_id': base_ids[0] if len(base_ids) == 1 else None,
            'game_id': game_ids[0] if len(game_ids) == 1 else None,
        }
        if len(source_ids) > 1 or len(base_ids) > 1 or len(game_ids) > 1:
            entry['classification'] = 'ambiguous'
            entry['evidence'] = (
                'duplicate identity: '
                f'source {len(source_ids)}, base {len(base_ids)}, '
                f'game {len(game_ids)} records share this name/type')
            entry['destination_policy'] = 'no automatic replacement'
        elif not base_ids:
            entry['classification'] = 'raw_owned'
            entry['evidence'] = (
                'no counterpart in the contemporary base'
                + (f'; the target game has {len(game_ids)} record of the same '
                   f'name' if game_ids else ''))
            entry['destination_policy'] = 'migrate normally'
        else:
            mine = snapshot(source, space, record)
            original = snapshot(base, space, TABLES[id(base)][space][base_ids[0]])
            theirs = (snapshot(game, space, TABLES[id(game)][space][game_ids[0]])
                      if game_ids else {})
            compared = 0
            base_same = game_same = 0
            differences: list[dict] = []
            for field in sorted(set(mine) | set(original) | set(theirs)):
                compared += 1
                value = mine.get(field)
                if field in original and original[field] == value:
                    base_same += 1
                    continue
                if field in theirs and theirs[field] == value:
                    game_same += 1
                    continue
                differences.append({
                    'field': field,
                    'source': value,
                    'base': original.get(field),
                    'game': theirs.get(field),
                })
            entry['fields_compared'] = compared
            entry['fields_equal_to_base'] = base_same
            entry['fields_equal_to_game'] = game_same
            entry['intentional_raw_differences'] = differences[:40]
            entry['difference_count'] = len(differences)
            # A field the target game does not have at all is a structural
            # difference. The supplied base is the same *format* generation but
            # not provably the same *revision*, so structure cannot be settled
            # by comparing against it, and a structural difference is not
            # evidence of an authored value.
            structural = [diff for diff in differences if diff['game'] is None]
            entry['structural_difference_count'] = len(structural)
            if differences and structural:
                entry['classification'] = 'ambiguous'
                entry['destination_policy'] = (
                    'no automatic replacement; a structural difference needs '
                    'explicit review')
                entry['confidence'] = (
                    f'{len(structural)} of {len(differences)} differing fields '
                    f'exist in neither the base nor the target, so intent '
                    f'cannot be established from the supplied base revision')
            elif differences:
                entry['classification'] = 'modified_game_record'
                entry['destination_policy'] = (
                    'start from the current-game record and reapply the reviewed '
                    'delta; do not carry the whole old record forward')
                entry['confidence'] = (
                    'field-level: the listed fields hold a value that is neither '
                    'the base\'s nor the target\'s')
            else:
                entry['classification'] = 'inherited_game_record'
                entry['destination_policy'] = (
                    'use the current-game record for this identity'
                    if game_ids else
                    'the target game dropped this identity: keep the mod\'s '
                    'record or retire it explicitly')
                entry['confidence'] = (
                    f'every one of {compared} compared fields is the base\'s or '
                    f'the target\'s ({base_same} base, {game_same} target)')
        counts[entry['classification']] = counts.get(entry['classification'], 0) + 1
        entries.append(entry)
        if space == 'unit' and entry.get('classification') != 'inherited_game_record':
            restriction = getattr(record, 'terrain_restriction', None)
            if isinstance(restriction, int) and restriction >= 0:
                game_record = (TABLES[id(game)]['unit'].get(game_ids[0])
                               if len(game_ids) == 1 else None)
                restriction_worklist.append({
                    'unit_id': index,
                    'unit': record.name,
                    'classification': entry['classification'],
                    'source_restriction': restriction,
                    'game_restriction':
                        getattr(game_record, 'terrain_restriction', None),
                    'status': 'PENDING: no equivalent destination restriction '
                              'established',
                })
    return entries, {'counts': counts,
                     'terrain_restriction_worklist': restriction_worklist}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base')
    parser.add_argument('source')
    parser.add_argument('target')
    parser.add_argument('--out', default=str(ROOT / 'data' / 'out'
                                             / 'ownership-manifest.json'))
    args = parser.parse_args(argv)

    base = Dataset.load(Path(args.base)).dat
    source = Dataset.load(Path(args.source)).dat
    game = Dataset.load(Path(args.target)).dat
    for dat in (base, source, game):
        TABLES[id(dat)] = tables(dat)

    manifest: dict = {
        'inputs': {
            'base': {'path': str(args.base), 'version': base.version,
                     'sha256': file_hash(Path(args.base)
                                         / 'empires2_x2_p1.dat')},
            'source': {'path': str(args.source), 'version': source.version,
                       'sha256': file_hash(Path(args.source)
                                           / 'empires2_x2_p1.dat')},
            'target': {'path': str(args.target), 'version': game.version,
                       'sha256': file_hash(Path(args.target)
                                           / 'empires2_x2_p1.dat')},
        },
        'comparison_rule': (
            'A field counts against the mod only when its value is neither the '
            'base\'s nor the target\'s. The supplied base is the same format '
            'generation as the mod but not provably the same revision, so a '
            'difference from the base alone is not treated as an authored '
            'change.'),
        'coverage': {
            'spaces': list(CLASSIFIED_SPACES),
            'not_covered': {
                'unit_header': 'its identity key is its own position; there is '
                               'nothing to match across data sets',
            },
            'self_index_fields_ignored': {name: sorted(fields) for name, fields
                                          in SELF_INDEX_FIELDS.items() if fields},
        },
        'records': {},
        'summary': {},
    }
    for space in CLASSIFIED_SPACES:
        entries, summary = classify(base, source, game, space)
        manifest['records'][space] = entries
        manifest['summary'][space] = summary
        counts = ', '.join(f'{name} {count}'
                           for name, count in sorted(summary['counts'].items()))
        print(f'{space:<10} {len(entries):>6} source records: {counts}')
        modified = [entry for entry in entries
                    if entry['classification'] == 'modified_game_record']
        modified.sort(key=lambda entry: -entry['difference_count'])
        for entry in modified[:5]:
            print(f'    modified: {entry["source_identity"][0]!r} '
                  f'{entry["difference_count"]} fields, e.g. '
                  f'{[field["field"] for field in entry["intentional_raw_differences"][:3]]}')

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=1) + '\n', encoding='utf-8')
    worklist = manifest['summary']['unit']['terrain_restriction_worklist']
    print(f'\nterrain-restriction worklist (Gate F): {len(worklist)} units')
    print(f'manifest: {out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
