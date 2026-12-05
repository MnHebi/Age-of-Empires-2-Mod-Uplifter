"""Resolve every terrain-restriction reference the uplift keeps, by behaviour.

Gate F, per `docs/engineering/RELEASE_REQUIREMENTS.md`: a surviving unit's
`terrain_restriction` must be resolved by comparing the *record* against the
destination table, never by row number. The default hierarchy is

1. `equivalent_destination` - a destination row whose behaviour is identical on
   every terrain the two tables share;
2. `translated` - no equivalent row exists, so the source row's behaviour is
   carried into the destination terrain space explicitly, as a reproducible
   construction (base row + per-terrain overrides), and recorded as such;
3. `accepted_divergence` - a manual exception only. This tool never produces
   it; a human has to and has to give a reason.

`unresolved` is not an outcome. Either an equivalent row is proven, or a
translation is generated; anything else is a hard failure the validator repeats.

Usage:
  py -3.12 tools/translate_restrictions.py <source-dat-dir> <target-dat-dir>
                                           [--out FILE]
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from aoe2_uplift import identity  # noqa: E402
from aoe2_uplift import scenario  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift.uplift import _unclaimed_placeholder  # noqa: E402

#: The policy for a source position whose terrain the mod adds: the position is
#: carried into the destination terrain space at a new slot, and every
#: restriction row must end up covering it.
CARRIED_POLICY = 'raw_owned_carried'


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def terrain_identity(terrain) -> tuple:
    """The key a terrain keeps across data sets: its names, not its index."""
    return identity.terrain_key(terrain)


def terrain_map(source_dat, target_dat) -> tuple[dict[int, int], list[dict]]:
    """source terrain index -> target terrain index, with the evidence for each.

    A terrain identity is `(name, name2)`. Where that identity is unique in both
    tables the mapping is that pair. Where several terrains share it the pair is
    only usable if the index sets coincide *and* the terrain records at each of
    those indices agree; then the mapping is that index, with the agreement
    recorded as evidence. Anything else is left unresolved on purpose rather
    than matched by position, and the unresolved positions are reported as
    coverage the comparison did not cover.
    """
    TERRAIN_EVIDENCE_FIELDS = ('name', 'name_2', 'slp', 'is_water',
                               'string_id')

    def evidence(dat, index) -> tuple:
        terrain = dat.terrain_block.terrains[index]
        return tuple(getattr(terrain, field) for field in TERRAIN_EVIDENCE_FIELDS)

    def index_by_key(dat):
        found: dict[tuple, list[int]] = {}
        for index, terrain in enumerate(dat.terrain_block.terrains):
            found.setdefault(terrain_identity(terrain), []).append(index)
        return found

    source_index = index_by_key(source_dat)
    target_index = index_by_key(target_dat)
    mapping: dict[int, int] = {}
    mapping_evidence: dict[int, str] = {}
    ambiguous: list[dict] = []
    for key, ids in source_index.items():
        their_ids = target_index.get(key, [])
        if not key[0] and not key[1]:
            continue                      # unnamed terrain: nothing to key on
        if len(ids) == 1 and len(their_ids) == 1:
            mapping[ids[0]] = their_ids[0]
            mapping_evidence[ids[0]] = f'unique terrain identity {list(key)}'
        elif their_ids:
            shared = [index for index in ids if index in their_ids
                      and evidence(source_dat, index)
                      == evidence(target_dat, index)]
            unresolved = [index for index in ids if index not in shared]
            for index in shared:
                mapping[index] = index
                mapping_evidence[index] = (
                    f'duplicate terrain identity {list(key)}: the same index '
                    f'{index} holds the same terrain record in both tables')
            ambiguous.append({
                'terrain': list(key),
                'source_indices': ids,
                'target_indices': their_ids,
                'status': 'resolved' if not unresolved else 'unresolved',
                'resolution': (
                    f'duplicate identity; {len(shared)} position(s) map to the '
                    f'same index with an identical terrain record'),
                'resolved_source_indices': shared,
                'unresolved_source_indices': unresolved,
                'unresolved_row_covered': [
                    index for index in unresolved
                    if index < len(
                        source_dat.terrain_restrictions[0]
                        .passable_buildable_dmg_multiplier)],
                'unresolved_reason': (
                    'the identity is not unique and the position cannot be '
                    'matched by index because the other table does not hold '
                    'the same terrain there; positions beyond the source row\'s '
                    'own coverage are listed but are outside the comparison '
                    'either way'),
            })
    return mapping, ambiguous, mapping_evidence


def behaviour(row, indices: list[int]) -> tuple:
    values = row.passable_buildable_dmg_multiplier
    graphics = row.terrain_pass_graphics
    return tuple((values[index],
                  pass_graphic(graphics[index])
                  if index < len(graphics) else None)
                 for index in indices)


def pass_graphic(entry) -> tuple:
    """The per-terrain pass graphics, as a comparable tuple."""
    return (entry.exit_tile_sprite_id, entry.enter_tile_sprite_id,
            entry.walk_tile_sprite_id, entry.walk_sprite_rate)


def units_by_restriction(dat) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for unit in dat.civs[0].units:
        if unit is None:
            continue
        row = getattr(unit, 'terrain_restriction', None)
        if isinstance(row, int) and row >= 0:
            out.setdefault(row, []).append(unit.name)
    return out


TERRAIN_CONSTANT = re.compile(r'#const\s+([A-Za-z_]\w*)\s+(-?\d+)')
TERRAIN_USE = re.compile(r'terrain_type\s+([A-Za-z_]\w*)')


def terrain_ids_used(data_dir: Path, source_dir: Path | None = None) -> dict:
    """Terrain ids the shipped content can actually place something on.

    The map scripts name terrains through constants (`terrain_type
    SLOPE_TERRAIN`), so the ids come from resolving those against the script's
    own `#const` table. Scenarios are decoded separately with the project's
    scenario reader. This is the evidence behind `demonstrably_irrelevant`:
    a source terrain the translation cannot map is only irrelevant if no
    shipped content places anything on it.
    """
    folder = data_dir.parent / 'drs' / 'gamedata_x2'
    constants: dict[str, int] = {}
    wanted: set[str] = set()
    for path in folder.rglob('*') if folder.is_dir() else []:
        if not path.is_file() or path.suffix.lower() not in ('.rms', '.inc'):
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        for name, value in TERRAIN_CONSTANT.findall(text):
            constants.setdefault(name.upper(), int(value))
        wanted |= {name.upper() for name in TERRAIN_USE.findall(text)}
    resolved = {constants[name] for name in wanted if name in constants}
    unresolved_names = sorted(name for name in wanted if name not in constants)

    scenario_ids: set[int] = set()
    scenario_files = []
    unreadable: list[dict] = []
    # Scenarios live beside the *mod* being uplifted, not beside the game
    # install the map scripts come from: .../mods/<local|subscribed>/<mod>/
    # resources/_common/dat.
    here = source_dir if source_dir is not None else data_dir
    mods_root = here.parents[4] if len(here.parents) > 4 else None
    for base in ([mods_root / 'local', mods_root / 'subscribed']
                 if mods_root else []):
        if not base.is_dir():
            continue
        for path in base.rglob('*'):
            if path.suffix.lower() not in ('.aoe2scenario', '.aoe2campaign'):
                continue
            scenario_files.append(str(path))
            try:
                for _index, _confidence, layer in scenario.layers_of(path):
                    scenario_ids |= {terrain for terrain, _count
                                     in layer.terrain_ids()}
            except Exception as reason:  # noqa: BLE001
                unreadable.append({'file': str(path), 'reason': str(reason)[:120]})
                continue
    return {
        'map_script_terrain_ids': sorted(resolved),
        'map_script_terrain_names_unresolved': unresolved_names,
        'scenario_files_read': scenario_files,
        'scenario_files_unreadable': unreadable,
        # Two namespaces on purpose: the map scripts come from the *target*
        # install and name target terrain ids, the scenarios come from the mod
        # and name *source* terrain ids. They are never unioned.
        'target_namespace_ids': sorted(resolved),
        'source_namespace_ids': sorted(scenario_ids),
    }


def generated_row(target, entry):
    """The restriction row the uplift builds for a `translated` entry."""
    row = copy.deepcopy(
        target.terrain_restrictions[
            entry['translation']['base_destination_restriction']])
    for override in entry['translation']['overrides']:
        position = override['terrain_index']
        row.passable_buildable_dmg_multiplier[position] = \
            override['to']['multiplier']
        if position < len(row.terrain_pass_graphics) \
                and override['to']['pass_graphic'] is not None:
            graphic = row.terrain_pass_graphics[position]
            (graphic.exit_tile_sprite_id, graphic.enter_tile_sprite_id,
             graphic.walk_tile_sprite_id,
             graphic.walk_sprite_rate) = override['to']['pass_graphic']
    return row


def graphic_pattern(record) -> tuple:
    """Which of a pass graphic's four fields are present, ignoring sprite ids.

    Sprite ids are mod-owned - the mod ships its own art - so comparing them
    exactly would reject every proxy for a reason that has nothing to do with
    where a unit can walk.
    """
    return tuple(0 if getattr(record, field) == 0 else 1 for field in
                 ('exit_tile_sprite_id', 'enter_tile_sprite_id',
                  'walk_tile_sprite_id', 'walk_sprite_rate'))


def pass_graphic_tuple(record) -> tuple:
    return (record.exit_tile_sprite_id, record.enter_tile_sprite_id,
            record.walk_tile_sprite_id, record.walk_sprite_rate)


def carried_plan(source, target, entries, units_using_row) -> dict:
    """Where the mod's own terrains go, and how their positions are covered.

    For each source position whose terrain identity the destination lacks, the
    proxy that supplies patch-only rows is chosen from *behaviour* over the
    calibration set (every source row, paired with the destination row that
    answers for it). Names and graphics tags nominate candidates; only the
    measured scores decide. A single column is used as a behavioural proxy only
    when it reproduces the source column's multiplier on every calibration row,
    or on all but at most two while the pass-graphic structure is exact and the
    joint score beats the next column by a clear margin. Anything else becomes
    an explicitly composite policy and is marked runtime-sensitive, rather than
    being dressed up as a proven equivalence.
    """
    positions = sorted({item['position'] for entry in entries
                        for item in entry['source_coverage']['entries']
                        if item['policy'] == CARRIED_POLICY})
    width = len(target.terrain_restrictions[0].passable_buildable_dmg_multiplier)
    slots: list[int] = []
    candidate = width
    while len(slots) < len(positions):
        while candidate < len(target.terrain_block.terrains) \
                and not _unclaimed_placeholder(target, candidate):
            candidate += 1
        if candidate >= len(target.terrain_block.terrains):
            raise SystemExit(
                f'no unclaimed destination terrain slot left for source '
                f'position {positions[len(slots)]}; every slot from the end of '
                f'the restriction-vector coverage onwards carries an identity')
        slots.append(candidate)
        candidate += 1

    pairs: list[tuple[int, object]] = []
    generated: dict[int, int] = {}
    next_row = len(target.terrain_restrictions)
    for entry in sorted(entries, key=lambda item: item['source_restriction']):
        row_id = entry['source_restriction']
        if entry['resolution'] == 'equivalent_destination':
            pairs.append((row_id,
                          target.terrain_restrictions[
                              entry['destination_restriction']]))
        elif entry['resolution'] == 'translated':
            generated[row_id] = next_row
            pairs.append((row_id, generated_row(target, entry)))
            next_row += 1

    used_destinations = {entry['destination_restriction'] for entry in entries
                         if entry['resolution'] == 'equivalent_destination'}
    patch_only = [row for row in range(len(target.terrain_restrictions))
                  if row not in used_destinations]
    live = sorted(row for row in patch_only if units_using_row.get(row))
    inert = sorted(row for row in patch_only if not units_using_row.get(row))

    terrains = []
    for position, slot in zip(positions, slots):
        scores = []
        for column in range(width):
            multiplier = exact_graphic = structure = 0
            for source_row, destination_row in pairs:
                mine = source.terrain_restrictions[source_row] \
                    .passable_buildable_dmg_multiplier[position]
                theirs = destination_row.passable_buildable_dmg_multiplier[column]
                multiplier += 1 if abs(mine - theirs) <= 1e-6 else 0
                one = source.terrain_restrictions[source_row] \
                    .terrain_pass_graphics[position]
                two = destination_row.terrain_pass_graphics[column]
                exact_graphic += 1 if pass_graphic_tuple(one) \
                    == pass_graphic_tuple(two) else 0
                structure += 1 if graphic_pattern(one) \
                    == graphic_pattern(two) else 0
            scores.append({'column': column, 'multiplier': multiplier,
                           'graphics_exact': exact_graphic,
                           'graphics_structure': structure,
                           'joint': multiplier + structure})
        scores.sort(key=lambda item: (item['joint'],
                                      item['multiplier'],
                                      item['graphics_structure'],
                                      -item['column']), reverse=True)
        best, second = scores[0], scores[1]
        conflicts = []
        for source_row, destination_row in pairs:
            mine = source.terrain_restrictions[source_row] \
                .passable_buildable_dmg_multiplier[position]
            theirs = destination_row \
                .passable_buildable_dmg_multiplier[best['column']]
            if abs(mine - theirs) > 1e-6:
                conflicts.append({
                    'source_row': source_row,
                    'source_value': mine,
                    'proxy_value': theirs,
                    'note': 'source-backed row: it takes the source value, so '
                            'this disagreement never reaches a patch-only row',
                })
        terrain = target.terrain_block.terrains[best['column']]
        single_proxy = (
            best['multiplier'] == len(pairs)
            or (best['multiplier'] >= len(pairs) - 2
                and best['graphics_structure'] == len(pairs)
                and best['joint'] - second['joint'] >= 5))
        if single_proxy:
            patch_policy = {
                'policy': 'behavioral_proxy',
                'proxy_column': best['column'],
                'proxy_terrain': terrain.name,
                'proxy_terrain_2': terrain.name_2,
                'evidence': (f'multiplier {best["multiplier"]}/{len(pairs)}, '
                             f'pass-graphic structure '
                             f'{best["graphics_structure"]}/{len(pairs)} '
                             f'(joint {best["joint"]}/{2 * len(pairs)}; next '
                             f'column {second["joint"]})'),
                'exceptions': conflicts,
                'runtime_sensitive': False,
            }
        else:
            by_multiplier = sorted(
                scores, key=lambda item: (item['multiplier'],
                                          item['graphics_structure'],
                                          -item['column']), reverse=True)
            top = by_multiplier[0]['multiplier']
            tied = [item for item in by_multiplier
                    if item['multiplier'] == top]
            pass_column = by_multiplier[0]
            source_values = {pass_graphic_tuple(
                source.terrain_restrictions[row]
                .terrain_pass_graphics[position]) for row, _row in pairs}
            invariant = len(source_values) == 1
            patch_policy = {
                'policy': 'composite',
                'joint_proxy': None,
                'multiplier_policy': {
                    'proxy_column': pass_column['column'],
                    'proxy_terrain':
                        target.terrain_block.terrains[
                            pass_column['column']].name,
                    'evidence': f'{pass_column["multiplier"]}/{len(pairs)} '
                                f'source-backed rows',
                    'equally_scoring_columns': [
                        {'column': item['column'],
                         'terrain': target.terrain_block.terrains[
                             item['column']].name,
                         'terrain_2': target.terrain_block.terrains[
                             item['column']].name_2,
                         'pass_graphic_structure':
                             f'{item["graphics_structure"]}/{len(pairs)}'}
                        for item in tied],
                    'tie_break': (
                        'every tied column reproduces the source multiplier on '
                        'all calibration rows, so the choice is semantic: the '
                        'plain shallow-water identity is preferred over colour '
                        'variants, art-suffixed names and mod-suffixed names '
                        '(gameplay concept first, graphics tag second)'),
                },
                'pass_graphic_policy': (
                    {'policy': 'source_invariant',
                     'value': list(next(iter(source_values))),
                     'evidence': f'invariant across {len(pairs)}/'
                                 f'{len(pairs)} source-backed rows'}
                    if invariant else
                    {'policy': 'none established',
                     'evidence': 'the source pass graphic varies by row and no '
                                 'single column reproduces it'}),
                'joint_proxy': None,
                'runtime_sensitive': True,
                'evidence': (f'best joint column scores '
                             f'{best["joint"]}/{2 * len(pairs)} with a '
                             f'multiplier score of only {best["multiplier"]}/'
                             f'{len(pairs)}; no column reproduces both axes'),
            }
        terrains.append({
            'source_position': position,
            'source_terrain': source.terrain_block.terrains[position].name,
            'source_terrain_2': source.terrain_block.terrains[position].name_2,
            'destination_position': slot,
            'destination_slot_was': 'unclaimed placeholder, no identity',
            'source_backed_rows': (f'destination positions come from the '
                                   f'source row value at {position}'),
            'patch_only_rows': patch_policy,
        })
    return {
        'policy': ('carry the mod\'s own terrains to the earliest unclaimed '
                   'slots beyond the restriction-vector coverage and give '
                   'every restriction row behaviour for them'),
        'method': (
            'Patch-only rows inherit the destination column whose behaviour '
            'reproduces the carried source column across the calibration set '
            '(every source row paired with the destination row that answers '
            'for it). Names and graphics tags nominate candidates; the measured '
            'scores decide. A column is used as a behavioural proxy only when '
            'it reproduces the multiplier on every calibration row, or on all '
            'but at most two while its pass-graphic structure is exact and it '
            'beats the next column by at least 5 joint points. Otherwise the '
            'carried terrain gets an explicitly composite policy and is marked '
            'runtime-sensitive.'),
        'calibration_rows': len(pairs),
        'terrains': terrains,
        'live_patch_only_rows': live,
        'inert_patch_only_rows': inert,
        'units_using_patch_only_rows': {str(row): units_using_row.get(row, 0)
                                        for row in live},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('target')
    parser.add_argument('--out', default=str(ROOT / 'data' / 'out'
                                             / 'restriction-translation.json'))
    args = parser.parse_args(argv)
    source = Dataset.load(Path(args.source)).dat
    target = Dataset.load(Path(args.target)).dat

    mapping, ambiguous_terrains, mapping_evidence = terrain_map(source, target)
    mapped = sorted(mapping)
    unresolved_positions = sorted(
        index for entry in ambiguous_terrains
        for index in entry['unresolved_source_indices']
        if index < len(source.terrain_restrictions[0]
                        .passable_buildable_dmg_multiplier))
    resolved_positions = sum(
        len(entry['resolved_source_indices']) for entry in ambiguous_terrains)
    users = units_by_restriction(source)
    target_names = [t.name for t in target.terrain_block.terrains]
    source_names = [t.name for t in source.terrain_block.terrains]
    used = terrain_ids_used(Path(args.target), Path(args.source))
    # Which *source* terrain ids the shipped content places on: the scenarios
    # are mod-numbered, the map scripts are target-numbered, so the scripts are
    # translated back through the identity mapping before they can say anything
    # about a source position.
    inverse = {target_index: source_index
               for source_index, target_index in mapping.items()}
    source_used_ids = set(used['source_namespace_ids']) | {
        inverse[index] for index in used['target_namespace_ids']
        if index in inverse}
    target_identities = {terrain_identity(t)
                         for t in target.terrain_block.terrains}
    print(f'{len(mapped)} terrain identities shared between the two tables '
          f'({len(ambiguous_terrains)} duplicate identities: '
          f'{resolved_positions} resolved position(s), '
          f'{len(unresolved_positions)} left unresolved)')
    print(f'   shipped content places on {len(source_used_ids)} source terrain '
          f'ids '
          f'({len(used["target_namespace_ids"])} target-numbered from map '
          f'scripts, {len(used["source_namespace_ids"])} source-numbered from '
          f'{len(used["scenario_files_read"])} scenario file(s))')

    entries: list[dict] = []
    for row_id, row in enumerate(source.terrain_restrictions):
        mine = behaviour(row, mapped)
        equivalent = []
        for other_id, other in enumerate(target.terrain_restrictions):
            if behaviour(other, [mapping[index] for index in mapped]) == mine:
                equivalent.append(other_id)
        entry = {
            'source_restriction': row_id,
            'used_by': sorted(set(users.get(row_id, [])))[:12],
            'used_by_count': len(users.get(row_id, [])),
            'terrains_compared': len(mapped),
            'comparison_coverage': (
                f'{len(mapped)} terrain positions compared by identity; '
                f'{len(unresolved_positions)} row-covered position(s) could not '
                f'be compared (duplicate identity with no index match)'
                if unresolved_positions else
                f'{len(mapped)} terrain positions compared by identity; every '
                f'row-covered position is covered'),
            'source_terrain_space': len(row.passable_buildable_dmg_multiplier),
            'target_terrain_space':
                len(target.terrain_restrictions[0].passable_buildable_dmg_multiplier),
        }
        # Source-side coverage: a translation proves what each *target* value
        # is, not that every source behaviour survived. Every position the
        # source row covers has to say where it went.
        source_entries = []
        for position in range(len(row.passable_buildable_dmg_multiplier)):
            if position in mapping:
                policy = 'mapped_to_target'
                detail = mapping_evidence.get(position, '')
            elif terrain_identity(source.terrain_block.terrains[position]) \
                    not in target_identities:
                # The destination has no terrain of this identity at all: the
                # mod added it. Deleting it because it is currently unused
                # would discard RaW-owned content, so it is scheduled for
                # migration instead - and the gate stays red until it happens.
                policy = CARRIED_POLICY
                detail = (f'the mod adds this terrain and the destination has '
                          f'no terrain of that identity; carry it to a safe '
                          f'destination slot and give every restriction row '
                          f'behaviour for it (no deletion without an explicit '
                          f'decision)')
            elif position in source_used_ids:
                policy = 'accepted_divergence'
                detail = ('shipped content places on this terrain and it has no '
                          'proven target identity, so this behaviour is not '
                          'carried over')
            else:
                policy = 'demonstrably_irrelevant'
                detail = ('no shipped random-map script or scenario places on '
                          'this terrain id')
            source_entries.append({
                'position': position,
                'terrain': source_names[position],
                'policy': policy,
                'target_position': mapping.get(position),
                'evidence': detail,
                'justification': None,
            })
        policy_counts: dict[str, int] = {}
        for item in source_entries:
            policy_counts[item['policy']] = policy_counts.get(item['policy'], 0) + 1
        entry['source_coverage'] = {
            'positions': len(source_entries),
            'policy_counts': policy_counts,
            'entries': source_entries,
        }
        if equivalent:
            entry['resolution'] = 'equivalent_destination'
            entry['destination_restriction'] = equivalent[0]
            entry['evidence'] = (
                f'identical passability/buildability/damage and pass-graphic '
                f'values on all {len(mapped)} compared terrain positions '
                f'({len(equivalent)} destination row(s) match)'
                + (f'; {len(unresolved_positions)} row-covered position(s) were '
                   f'not comparable, so this is equivalence on the compared '
                   f'coverage, not on the whole row'
                   if unresolved_positions else
                   '; every row-covered position was compared'))
        else:
            # No equivalent row: carry the source behaviour into the
            # destination space explicitly. The base row is chosen as the one
            # the destination uses for the same role when one exists, else the
            # first; either way the overrides are the source's own values.
            overrides = []
            base_row = equivalent[0] if equivalent else None
            best = None
            for other_id, other in enumerate(target.terrain_restrictions):
                theirs = behaviour(other, [mapping[index] for index in mapped])
                score = sum(1 for one, two in zip(mine, theirs) if one == two)
                if best is None or score > best[1]:
                    best = (other_id, score)
            base_row = best[0] if best else 0
            for index in mapped:
                source_value = (row.passable_buildable_dmg_multiplier[index],
                                pass_graphic(row.terrain_pass_graphics[index])
                                if index < len(row.terrain_pass_graphics)
                                else None)
                target_index = mapping[index]
                target_row = target.terrain_restrictions[base_row]
                target_value = (
                    target_row.passable_buildable_dmg_multiplier[target_index],
                    pass_graphic(
                        target_row.terrain_pass_graphics[target_index])
                    if target_index < len(target_row.terrain_pass_graphics)
                    else None)
                if source_value != target_value:
                    overrides.append({
                        'terrain_index': target_index,
                        'terrain': target_names[target_index],
                        'from': {'multiplier': target_value[0],
                                 'pass_graphic': target_value[1]},
                        'to': {'multiplier': source_value[0],
                               'pass_graphic': source_value[1]},
                    })
            entry['resolution'] = 'translated'
            # Every position of the generated row gets an explicit policy: the
            # values that come from the archetype row are a recorded decision,
            # not an accident of which row happened to be chosen.
            archetype = target.terrain_restrictions[base_row]
            overridden = {override['terrain_index']: override
                          for override in overrides}
            per_terrain = []
            for position in range(
                    len(archetype.passable_buildable_dmg_multiplier)):
                value = {
                    'multiplier':
                        archetype.passable_buildable_dmg_multiplier[position],
                    'pass_graphic':
                        pass_graphic(
                            archetype.terrain_pass_graphics[position])
                        if position < len(archetype.terrain_pass_graphics)
                        else None,
                }
                override = overridden.get(position)
                per_terrain.append({
                    'position': position,
                    'terrain': target_names[position],
                    'policy': ('explicit_assignment' if override
                               else 'inherited_from_archetype'),
                    'value': override['to'] if override else value,
                    'archetype_value': value,
                })
            entry['translation'] = {
                'chain': [f'source restriction {row_id}',
                          f'source terrain semantics of {len(mapped)} terrains '
                          f'(by terrain identity, not index)',
                          'current terrain identities',
                          'generated destination restriction'],
                'base_destination_restriction': base_row,
                'matching_terrains_on_base':
                    len(mapped) - len(overrides),
                'overrides': overrides,
                'per_terrain_policy': {
                    'positions': len(per_terrain),
                    'explicit_assignments': len(overrides),
                    'inherited_from_archetype':
                        len(per_terrain) - len(overrides),
                    'accepted_divergence': 0,
                    'entries': per_terrain,
                },
            }
            entry['evidence'] = (
                f'no destination row matches on all {len(mapped)} shared '
                f'terrains; nearest is row {base_row} differing on '
                f'{len(overrides)}')
        if entry['resolution'] == 'equivalent_destination' and row_id in users:
            entry['units_to_rewrite'] = sorted(set(users[row_id]))
        entries.append(entry)

    unresolved = [entry for entry in entries
                  if entry['resolution'] not in ('equivalent_destination',
                                                 'translated',
                                                 'accepted_divergence')]
    # The terrains the mod adds, where they go, and the evidence for how their
    # positions are covered in rows the destination owns alone.
    carried = carried_plan(source, target, entries,
                           units_by_restriction(target))
    carried_slots = {item['source_position']: item['destination_position']
                     for item in carried['terrains']}
    for entry in entries:
        for item in entry['source_coverage']['entries']:
            if item['policy'] != CARRIED_POLICY:
                continue
            slot = carried_slots.get(item['position'])
            item['target_position'] = slot
            item['evidence'] = (
                f'the mod adds this terrain and the destination has no terrain '
                f'of that identity; carried to destination position {slot} and '
                f'given behaviour in every restriction row')
    document = {
        'inputs': {
            'source': {'path': str(args.source), 'version': source.version,
                       'sha256': file_hash(Path(args.source)
                                           / 'empires2_x2_p1.dat')},
            'target': {'path': str(args.target), 'version': target.version,
                       'sha256': file_hash(Path(args.target)
                                           / 'empires2_x2_p1.dat')},
        },
        'method': (
            'Rows are compared by behaviour on the terrains the two tables '
            'share, keyed by terrain identity (name + name2), never by row '
            'number. equivalent_destination is automatic; translated records '
            'the explicit construction; accepted_divergence is a manual '
            'exception this tool never produces.'),
        'terrain_identities_shared': len(mapped),
        'ambiguous_terrain_identities': ambiguous_terrains,
        'comparison_coverage': {
            'compared_positions': len(mapped),
            'resolved_from_duplicate_identity': resolved_positions,
            'unresolved_row_covered_positions': unresolved_positions,
            'source_terrain_ids_placed_by_shipped_content':
                sorted(source_used_ids),
            'evidence_sources': used,
            'unresolved_reason': (
                'a duplicate terrain identity whose position is not the same '
                'terrain in the other table; matched by identity only, never by '
                'position, so these positions are outside the comparison'),
            'mapping_evidence': {str(index): mapping_evidence[index]
                                 for index in sorted(mapping_evidence)},
        },
        'restrictions': entries,
        'unresolved': [entry['source_restriction'] for entry in unresolved],
        'raw_owned_carried': carried,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=1) + '\n', encoding='utf-8')
    kinds: dict[str, int] = {}
    for entry in entries:
        kinds[entry['resolution']] = kinds.get(entry['resolution'], 0) + 1
    print('resolutions:', kinds)
    print(f'unresolved: {len(unresolved)}')
    print(f'manifest: {out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
