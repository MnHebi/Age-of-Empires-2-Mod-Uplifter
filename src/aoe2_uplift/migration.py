"""Classify every record the uplift held or dropped, with evidence.

For each such record this answers, from data rather than assumption:

* what the *current base* has at that same numeric ID (nothing, the same
  record, a different record, or nothing because the ID is past the end);
* whether the raw mod's own DAT references the ID, and where from;
* whether the raw mod's JSON side data references it;
* whether the generated side data references it;
* whether the current base's own DAT and side data use that ID.

That is what separates a deliberate shadow of modern base content from a
harmless collision, and an orphan that can be omitted from one that is
reachable and therefore must not be thrown away.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from aoe2_uplift import reach, spaces
from aoe2_uplift.dataset import Dataset
from aoe2_uplift.identity import describe_entry, key_for

SCHEMA = 'aoe2-uplift/migration-report'
SCHEMA_VERSION = 1


def _identity_label(space: str, entry: object) -> str:
    if entry is None:
        return ''
    return repr(key_for(space, entry))


def assess(context, uplift_report, *, target_dir: Path,
           source_dir: Path | None = None,
           generated_dir: Path | None = None,
           uplifted_dat=None,
           tech_reference_limit: int = 2000) -> dict:
    """Build the machine-readable migration and collision report.

    Both sides are re-read from disk. The uplift mutates what it is given: the
    target's civilization list is replaced and, because the mod owns its unit
    tables, the source's unit tables are permuted in place. By the time this
    runs, `context.source.dat` is a half-permuted hybrid and
    `context.target.dat` holds the mod's records. The questions here are what
    the *raw mod* referenced and what the *base* had, so both are loaded fresh.
    """
    raw = Dataset.load(source_dir or context.source.data_dir)
    pristine_target = Dataset.load(target_dir)

    interesting: dict[str, set[int]] = {}
    for space, outcome in uplift_report.outcomes.items():
        ids = set(outcome.kept_in_place) | set(outcome.unplaced)
        if ids:
            interesting[space] = ids

    indexes = {
        'raw_mod_dat': reach.dat_inbound(raw.dat, interesting,
                                        'raw_mod_dat'),
        'current_base_dat': reach.dat_inbound(pristine_target.dat, interesting,
                                              'current_base_dat'),
    }
    if context.based_on_supplied_base:
        indexes['based_on_dat'] = reach.dat_inbound(
            context.base.dat, interesting, 'based_on_dat')

    side_problems: list[str] = []
    side_notes: list[str] = []
    for label, directory in (('raw_mod_sidecar', raw.data_dir),
                             ('current_base_sidecar', pristine_target.data_dir)):
        index, problems = reach.json_inbound(directory, interesting, label)
        indexes[label] = index
        for message in problems:
            if message.startswith('note: '):
                side_notes.append(message[len('note: '):])
            else:
                side_problems.append(message)
    if generated_dir is not None:
        index, problems = reach.json_inbound(generated_dir, interesting,
                                             'generated_sidecar')
        indexes['generated_sidecar'] = index
        for message in problems:
            if message.startswith('note: '):
                side_notes.append(message[len('note: '):])
            else:
                side_problems.append(message)

    held: list[dict] = []
    unplaced: list[dict] = []
    for space, outcome in uplift_report.outcomes.items():
        entries = raw.entries(space)
        target_entries = pristine_target.entries(space)
        for fate, ids in (('kept_at_raw_id', outcome.kept_in_place),
                          ('dropped', outcome.unplaced)):
            for raw_id in ids:
                record = _classify(space, raw_id, fate, entries, target_entries,
                                   indexes)
                (held if fate == 'kept_at_raw_id' else unplaced).append(record)

    outliers = _civ_reference_outliers(uplifted_dat or context.target.dat,
                                       tech_reference_limit)
    return {
        'schema': SCHEMA,
        'schema_version': SCHEMA_VERSION,
        'source': {
            'data_dir': str(raw.data_dir),
            'version': raw.dat.version,
        },
        'target': {
            'data_dir': str(pristine_target.data_dir),
            'version': pristine_target.dat.version,
        },
        'based_on': ({
            'data_dir': str(context.base.data_dir),
            'version': context.base.dat.version,
        } if context.based_on_supplied_base else None),
        'preservation_policy': (
            'unchanged from the current default: mapped records are placed at '
            'their mapped ID, records the lineage could not place are held at '
            'the ID they already have when that slot is free, and anything '
            'else is dropped in favour of the base record at that ID. No '
            'semantic remap was performed.'),
        'counts': {
            'held_at_raw_id': len(held),
            'dropped': len(unplaced),
            'dropped_reachable': sum(1 for record in unplaced
                                     if record['reachable_in_raw_mod']),
            'dropped_orphans': sum(1 for record in unplaced
                                   if not record['reachable_in_raw_mod']),
            'held_shadowing_base': sum(
                1 for record in held
                if record['target_record_kind'] == 'different'),
            'held_collision_free': sum(
                1 for record in held
                if record['target_record_kind'] in ('empty', 'beyond_range')),
        },
        'held_records': held,
        'dropped_records': unplaced,
        'civ_reference_outliers': outliers,
        'side_data_schema_notes': side_notes,
        'side_data_reachability_problems': side_problems,
    }


def _classify(space: str, raw_id: int, fate: str, entries: list,
              target_entries: list, indexes: dict) -> dict:
    entry = entries[raw_id] if 0 <= raw_id < len(entries) else None

    if raw_id >= len(target_entries):
        kind = 'beyond_range'
        target_entry = None
    else:
        target_entry = target_entries[raw_id]
        if target_entry is None:
            kind = 'empty'
        elif key_for(space, target_entry) == key_for(space, entry):
            kind = 'same_record'
        else:
            kind = 'different'

    def count(label: str) -> int:
        index = indexes.get(label)
        return index.count(space, raw_id) if index else 0

    raw_dat = count('raw_mod_dat')
    raw_sidecar = count('raw_mod_sidecar')
    generated = count('generated_sidecar')
    base_dat = count('current_base_dat')
    base_sidecar = count('current_base_sidecar')
    based_on_dat = count('based_on_dat')
    # Hits from files whose schema is unknown: evidence the number is used, not
    # evidence about which ID space it belongs to.
    sidecar_index = indexes.get('raw_mod_sidecar')
    untyped_where = (sidecar_index.where(reach._UNKNOWN_SPACE, raw_id)
                     if sidecar_index is not None else [])
    raw_sidecar_untyped = len(untyped_where)

    reachable = bool(raw_dat or raw_sidecar)
    referenced_by = (indexes['raw_mod_dat'].where(space, raw_id)
                     + indexes['raw_mod_sidecar'].where(space, raw_id))

    if fate == 'kept_at_raw_id':
        if kind == 'different':
            classification = 'shadows_base_content'
        elif kind in ('empty', 'beyond_range'):
            classification = 'collision_free'
        else:
            classification = 'same_record_as_base'
    else:
        if reachable:
            classification = 'dropped_but_referenced_by_mod'
        elif base_dat or base_sidecar:
            classification = 'orphan_base_uses_that_id'
        else:
            classification = 'orphan_unused'

    return {
        'space': space,
        'raw_id': raw_id,
        'fate': fate,
        'classification': classification,
        'record': describe_entry(space, entry)[:120],
        'identity': _identity_label(space, entry),
        'target_record_kind': kind,
        'target_record': describe_entry(space, target_entry)[:120],
        'target_identity': _identity_label(space, target_entry),
        'reachable_in_raw_mod': reachable,
        'raw_mod_dat_refs': raw_dat,
        'raw_mod_sidecar_refs': raw_sidecar,
        'raw_mod_sidecar_untyped_refs': raw_sidecar_untyped,
        'generated_sidecar_refs': generated,
        'current_base_dat_refs': base_dat,
        'current_base_sidecar_refs': base_sidecar,
        'based_on_dat_refs': based_on_dat,
        'current_base_slot_used': bool(base_dat or base_sidecar),
        'referenced_by': referenced_by,
        'untyped_reference_evidence': untyped_where,
        'needs_decision': fate == 'dropped' and (reachable or bool(untyped_where)),
    }


def _civ_reference_outliers(dat, limit: int) -> dict:
    """Technologies whose `civ` index is past the mod's own civilization list.

    These are patch technologies for civilizations the mod replaced. They are
    deliberately left exactly as they are for the first test build: inert, not
    repaired. Relocating or re-pointing them would be a semantic change.
    """
    civ_count = len(dat.civs)
    outliers = []
    for index, tech in enumerate(dat.techs):
        if tech.civ >= civ_count:
            outliers.append({
                'tech_id': index,
                'name': tech.name,
                'civ': tech.civ,
                'civ_count': civ_count,
            })
            if len(outliers) >= limit:
                break
    return {
        'treatment': 'preserved_unchanged',
        'rationale': (
            'the mod ships its own civilization line-up, so these are the '
            'patch\'s civ-specific technologies for civilizations the mod '
            'does not have; they are inert. The mod already ships references '
            'of exactly this shape.'),
        'civ_count': civ_count,
        'count': len(outliers),
        'entries': outliers,
    }


def summarise(report: dict, held_limit: int = 8) -> str:
    """A short human-readable digest of the migration report."""
    counts = report['counts']
    lines = [
        f'held at raw ID : {counts["held_at_raw_id"]} '
        f'({counts["held_shadowing_base"]} shadow base content, '
        f'{counts["held_collision_free"]} collision-free)',
        f'dropped        : {counts["dropped"]} '
        f'({counts["dropped_reachable"]} referenced by the mod, '
        f'{counts["dropped_orphans"]} orphans)',
    ]
    outliers = report['civ_reference_outliers']
    lines.append(f'civ outliers   : {outliers["count"]} technologies '
                 f'({outliers["treatment"]})')

    shadowing = [record for record in report['held_records']
                 if record['classification'] == 'shadows_base_content']
    if shadowing:
        lines.append('')
        lines.append(f'records shadowing current base content '
                     f'({len(shadowing)} total), first {held_limit}:')
        by_space: dict[str, int] = {}
        for record in shadowing:
            by_space[record['space']] = by_space.get(record['space'], 0) + 1
        lines.append('  by space: ' + ', '.join(
            f'{space}={count}' for space, count in sorted(by_space.items())))
        for record in shadowing[:held_limit]:
            lines.append(
                f'  {record["space"]}[{record["raw_id"]}] {record["record"]} '
                f'shadows {record["target_record"]}')

    decisions = [record for record in report['dropped_records']
                 if record['needs_decision']]
    if decisions:
        lines.append('')
        lines.append(f'dropped records the mod still references '
                     f'({len(decisions)}), each needs a decision:')
        for record in decisions:
            lines.append(
                f'  {record["space"]}[{record["raw_id"]}] {record["record"]} '
                f'({record["raw_mod_dat_refs"]} dat refs, '
                f'{record["raw_mod_sidecar_refs"]} sidecar refs) '
                f'e.g. {record["referenced_by"][:2]}')

    orphans = [record for record in report['dropped_records']
               if not record['reachable_in_raw_mod']]
    if orphans:
        lines.append('')
        lines.append(f'orphans omitted from the build ({len(orphans)}):')
        for record in orphans:
            lines.append(
                f'  {record["space"]}[{record["raw_id"]}] {record["record"]} '
                f'- {record["classification"]}')
    notes = report.get('side_data_schema_notes') or []
    if notes:
        lines.append('')
        lines.append(f'side-data files with no schema, and no need for one '
                     f'({len(notes)}):')
        for note in notes:
            lines.append(f'  {note}')
    problems = report['side_data_reachability_problems']
    if problems:
        lines.append('')
        lines.append(f'side-data reachability problems ({len(problems)}):')
        for problem in problems:
            lines.append(f'  {problem}')
    return '\n'.join(lines)
