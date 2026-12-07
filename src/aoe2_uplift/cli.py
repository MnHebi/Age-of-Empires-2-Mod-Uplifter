"""Command line interface for aoe2-uplift."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from aoe2_uplift import (__version__, gfxrepack, jsondata, migration, refs,
                         resources, reports, scenario_uplift, smx, spaces,
                         verify, widgetui)
from aoe2_uplift.dataset import Dataset
from aoe2_uplift.plan import Plan
from aoe2_uplift.uplift import (UpliftContext, build, patch_additions,
                                resolve_placement, resolved_maps)


def _context(args: argparse.Namespace) -> UpliftContext:
    """Build the uplift context, using a supplied base for lineage if given."""
    context = UpliftContext.create(args.source, args.target,
                                   getattr(args, 'based_on', None))
    if context.based_on_supplied_base:
        agreement = context.base_agreement('unit')
        print(f'base supplied: {context.base.data_dir}')
        print(f'  {agreement:.0%} of the base\'s sampled units are present in '
              f'the mod by identity')
        if agreement < 0.5:
            print('  warning: that is low for a mod built on this base; the '
                  'lineage may not describe how the mod was made')
    return context


def _cmd_describe(args: argparse.Namespace) -> int:
    dataset = Dataset.load(args.path)
    for key, value in dataset.layout().items():
        print(f'{key:<26} {value}')
    return 0


def _cmd_lineage(args: argparse.Namespace) -> int:
    context = UpliftContext.create(args.old, args.new)
    names = [args.space] if args.space else list(spaces.SPACES)
    for name in names:
        result = context.lineages[name]
        print(result.summary())
        if args.verbose:
            print(f'    shifts: {json.dumps(_shrunk(result))}')
            for index in result.new_only[:10]:
                entry = context.target.entries(name)[index]
                from aoe2_uplift.identity import describe_entry
                print(f'    + {index:<6} {describe_entry(name, entry)}')
            for index in result.old_only[:10]:
                entry = context.source.entries(name)[index]
                from aoe2_uplift.identity import describe_entry
                print(f'    - {index:<6} {describe_entry(name, entry)}')
    return 0


def _shrunk(result) -> dict:
    from aoe2_uplift.lineage import shifts
    return {str(delta): count
            for delta, count in sorted(shifts(result).items(),
                                       key=lambda item: -item[1])[:6]}


def _cmd_plan(args: argparse.Namespace) -> int:
    context = _context(args)
    plan = Plan.load(args.plan) if args.plan else context.proposed_plan()
    out = plan.save(args.out)
    print(f'wrote plan: {out}')
    print(context.lineage_summary())
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    _refuse_to_clobber(out_dir, args.force)

    context = _context(args)
    source_checks = verify.verify_dat(context.source.dat)
    # What the patch added since the mod's base, before the build edits those
    # arrays in place: none of *that* may go missing (see "content kept" below).
    patch_content = {name: patch_additions(context, name)
                     for name in spaces.SPACES}
    plan = Plan.load(args.plan) if args.plan else context.proposed_plan()
    if args.no_neutralise_civ_refs:
        plan.neutralise_foreign_civ_refs = False
    if args.neutralise_owned_civ_refs:
        plan.neutralise_owned_civ_refs = True
    # One resolution for everything: the placement, the reference rewriting,
    # the side data and the tech tree map all have to agree on where an entry
    # went, including the entries the patch's own additions pushed into free
    # space.
    resolved = resolve_placement(context, plan)
    maps = {name: dict(resolution.mapping)
            for name, resolution in resolved.items()
            if resolution.policy != 'target'}
    # The identities the patch has *now*, per ID, for the files that name IDs
    # the uplift may replace (the era lists and the object replacement table).
    before_build = {space: verify.index_identities(context.target.dat, space)
                    for space in ('unit', 'tech')}
    # What the game's and the mod's own tech trees say each civilization can
    # research: the evidence the neutralisation needs to tell a leak from
    # content the mod means its civilizations to have.
    tree_map = (jsondata.tech_tree_map(context.source.data_dir,
                                       context.target.data_dir, maps)
                if plan.neutralise_foreign_civ_refs else None)
    _write_mod_manifest(out_dir, args, context)
    print('lineage:')
    print(context.lineage_summary())
    print()
    translation = None
    translation_path = getattr(args, 'restriction_translation', None)
    if translation_path:
        translation_file = Path(translation_path)
        if not translation_file.is_file():
            raise SystemExit(
                f'--restriction-translation {translation_path} does not exist; '
                f'run tools/translate_restrictions.py first')
        translation = json.loads(translation_file.read_text(encoding='utf-8'))
    rows_argument = getattr(args, 'restriction_rows', None)
    restriction_rows = (frozenset(int(value) for value in
                                  rows_argument.replace(' ', '').split(',')
                                  if value)
                        if rows_argument else None)
    dat, report = build(context, plan, tree_map=tree_map,
                        translation=translation,
                        restriction_rows=restriction_rows,
                        terrain_migration=(args.terrain_migration == 'enabled'),
                        restriction_ownership=args.restriction_ownership,
                        resolved=resolved)
    print('uplift:')
    print(report.summary())

    checks = verify.verify_dat(dat)
    print()
    print('verification of the uplifted data:')
    print(checks.summary())
    if not source_checks.ok:
        print()
        print(f'note: the mod itself already had '
              f'{sum(source_checks.out_of_range.values())} out-of-range '
              f'references in {len(source_checks.out_of_range)} fields; '
              f'those are not introduced by the uplift')
        introduced = {key: count - source_checks.out_of_range.get(key, 0)
                      for key, count in checks.out_of_range.items()
                      if count > source_checks.out_of_range.get(key, 0)}
        if introduced:
            print(f'      fields where the uplifted data is worse: {introduced}')

    data_dir = out_dir / 'resources' / '_common' / 'dat'
    data_dir.mkdir(parents=True, exist_ok=True)
    dat_path = data_dir / 'empires2_x2_p1.dat'
    dat.save(dat_path)
    print(f'\nwrote {dat_path} ({dat_path.stat().st_size:,} bytes)')

    # Read the file back. An in-memory data structure can be perfectly
    # consistent while the bytes written from it are not - a single entry whose
    # shape differs from the rest of its array desyncs the whole file - so this
    # is the check that decides whether the output is usable at all.
    print()
    print('re-reading the written file:')
    try:
        reparsed = Dataset.load(data_dir)
    except Exception as error:  # noqa: BLE001 - any failure is fatal here
        print(f'  FAILED: the written DAT cannot be read back: {error}')
        print('  the output is not usable; please report this with the plan file')
        return 4
    recheck = verify.verify_dat(reparsed.dat)
    print(f'  read back OK: version={reparsed.dat.version} '
          f'civs={len(reparsed.dat.civs)} '
          f'units={len(reparsed.dat.civs[0].units)} '
          f'techs={len(reparsed.dat.techs)} '
          f'graphics={len(reparsed.dat.graphics)}')
    print(recheck.summary())
    # A space the plan hands to the mod (its own civilization line-up) owns its
    # array by decision; everything else the patch had has to still be there.
    owned = tuple(name for name in spaces.SPACES
                  if plan.space(name).policy == 'source')
    kept = verify.lost_since(patch_content, reparsed.dat, skip=owned,
                             in_place=True)
    replaced = {}
    for space, identities in before_build.items():
        after = verify.index_identities(reparsed.dat, space)
        replaced[space] = {index for index, key in identities.items()
                           if after.get(index) != key}
    print()
    print('content kept from the patch:')
    print(kept.summary())

    report_document = {
        'plan': plan.to_json(),
        # Provenance, as the placement phase decided it - not something a
        # validator should ever reconstruct from the finished DAT. For every ID
        # space: which source id the placement put at which destination id
        # (`source_to_destination`), which source ids were kept unmapped at
        # their own index (`kept_in_place`), which were moved off a slot the
        # patch introduced (`displaced`), and which source ids the plan dropped.
        # A destination id that appears in none of these is the target's own
        # record, and its references are the target's to own.
        'provenance': {
            name: {
                'policy': space.policy,
                'source_to_destination': {str(old): new for old, new
                                          in sorted(space.mapping.items())},
                'kept_in_place': sorted(space.kept_in_place)
                if hasattr(space, 'kept_in_place') else [],
                'displaced': {str(old): new for old, new
                              in sorted(getattr(space, 'displaced', {}).items())},
                'dropped': sorted(space.dropped),
                'inferred': sorted(space.inferred),
            }
            for name, space in resolved.items()},
        'outcomes': {name: vars(outcome)
                     for name, outcome in report.outcomes.items()},
        'remapped_refs': report.remapped_refs,
        'self_index_fixed': report.self_index_fixed,
        'civ_refs_neutralised': report.civ_refs_neutralised,
            'map_objects_modernised': report.map_objects_modernised,
            'raw_owned_terrains_carried': report.raw_owned_terrains_carried,
            'raw_owned_terrain_behavior': report.raw_owned_terrain_behavior,
            'restriction_references_resolved':
                report.restriction_references_resolved,
            'negative_restrictions_normalised':
                report.negative_restrictions_normalised,
            'garrison_firepower_populated':
                report.garrison_firepower_populated,
            'transform_tasks_migrated':
                report.transform_tasks_migrated,
            'unit_ownership': report.unit_ownership,
            'terrain_migration': report.terrain_migration,
            'restriction_ownership': report.restriction_ownership,
        'animations_cleared': report.animations_cleared,
        'sprites_repointed': report.sprites_repointed,
        'worker_tasks_inherited': report.worker_tasks_inherited,
        'string_ids_inherited': report.string_ids_inherited,
        'verification': {
            'ok': checks.ok,
            'refs_checked': checks.refs_checked,
            'out_of_range': {f'{space}.{where}': count
                             for (space, where), count in checks.out_of_range.items()},
            'self_index': {space: indices[:50]
                           for space, indices in checks.self_index.items()},
            'unit_type_mismatches': checks.unit_type_mismatches[:50],
            'negative_restrictions': checks.negative_restrictions[:50],
        },
        'read_back': {
            'ok': recheck.ok,
            'refs_checked': recheck.refs_checked,
            'unit_type_mismatches': len(recheck.unit_type_mismatches),
            'negative_restrictions': len(recheck.negative_restrictions),
        },
        'content_kept': {
            'ok': kept.total == 0,
            'missing': {space: [{'identity': list(key), 'index': index}
                                for key, index in items[:50]]
                        for space, items in kept.missing.items()},
            'missing_total': kept.total,
            'spaces_owned_by_the_mod': list(owned),
        },
    }

    if args.side_data != 'none':
        print()
        if args.side_data == 'copy':
            copied = _copy_side_data(context.source, data_dir)
            print(f'side data: copied {copied} files unchanged from the source mod')
        else:
            result = jsondata.process(context.source.data_dir,
                                      context.target.data_dir, data_dir,
                                      maps, layout=args.layout,
                                      stale_ids=replaced)
            print('side data:')
            print(result.summary())

    payload = None
    if not args.no_carry_resources:
        print()
        carried_exclude = ('widgetui',) if args.no_ui_layer else ()
        payload = resources.carry_over(context.source.data_dir, out_dir,
                                       exclude=carried_exclude)
        if payload.excluded:
            payload.notes.append(
                'widgetui/ was left behind: a data mod cannot deliver it, so '
                'the GUI layer travels in its own mod (--no-ui-layer)')
        print('mod payload outside the DAT folder:')
        print(payload.summary())
        # A mod that renames civilizations keeps the names in its strings file.
        # Shipping the data without it produces exactly the symptom of vanilla
        # civilization names with the mod otherwise active.
        if not payload.text_files and payload.mod_root is not None:
            print('WARNING: no strings/history files were found in the source '
                  'mod; any redefined display names will fall back to vanilla')
        report_document['resources_carried'] = {
            'mod_root': str(payload.mod_root) if payload.mod_root else None,
            'carried': payload.carried,
            'excluded': payload.excluded,
            'text_files': payload.text_files,
            'skipped': payload.skipped,
            'problems': payload.problems,
        }
        if not getattr(args, 'no_uplift_scenarios', False):
            scen_maps = scenario_uplift.ScenarioMaps.from_report_dict(report_document)
            try:
                scen_report = scenario_uplift.uplift_embedded_in_dir(out_dir, scen_maps)
            except scenario_uplift.ScenarioParserUnavailable as error:
                print()
                print(f'WARNING: carried scenarios/campaigns were NOT uplifted: {error}')
                report_document['scenarios_uplifted'] = {
                    'status': 'skipped_missing_parser',
                    'error': str(error),
                }
            else:
                if scen_report is not None:
                    print()
                    print('embedded scenarios/campaigns uplifted:')
                    print(scen_report.summary())
                    report_document['scenarios_uplifted'] = scen_report.to_dict()

    if args.side_data != 'none':
        print()
        outcome = _retarget_civ_names(context, out_dir)
        if not outcome.get('applied'):
            print(f'civilization name strings: not changed '
                  f'({outcome.get("reason")})')
        else:
            print('civilization name strings:')
            print(f'  redefined {outcome["name_ids_redefined"]} vanilla name '
                  f'ids so the mod\'s civilizations keep their own names')
            print(f'  wrote {outcome["strings_file"]}')
            if outcome['sample']:
                pairs = ', '.join(f'{key}={value!r}'
                                  for key, value in outcome['sample'].items())
                print(f'  e.g. {pairs}')
            for note in outcome.get('notes', [])[:6]:
                print(f'  note: {note}')
            for problem in outcome['problems'][:6]:
                print(f'  PROBLEM {problem}')
        report_document['civilization_names'] = outcome

    print()
    overlay_dirs = [resources.mod_root_of(context.source.data_dir)
                    or context.source.data_dir]
    for extra in (args.ui_from or '').split(';'):
        extra = extra.strip()
        if extra:
            overlay_dirs.append(Path(extra))
    if args.no_ui_layer:
        print('GUI layer: not shipped inside the data mod (--no-ui-layer).')
        print('  The game reads widgetui from *enabled* mods at startup and a '
              'dataset mod only activates when a game is created, so a copy '
              'here is inert and competes with the mods that do work.')
        if not args.ui_mod_out:
            print('  note: no --ui-mod-out was given either, so this build '
                  'ships no GUI layer at all')
        report_document['gui_layer'] = {
            'written': [],
            'skipped': list(widgetui.UI_FILES),
            'detail': {},
            'problems': [],
            'note': '--no-ui-layer',
        }
    else:
        ui = widgetui.build_ui_layer(context.target.data_dir, out_dir,
                                     overlay_dirs,
                                     materials_mode=args.materials_mode)
        print('GUI layer (merged over the current game, not replaced):')
        print(ui.summary())
        report_document['gui_layer'] = {
            'materials_mode': args.materials_mode,
            'written': ui.written,
            'skipped': ui.skipped,
            'detail': ui.detail,
            'problems': ui.problems,
        }

    if args.ui_mod_out:
        companion_dir = Path(args.ui_mod_out)
        companion = widgetui.build_ui_mod(
            context.target.data_dir, companion_dir, overlay_dirs,
            args.ui_mod_title or f'{args.mod_title or out_dir.name} (UI)',
            author=args.mod_author,
            description=args.ui_mod_description,
            version=args.ui_mod_version or args.mod_version,
            materials_mode=args.materials_mode)
        print()
        print('UI companion (its own regular mod, with no DAT in it):')
        print(companion.summary())
        if not args.no_ui_layer:
            print('  note: the data mod also ships the merged GUI layer; pass '
                  '--no-ui-layer to leave it to this mod alone')
        report_document['ui_companion'] = {
            'materials_mode': args.materials_mode,
            'path': str(companion_dir),
            'manifest': companion.manifest,
            'written': companion.written,
            'skipped': companion.skipped,
            'detail': companion.detail,
            'problems': companion.problems,
            'sources': [str(path) for path in overlay_dirs],
        }

    # The reports name absolute paths and exist for the person running the
    # uplift, so they go beside the mod tree, never inside it.
    diagnostics = reports.reports_dir(out_dir, args.report_out)
    diagnostics.mkdir(parents=True, exist_ok=True)
    if out_dir in diagnostics.parents or out_dir == diagnostics:
        print(f'warning: --report-out {diagnostics} is inside the mod tree; '
              f'the diagnostics would ship with it')

    report_path = diagnostics / reports.UPLIFT_REPORT
    report_path.write_text(json.dumps(report_document, indent=2) + '\n',
                           encoding='utf-8')
    print(f'wrote {report_path}')

    migration_path = diagnostics / reports.MIGRATION_REPORT
    assessment = migration.assess(context, report,
                                  source_dir=context.source.data_dir,
                                  target_dir=context.target.data_dir,
                                  generated_dir=data_dir,
                                  uplifted_dat=dat)
    migration_path.write_text(json.dumps(assessment, indent=2) + '\n',
                              encoding='utf-8')
    print()
    print('migration and collision report:')
    print(migration.summarise(assessment))
    print(f'wrote {migration_path}')
    return 0 if not report.has_problems else 2


def _write_mod_manifest(out_dir: Path, args: argparse.Namespace,
                        context: UpliftContext) -> Path:
    """Give the output an `info.json` so it is a mod the game can list.

    The build is written as its own standalone mod folder: never into the mod
    it came from, and never into the game's own data.
    """
    manifest = {
        'Author': args.mod_author or 'aoe2-uplift',
        'CacheStatus': 0,
        # Deliberately no file-system paths: the description is a blurb for the
        # mod manager, and the build's provenance lives in uplift-report.json.
        'Description': args.mod_description or (
            f'Uplifted by aoe2-uplift, an in-development AoE2 DE data-mod '
            f'uplift tool: this mod\'s {context.source.dat.version} data '
            f'rebuilt onto the current game\'s {context.target.dat.version} '
            f'data.'),
        'Title': ' '.join(
            part for part in (args.mod_title or out_dir.name,
                              args.mod_version) if part),
    }
    path = out_dir / 'info.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return path


def _retarget_civ_names(context: UpliftContext, out_dir: Path) -> dict:
    """Redefine the vanilla civ name strings the mod's slots point at.

    The current game names a civilization from the vanilla civ whose tech tree
    it occupies, so the mod's own `name_string_id` is ignored and the lobby
    shows vanilla names. Redefining the slot's name string is what actually
    renames the civilization.
    """
    source_dir = context.source.data_dir
    out_dat = out_dir / 'resources' / '_common' / 'dat'
    target_civs = jsondata.load(context.target.data_dir, 'civilizations.json')
    # Read the *output* civilizations.json: it has already been re-aliased onto
    # the vanilla slot names, which is what the slot lookup needs.
    built_civs = jsondata.load(out_dat, 'civilizations.json')
    if built_civs is None or target_civs is None:
        return {'applied': False, 'reason': 'civilizations.json missing'}

    slot_trees = jsondata.vanilla_slot_trees(target_civs.document)
    base_by_tree = {entry.get('tech_tree_name'): entry
                    for entry in target_civs.document.get('civilization_list', [])
                    if entry.get('tech_tree_name')}
    civs = built_civs.document['civilization_list']

    # The strings live in the mod root, not next to the DAT.
    source_root = resources.mod_root_of(source_dir) or source_dir
    strings_path = (source_root / jsondata.STRINGS_DIR
                    / jsondata.MODDED_STRINGS)
    if not strings_path.is_file():
        return {'applied': False,
                'reason': f'{jsondata.STRINGS_DIR}/{jsondata.MODDED_STRINGS} '
                          f'not in the source mod'}
    mod_strings = jsondata.load_strings(strings_path)
    base_strings = jsondata.load_strings(
        jsondata.base_strings_path(context.target.data_dir))

    overrides, messages = jsondata.slot_name_overrides(
        civs, slot_trees, mod_strings, base_by_tree,
        jsondata.slot_sources(context.target.data_dir), base_strings,
        target_civs.document['civilization_list'])
    notes = [message[len('note: '):] for message in messages
             if message.startswith('note: ')]
    problems = [message for message in messages
                if not message.startswith('note: ')]

    # Point each civ's own name_string_id at the string it will actually show,
    # so the file is self-consistent whichever path the game takes.
    retargeted = 0
    # The unique-unit name and description are string ids too, and a patch that
    # renumbers key-value ids strands them the same way: the Nubians' "Archer of
    # the Eyes" (5568 on the base patch) is 21323 in this game.
    moved = (jsondata.moved_string_ids(
        jsondata.texts_by_id(context.base.data_dir),
        jsondata.texts_by_id(context.target.data_dir))
        if context.based_on_supplied_base else {})
    resolved = jsondata.known_string_ids(context.source.data_dir,
                                         context.target.data_dir)
    repointed = 0
    for entry in civs:
        slot = base_by_tree.get(entry.get('tech_tree_name') or '')
        if slot and slot.get('name_string_id') \
                and entry.get('name_string_id') != slot.get('name_string_id'):
            entry['name_string_id'] = slot['name_string_id']
            retargeted += 1
        # Carry the description id too: the game reads the slot's, and the
        # string file above now defines it with this civilization's text.
        if slot and slot.get('tech_tree_description_string_id') \
                and entry.get('tech_tree_description_string_id') \
                != slot.get('tech_tree_description_string_id'):
            entry['tech_tree_description_string_id'] = \
                slot['tech_tree_description_string_id']
        for pair in entry.get('unique_unit_string_ids') or []:
            if not isinstance(pair, dict):
                continue
            for field, value in list(pair.items()):
                if isinstance(value, int) and value > 0 \
                        and value not in resolved and value in moved:
                    pair[field] = moved[value]
                    repointed += 1
    jsondata.write_document(built_civs.document, out_dat / 'civilizations.json')

    merged, changed = jsondata.merge_strings(
        strings_path.read_text(encoding='utf-8-sig'), overrides)
    target_strings = out_dir / jsondata.STRINGS_DIR / jsondata.MODDED_STRINGS
    target_strings.parent.mkdir(parents=True, exist_ok=True)
    target_strings.write_bytes(merged.encode('utf-8'))
    return {
        'applied': True,
        'strings_file': str(target_strings),
        'name_ids_redefined': len(overrides),
        'entries_changed': changed,
        'civ_name_ids_retargeted': retargeted,
        'unique_unit_string_ids_repointed': repointed,
        'sample': {str(key): overrides[key] for key in sorted(overrides)[:8]},
        'notes': notes,
        'problems': problems,
    }


def _refuse_to_clobber(out_dir: Path, force: bool) -> None:
    """Refuse to write into a directory that already holds an output tree."""
    resources = out_dir / 'resources'
    if resources.exists() and any(resources.rglob('*')):
        if not force:
            print(f'error: {resources} already contains files.\n'
                  'Stale files left in place would ship alongside the new ones '
                  '(for example an old civTechTrees.json next to the converted '
                  f'CivTechTrees/ folder).\nChoose an empty directory, or pass '
                  '--force to replace it.', file=sys.stderr)
            raise SystemExit(3)
        print(f'--force: removing {resources}')
        shutil.rmtree(resources)
        # widgetui is also written by the uplift; leaving a stale copy behind
        # would keep files the source mod no longer has.
        widgetui = out_dir / 'widgetui'
        if widgetui.is_dir():
            print(f'--force: removing {widgetui}')
            shutil.rmtree(widgetui)
        # Builds made before the reports moved out of the mod tree left these
        # behind; they must not be carried into a distribution by accident.
        for name in (reports.UPLIFT_REPORT, reports.MIGRATION_REPORT):
            stale = out_dir / name
            if stale.is_file():
                print(f'--force: removing leftover {stale}')
                stale.unlink()



def _copy_side_data(source: Dataset, data_dir: Path) -> int:
    """Carry the mod's JSON side data into the output, unmodified."""
    copied = 0
    for name in ('civTechTrees.json', 'linkedTechs.json', 'linkedUnits.json',
                 'unitlines.json', 'unitcategories.json', 'civilizations.json',
                 'sharedbuildings.json', 'dropsites.json', 'objreplacement.json'):
        candidate = source.data_dir / name
        if candidate.is_file():
            shutil.copy2(candidate, data_dir / name)
            copied += 1
    return copied


def _cmd_side_data(args: argparse.Namespace) -> int:
    context = _context(args)
    plan = Plan.load(args.plan) if args.plan else context.proposed_plan()
    maps = resolved_maps(context, plan)
    data_dir = Path(args.out) / 'resources' / '_common' / 'dat'
    data_dir.mkdir(parents=True, exist_ok=True)
    result = jsondata.process(context.source.data_dir, context.target.data_dir,
                              data_dir, maps, layout=args.layout)
    print(result.summary())
    return 0 if not result.problems else 1


def _cmd_review(args: argparse.Namespace) -> int:
    from aoe2_uplift.review import ReviewServer

    context = _context(args)
    plan_path = Path(args.plan or 'uplift-plan.json')
    if plan_path.is_file():
        plan = Plan.load(plan_path)
        print(f'editing existing plan {plan_path}')
    else:
        plan = context.proposed_plan()
        print(f'proposing a new plan at {plan_path}')
    ReviewServer(context=context, plan=plan, plan_path=plan_path,
                 port=args.port).serve(open_browser=args.open)
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    dataset = Dataset.load(args.path)
    report = verify.verify_dat(dataset.dat)
    print(report.summary())
    return 0 if report.ok else 1


def _cmd_audit(args: argparse.Namespace) -> int:
    dataset = Dataset.load(args.path)
    counts = refs.audit(dataset.dat)
    print('Integer fields the remapper does NOT touch, most frequent first.')
    print('Anything here that really holds an ID needs adding to refs.FIELD_REFS.')
    print()
    for (class_name, field_name), count in sorted(
            counts.items(), key=lambda item: -item[1])[:args.limit]:
        print(f'  {class_name:<20} {field_name:<32} x{count}')
    print(f'\n{len(counts)} undeclared int fields, '
          f'{sum(counts.values())} occurrences.')
    return 0


def _cmd_repack_gfx(args: argparse.Namespace) -> int:
    if not args.sd and not args.uhd:
        print('error: supply at least one --sd or --uhd graphics mod folder',
              file=sys.stderr)
        return 2
    max_part_bytes = (int(args.max_part_mb * 1_000_000)
                      if args.max_part_mb > 0 else 0)
    try:
        report = gfxrepack.repack(
            args.target,
            args.sd,
            args.out,
            uhd_sources=args.uhd,
            ui_extra_sources=args.ui_from,
            dat_path=args.dat,
            materials_mode=args.materials_mode,
            max_part_bytes=max_part_bytes,
            cleanup=not args.no_cleanup,
            hardlink=args.hardlink,
            force=args.force,
            sd_prefix=args.sd_prefix,
            uhd_prefix=args.uhd_prefix,
            sd_title=args.sd_title,
            uhd_title=args.uhd_title,
            author=args.author,
            version=args.mod_version,
            report_path=args.report_out,
        )
    except (FileExistsError, FileNotFoundError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 3
    print(report.summary())
    return 0 if report.ok else 2


def _cmd_uplift_scenarios(args: argparse.Namespace) -> int:
    try:
        maps = scenario_uplift.ScenarioMaps.from_report(args.report)
    except (FileNotFoundError, json.JSONDecodeError, KeyError) as error:
        print(f'error: cannot load uplift report {args.report}: {error}',
              file=sys.stderr)
        return 3
    try:
        report = scenario_uplift.uplift_path(
            args.source,
            args.out,
            maps,
            force=args.force,
            mod_title=args.mod_title,
            mod_version=args.mod_version,
            mod_author=args.mod_author,
            mod_description=args.mod_description,
            report_out=args.report_out,
            verify_read_back=not args.no_read_back,
        )
    except (
        FileExistsError,
        FileNotFoundError,
        ValueError,
        scenario_uplift.ScenarioParserUnavailable,
    ) as error:
        print(f'error: {error}', file=sys.stderr)
        return 3
    print(report.summary())
    if not report.all_read_back_ok or report.total_dropped_refs:
        return 2
    return 0


def _cmd_clean_smx(args: argparse.Namespace) -> int:
    try:
        report = smx.clean_smx_tree(
            Path(args.source),
            Path(args.out) if args.out else None,
            palettes_dir=Path(args.palettes) if args.palettes else None,
            alpha_cut=args.alpha_cut,
            workers=args.workers,
            dry_run=args.dry_run,
            force=args.force,
            preview_dir=Path(args.preview_dir) if args.preview_dir else None,
            preview_limit=args.preview_limit,
            report_out=Path(args.report_out) if args.report_out else None,
            hardlink_other=args.hardlink,
        )
    except (FileExistsError, FileNotFoundError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 3
    print(report.summary())
    if report.files:
        print('\ntop modified files:')
        for entry in report.files[:10]:
            tot = entry['pixels_removed'] + entry['pixels_recolored']
            print(
                f'  {tot:8,d} px ({entry["pixels_removed"]:6,d} rem / '
                f'{entry["pixels_recolored"]:6,d} unblend, '
                f'{entry["frames_modified"]}/{entry["frames_total"]} fr)  '
                f'{entry["file"]}'
            )
    return 0 if report.ok else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='aoe2-uplift',
        description='Move AoE2 DE data mods forward across patches and expansions.')
    parser.add_argument('--version', action='version', version=__version__)
    subparsers = parser.add_subparsers(dest='command', required=True)

    describe = subparsers.add_parser('describe', help='summarise a data set')
    describe.add_argument('path')
    describe.set_defaults(func=_cmd_describe)

    lineage = subparsers.add_parser('lineage', help='align two data sets by ID space')
    lineage.add_argument('old')
    lineage.add_argument('new')
    lineage.add_argument('--space')
    lineage.add_argument('-v', '--verbose', action='store_true')
    lineage.set_defaults(func=_cmd_lineage)

    plan = subparsers.add_parser('plan', help='write a reviewable uplift plan')
    plan.add_argument('source')
    plan.add_argument('target')
    plan.add_argument('--based-on', dest='based_on',
                      help='base game data the mod was built against')
    plan.add_argument('-o', '--out', default='uplift-plan.json')
    plan.add_argument('--plan', help='edit an existing plan instead of proposing one')
    plan.set_defaults(func=_cmd_plan)

    apply = subparsers.add_parser('apply', help='build the uplifted data set')
    apply.add_argument('source')
    apply.add_argument(
        '--restriction-rows', dest='restriction_rows',
        help='comma-separated SOURCE restriction rows this candidate is '
             'allowed to translate, e.g. 15,32; every other proven-equivalent '
             'row is left for its own candidate. Scope is by row, never by '
             'unit name.')
    apply.add_argument(
        '--terrain-migration', dest='terrain_migration',
        choices=('enabled', 'off-for-historical-reproduction'),
        default='enabled',
        help='ONLY for building a provenance-bearing replica of a historical '
             'artifact that predates the RaW terrain migration. The report '
             'records the mode and release validation rejects it. Never a '
             'release knob.')
    apply.add_argument(
        '--restriction-ownership', dest='restriction_ownership',
        choices=('placement-provenance',
                 'historical-equality-reproduction'),
        default='placement-provenance',
        help='ONLY for rebuilding a historical artifact byte for byte: the '
             'historical equality-based ownership decision, which violates '
             'I-14 and is rejected by release validation. Never a release '
             'knob.')
    apply.add_argument(
        '--restriction-translation', dest='restriction_translation',
        help='the restriction-translation manifest from '
             'tools/translate_restrictions.py; the units that keep a mod '
             'record have their terrain_restriction resolved through it')
    apply.add_argument('target')
    apply.add_argument('-o', '--out', required=True)
    apply.add_argument('--plan')
    apply.add_argument('--based-on', dest='based_on',
                       help='base game data the mod was built against; lineage '
                            'is then computed between two real game versions')
    apply.add_argument('--side-data', choices=('convert', 'copy', 'none'),
                       default='convert',
                       help='convert rewrites side-data IDs and matches the '
                            'target layout; copy leaves the files byte-identical')
    apply.add_argument('--layout', choices=('per_civ', 'monolithic'),
                       help='force an output tech-tree layout')
    apply.add_argument('-f', '--force', action='store_true',
                       help='replace an output directory that already has files')
    apply.add_argument('--mod-title', help='Title recorded in the output info.json')
    apply.add_argument('--mod-author', help='Author recorded in the output info.json')
    apply.add_argument('--mod-version',
                       help='build version recorded in info.json; the Title '
                            'becomes "<title> <version>"')
    apply.add_argument('--mod-description',
                       help='exact Description for the output info.json; '
                            'defaults to a short blurb with no file paths')
    apply.add_argument('--no-carry-resources', action='store_true',
                       help='do not copy the source mod\'s files outside the '
                            'DAT folder (strings, history, widgetui)')
    apply.add_argument('--no-uplift-scenarios', action='store_true',
                       help='do not rewrite carried .aoe2scenario/.aoe2campaign '
                            'files with the uplift ID maps')
    apply.add_argument('--no-neutralise-civ-refs', action='store_true',
                       help='leave patch-inherited technologies pointing at '
                            'civilizations the mod does not have')
    apply.add_argument('--neutralise-owned-civ-refs', action='store_true',
                       help='also retire the mod\'s own out-of-range civ '
                             'indices, so verify reports no out-of-range ref; '
                             'the record keeps its effect but loses its '
                             'research location, or -1 would make it '
                             'researchable by every civilization')
    apply.add_argument('--ui-from',
                       help='semicolon-separated extra mod folders whose '
                            'widgetui files should also be merged (e.g. the '
                            'companion graphics mods)')
    apply.add_argument('--no-ui-layer', action='store_true',
                       help='do not ship the merged GUI layer inside the data '
                            'mod, and do not carry the source mod\'s own '
                            'widgetui folder into it; the game reads widgetui '
                            'from enabled mods at startup, so a copy in a '
                            'dataset mod is inert. Use --ui-mod-out to send it '
                            'to its own mod')
    apply.add_argument('--ui-mod-out',
                       help='also write the merged GUI layer as its own '
                            'standalone regular mod in this directory')
    apply.add_argument('--ui-mod-title',
                       help='Title recorded in the companion mod\'s info.json '
                            '(default: the data mod\'s title plus " (UI)")')
    apply.add_argument('--ui-mod-version',
                       help='build version for the companion mod; defaults to '
                            '--mod-version')
    apply.add_argument('--ui-mod-description',
                       help='exact Description for the companion mod\'s '
                            'info.json')
    apply.add_argument('--materials-mode',
                       choices=widgetui.MATERIALS_MODES,
                       default='merged',
                       help='how to emit GUI materials: "merged" writes a '
                            'full widgetui/materials.json (pre-Winter-2026 DE '
                            'builds); "modded" writes an additive '
                            'widgetui/moddedmaterials.json delta with no base '
                            'atlas sheets')
    apply.add_argument('--report-out',
                       help='directory for uplift-report.json and '
                            'migration-report.json; they are written beside '
                            'the mod tree, never inside it, because they name '
                            'absolute paths')
    apply.set_defaults(func=_cmd_apply)

    side_data = subparsers.add_parser(
        'side-data', help='only convert the JSON side data, not the DAT')
    side_data.add_argument('source')
    side_data.add_argument('target')
    side_data.add_argument('-o', '--out', required=True)
    side_data.add_argument('--plan')
    side_data.add_argument('--based-on', dest='based_on')
    side_data.add_argument('--layout', choices=('per_civ', 'monolithic'))
    side_data.set_defaults(func=_cmd_side_data)

    verify_parser = subparsers.add_parser('verify', help='check a data set')
    verify_parser.add_argument('path')
    verify_parser.set_defaults(func=_cmd_verify)

    review = subparsers.add_parser(
        'review', help='open the page where the author decides ID placements')
    review.add_argument('source')
    review.add_argument('target')
    review.add_argument('--plan', help='plan file to read and write')
    review.add_argument('--based-on', dest='based_on')
    review.add_argument('--port', type=int, default=8765)
    review.add_argument('--no-open', dest='open', action='store_false',
                        help='do not launch a browser')
    review.set_defaults(func=_cmd_review)

    audit = subparsers.add_parser('audit', help='list ID-free int fields')
    audit.add_argument('path')
    audit.add_argument('--limit', type=int, default=30)
    audit.set_defaults(func=_cmd_audit)

    repack_gfx = subparsers.add_parser(
        'repack-gfx',
        help='repack multi-part SD/UHD graphics mods onto the current GUI format')
    repack_gfx.add_argument(
        'target',
        help='target game data directory (e.g. .../AoE2DE/resources/_common/dat)')
    repack_gfx.add_argument(
        '--sd', action='append', default=[],
        help='standard-definition graphics mod folder (repeatable)')
    repack_gfx.add_argument(
        '--uhd', action='append', default=[],
        help='UHD (_x2) graphics mod folder (repeatable)')
    repack_gfx.add_argument(
        '--ui-from', action='append', default=[], dest='ui_from',
        help='extra UI overlay mod folder applied before SD packs (e.g. the '
             'data mod for its icons.json; repeatable)')
    repack_gfx.add_argument(
        '--dat',
        help='optional DAT file or data directory for DAT-verified sprite '
             'filename typo repairs')
    repack_gfx.add_argument('-o', '--out', required=True,
                            help='output root directory for repacked mod parts')
    repack_gfx.add_argument(
        '--materials-mode', choices=widgetui.MATERIALS_MODES, default='modded',
        help='GUI materials output: "modded" emits additive '
             'widgetui/moddedmaterials.json (default); "merged" emits full '
             'widgetui/materials.json')
    repack_gfx.add_argument(
        '--max-part-mb', type=float,
        default=gfxrepack.DEFAULT_MAX_PART_BYTES / 1_000_000,
        help='maximum megabytes per output mod part (0 = single part per tier; '
             'default: 1200)')
    repack_gfx.add_argument(
        '--no-cleanup', action='store_true',
        help='skip junk stripping, stray _x2 routing, and DAT sprite renames')
    repack_gfx.add_argument(
        '--hardlink', action='store_true',
        help='hardlink unchanged asset files instead of copying when possible')
    repack_gfx.add_argument(
        '-f', '--force', action='store_true',
        help='replace an output directory that already has files')
    repack_gfx.add_argument('--sd-prefix', default='raw-graphics-uplifted')
    repack_gfx.add_argument('--uhd-prefix',
                            default='raw-enhanced-graphics-uplifted')
    repack_gfx.add_argument('--sd-title', default='Rome at War Graphics')
    repack_gfx.add_argument('--uhd-title',
                            default='Rome at War Enhanced Graphics')
    repack_gfx.add_argument('--author', default='aoe2-uplift')
    repack_gfx.add_argument('--mod-version', dest='mod_version',
                            help='optional version suffix appended to part Titles')
    repack_gfx.add_argument(
        '--report-out',
        help='path for the JSON repack report (default: beside --out)')
    repack_gfx.set_defaults(func=_cmd_repack_gfx)

    uplift_scen = subparsers.add_parser(
        'uplift-scenarios',
        help='remap .aoe2scenario / .aoe2campaign files (or a campaign mod '
             'folder) using an uplift-report.json')
    uplift_scen.add_argument(
        'source',
        help='path to a .aoe2scenario file, .aoe2campaign file, or mod folder')
    uplift_scen.add_argument(
        '-o', '--out', required=True,
        help='output file or directory (isolated; source is never modified)')
    uplift_scen.add_argument(
        '--report', required=True,
        help='uplift-report.json (or build/reports folder containing it) from '
             'aoe2-uplift apply')
    uplift_scen.add_argument(
        '-f', '--force', action='store_true',
        help='overwrite an existing output file or non-empty directory')
    uplift_scen.add_argument('--mod-title', help='Title for output info.json')
    uplift_scen.add_argument('--mod-version', help='Version suffix for output Title')
    uplift_scen.add_argument('--mod-author', help='Author for output info.json')
    uplift_scen.add_argument('--mod-description', help='Description for output info.json')
    uplift_scen.add_argument(
        '--report-out',
        help='path for scenario-uplift-report.json (default: beside --out)')
    uplift_scen.add_argument(
        '--no-read-back', action='store_true',
        help='skip re-parsing each written scenario/campaign to verify read-back')
    uplift_scen.set_defaults(func=_cmd_uplift_scenarios)

    clean_smx = subparsers.add_parser(
        'clean-smx',
        help='remove and unblend stray chroma-key magenta fringe pixels in '
             'AoE2:DE .smx sprites')
    clean_smx.add_argument(
        'source',
        help='path to an .smx file or a graphics mod directory')
    clean_smx.add_argument(
        '-o', '--out',
        help='output .smx file or directory (required unless --dry-run)')
    clean_smx.add_argument(
        '--palettes',
        help='path to AoE2:DE resources/_common/palettes directory '
             '(defaults to auto-discovered game install)')
    clean_smx.add_argument(
        '--alpha-cut', type=float, default=smx.DEFAULT_ALPHA_CUT,
        help='alpha threshold below which magenta fringe becomes transparent '
             'instead of being unblended (default: 0.50)')
    clean_smx.add_argument(
        '--workers', type=int,
        help='number of parallel worker processes (default: up to 12 CPU cores)')
    clean_smx.add_argument(
        '--dry-run', action='store_true',
        help='scan and report without writing any files')
    clean_smx.add_argument(
        '-f', '--force', action='store_true',
        help='replace an existing output file or directory')
    clean_smx.add_argument(
        '--hardlink', action='store_true',
        help='hardlink non-SMX files instead of copying them')
    clean_smx.add_argument(
        '--preview-dir',
        help='optional directory for before/after PNG previews of top modified sprites')
    clean_smx.add_argument(
        '--preview-limit', type=int, default=12,
        help='maximum number of sprites to render into --preview-dir (default: 12)')
    clean_smx.add_argument(
        '--report-out',
        help='optional path to write the JSON cleaning report')
    clean_smx.set_defaults(func=_cmd_clean_smx)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
