"""Uplift AoE2:DE ``.aoe2scenario`` and ``.aoe2campaign`` files using a DAT uplift's ID maps.

A DAT uplift moves mod units, technologies, graphics, sounds, and carried
terrains off patch-introduced slots. Any scenario or campaign that accompanies
the mod still stores the mod's *source* IDs in:

* placed map units (``unit.unit_const``),
* per-player disabled tech / unit / building lists in ``Options``,
* trigger conditions (``object_list``, ``technology``, ``local_technology``),
* trigger effects (``object_list_unit_id``, ``object_list_unit_id_2``,
  ``building_list``, ``technology``, ``local_technology``, matching ``item_id``
  mirrors, and ``Modify Attribute`` ``SET`` values for unit/graphic/sound/tech/
  terrain attributes),
* map tile terrains and terrain layers (for carried mod terrains), and
* player civilizations (if the civilization space moved).

This module applies the *same* authoritative placement maps emitted by
``aoe2-uplift apply`` (``uplift-report.json`` or in-memory ``resolved`` +
``report``) so DAT and scenarios never drift out of sync (Invariant I-07).

Requires ``AoE2ScenarioParser`` (``pip install AoE2ScenarioParser``) for full
``.aoe2scenario`` parsing and serialization; importing this module without it
succeeds and raises a clear error only when scenario uplifting is invoked.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aoe2_uplift import campaign, reports

#: Trigger ``Effect.effect_type`` values whose ``item_id`` mirrors a resource ID
#: (``tribute_list``), NEVER a unit or technology ID.
_RESOURCE_EFFECT_TYPES = frozenset({
    5,   # TRIBUTE
    52,  # MODIFY_RESOURCE
    53,  # MODIFY_RESOURCE_BY_VARIABLE
})

#: ``EffectId.MODIFY_ATTRIBUTE`` value in AoE2:DE.
_EFFECT_MODIFY_ATTRIBUTE = 51

#: ``Operation.SET`` value in AoE2:DE ``Modify Attribute`` effects.
_OPERATION_SET = 1

#: ``Modify Attribute`` ``object_attributes`` enum values whose ``quantity``
#: holds a DAT ID when ``operation == SET``. Derived directly from
#: ``AoE2ScenarioParser.datasets.trigger_lists.ObjectAttribute``.
OBJECT_ATTRIBUTE_SPACES: dict[int, str] = {
    # Unit IDs
    16: 'unit',   # PROJECTILE_UNIT
    42: 'unit',   # TRAIN_LOCATION
    56: 'unit',   # TRAIT_PIECE
    57: 'unit',   # DEAD_UNIT_ID
    65: 'unit',   # SECONDARY_PROJECTILE_UNIT
    66: 'unit',   # BLOOD_UNIT
    125: 'unit',  # CHARGE_PROJECTILE_UNIT
    145: 'unit',  # TRAILING_UNIT
    202: 'unit',  # STACK_UNIT
    203: 'unit',  # HEAD_UNIT
    204: 'unit',  # TRANSFORM_UNIT
    205: 'unit',  # PILE_UNIT
    206: 'unit',  # ANNEX_UNIT_1
    207: 'unit',  # ANNEX_UNIT_2
    208: 'unit',  # ANNEX_UNIT_3
    209: 'unit',  # ANNEX_UNIT_4
    # Graphic IDs
    70: 'graphic',   # ATTACK_GRAPHIC
    71: 'graphic',   # STANDING_GRAPHIC
    72: 'graphic',   # STANDING_GRAPHIC_2
    73: 'graphic',   # DYING_GRAPHIC
    74: 'graphic',   # UNDEAD_GRAPHIC
    75: 'graphic',   # WALKING_GRAPHIC
    76: 'graphic',   # RUNNING_GRAPHIC
    77: 'graphic',   # SPECIAL_GRAPHIC
    82: 'graphic',   # IDLE_ATTACK_GRAPHIC
    83: 'graphic',   # HERO_GLOW_GRAPHIC
    84: 'graphic',   # GARRISON_GRAPHIC
    85: 'graphic',   # CONSTRUCTION_GRAPHIC
    86: 'graphic',   # SNOW_GRAPHIC
    87: 'graphic',   # DESTRUCTION_GRAPHIC
    88: 'graphic',   # DESTRUCTION_RUBBLE_GRAPHIC
    89: 'graphic',   # RESEARCHING_GRAPHIC
    90: 'graphic',   # RESEARCH_COMPLETED_GRAPHIC
    91: 'graphic',   # DAMAGE_GRAPHIC
    131: 'graphic',  # ATTACK_GRAPHIC_2
    183: 'graphic',  # SPAWNING_GRAPHIC
    184: 'graphic',  # UPGRADE_GRAPHIC
    # Sound IDs
    92: 'sound',   # SELECTION_SOUND
    94: 'sound',   # DYING_SOUND
    96: 'sound',   # TRAIN_SOUND
    98: 'sound',   # DAMAGE_SOUND
    132: 'sound',  # COMMAND_SOUND
    134: 'sound',  # MOVE_SOUND
    136: 'sound',  # CONSTRUCTION_SOUND
    138: 'sound',  # TRANSFORM_SOUND
    # Tech IDs
    195: 'tech',   # INITIATED_TECH_ID
    # Terrain IDs
    34: 'terrain',   # FOUNDATION_TERRAIN
    191: 'terrain',  # PLACEMENT_TERRAIN1
    192: 'terrain',  # PLACEMENT_TERRAIN2
    193: 'terrain',  # PLACEMENT_CENTER_TERRAIN_1
    194: 'terrain',  # PLACEMENT_CENTER_TERRAIN_2
    # Terrain restriction IDs
    53: 'terrain_restriction',  # TERRAIN_RESTRICTION_ID
}

#: Regex matching AI script ``(defconst <name> <int>)`` lines for advisory audit.
_PER_DEFCONST_RE = re.compile(r'\(defconst\s+([^\s()]+)\s+(\d+)\)')


class ScenarioParserUnavailable(RuntimeError):
    """Raised when ``AoE2ScenarioParser`` is not installed."""


def _import_asp():
    try:
        from AoE2ScenarioParser import settings
        from AoE2ScenarioParser.exceptions.asp_exceptions import (
            UnsupportedAttributeError,
        )
        from AoE2ScenarioParser.scenarios.aoe2_de_scenario import AoE2DEScenario
        from AoE2ScenarioParser.scenarios.scenario_store import store
    except ImportError as error:
        raise ScenarioParserUnavailable(
            'AoE2ScenarioParser is required to uplift .aoe2scenario and '
            '.aoe2campaign files. Install it with: pip install AoE2ScenarioParser'
        ) from error
    settings.PRINT_STATUS_UPDATES = False
    settings.SHOW_SCENARIO_VERSION_WARNINGS = False
    return AoE2DEScenario, UnsupportedAttributeError, store


@dataclass
class ScenarioMaps:
    """Authoritative source -> destination ID maps for scenario uplifting."""

    spaces: dict[str, dict[int, int]] = field(default_factory=dict)
    dropped: dict[str, frozenset[int]] = field(default_factory=dict)
    source_report: str | None = None

    def map_for(self, space: str) -> dict[int, int]:
        return self.spaces.get(space, {})

    def dropped_for(self, space: str) -> frozenset[int]:
        return self.dropped.get(space, frozenset())

    def moved_ids(self, space: str) -> dict[int, int]:
        return {old: new for old, new in self.map_for(space).items() if old != new}

    @classmethod
    def from_report_dict(cls, document: dict[str, Any],
                         *, source_path: str | None = None) -> 'ScenarioMaps':
        provenance = document.get('provenance') or {}
        spaces: dict[str, dict[int, int]] = {}
        dropped: dict[str, frozenset[int]] = {}
        for name, entry in provenance.items():
            if not isinstance(entry, dict):
                continue
            mapping = {
                int(old): int(new)
                for old, new in (entry.get('source_to_destination') or {}).items()
            }
            if mapping:
                spaces[name] = mapping
            drop_list = entry.get('dropped') or []
            if drop_list:
                dropped[name] = frozenset(int(x) for x in drop_list)

        # Mod-owned terrains carried beyond restriction coverage (e.g. 26->134,
        # 37->135, 117->136) live outside `provenance['terrain']` when terrain
        # policy is `target`. Merge them explicitly so map tiles and triggers
        # referencing carried mod terrains follow them to their destination IDs.
        terrain_map = dict(spaces.get('terrain', {}))
        for item in document.get('raw_owned_terrains_carried') or []:
            src_t = item.get('source_terrain')
            dst_t = item.get('destination_terrain')
            if isinstance(src_t, int) and isinstance(dst_t, int):
                terrain_map[src_t] = dst_t
        if terrain_map:
            spaces['terrain'] = terrain_map

        return cls(spaces=spaces, dropped=dropped, source_report=source_path)

    @classmethod
    def from_report(cls, path: Path | str) -> 'ScenarioMaps':
        report_path = Path(path)
        if report_path.is_dir():
            candidate = report_path / 'uplift-report.json'
            if candidate.is_file():
                report_path = candidate
            else:
                sibling = reports.reports_dir(report_path) / reports.UPLIFT_REPORT
                if sibling.is_file():
                    report_path = sibling
        document = json.loads(report_path.read_text(encoding='utf-8'))
        return cls.from_report_dict(document, source_path=str(report_path))


@dataclass
class ScenarioUpliftResult:
    """Summary of remapping one ``.aoe2scenario``."""

    name: str
    scenario_version: str = ''
    units_checked: int = 0
    triggers_checked: int = 0
    tiles_checked: int = 0
    remapped_by_category: dict[str, int] = field(default_factory=dict)
    remapped_by_space: dict[str, int] = field(default_factory=dict)
    dropped_refs: list[dict[str, Any]] = field(default_factory=list)
    examples: list[dict[str, Any]] = field(default_factory=list)
    read_back_ok: bool = False

    @property
    def total_remapped(self) -> int:
        return sum(self.remapped_by_category.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'scenario_version': self.scenario_version,
            'units_checked': self.units_checked,
            'triggers_checked': self.triggers_checked,
            'tiles_checked': self.tiles_checked,
            'total_remapped': self.total_remapped,
            'remapped_by_category': dict(sorted(self.remapped_by_category.items())),
            'remapped_by_space': dict(sorted(self.remapped_by_space.items())),
            'dropped_refs_count': len(self.dropped_refs),
            'dropped_refs': self.dropped_refs[:50],
            'examples': self.examples[:25],
            'read_back_ok': self.read_back_ok,
        }


@dataclass
class CampaignUpliftResult:
    """Summary of remapping one ``.aoe2campaign`` container."""

    name: str
    version: str
    scenarios: list[ScenarioUpliftResult] = field(default_factory=list)
    read_back_ok: bool = False

    @property
    def total_remapped(self) -> int:
        return sum(item.total_remapped for item in self.scenarios)

    @property
    def dropped_refs_count(self) -> int:
        return sum(len(item.dropped_refs) for item in self.scenarios)

    def to_dict(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'version': self.version,
            'scenario_count': len(self.scenarios),
            'total_remapped': self.total_remapped,
            'dropped_refs_count': self.dropped_refs_count,
            'read_back_ok': self.read_back_ok,
            'scenarios': [item.to_dict() for item in self.scenarios],
        }


@dataclass
class ModScenarioUpliftReport:
    """Combined report for uplifting a scenario, campaign, or whole mod tree."""

    source: str
    output: str
    report_source: str | None = None
    scenarios: list[ScenarioUpliftResult] = field(default_factory=list)
    campaigns: list[CampaignUpliftResult] = field(default_factory=list)
    copied_files: int = 0
    ai_scripts_audit: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total_remapped(self) -> int:
        return (sum(item.total_remapped for item in self.scenarios)
                + sum(item.total_remapped for item in self.campaigns))

    @property
    def total_dropped_refs(self) -> int:
        return (sum(len(item.dropped_refs) for item in self.scenarios)
                + sum(item.dropped_refs_count for item in self.campaigns))

    @property
    def all_read_back_ok(self) -> bool:
        return (all(item.read_back_ok for item in self.scenarios)
                and all(item.read_back_ok for item in self.campaigns))

    def to_dict(self) -> dict[str, Any]:
        return {
            'source': self.source,
            'output': self.output,
            'report_source': self.report_source,
            'total_remapped': self.total_remapped,
            'total_dropped_refs': self.total_dropped_refs,
            'all_read_back_ok': self.all_read_back_ok,
            'copied_files': self.copied_files,
            'scenarios': [item.to_dict() for item in self.scenarios],
            'campaigns': [item.to_dict() for item in self.campaigns],
            'ai_scripts_audit': self.ai_scripts_audit,
        }

    def summary(self) -> str:
        lines = [
            f'source: {self.source}',
            f'output: {self.output}',
            f'campaigns: {len(self.campaigns)}, standalone scenarios: {len(self.scenarios)}, '
            f'other files copied: {self.copied_files}',
            f'total ID references remapped: {self.total_remapped}, '
            f'dropped-ID refs: {self.total_dropped_refs}, '
            f'read-back OK: {self.all_read_back_ok}',
        ]
        for camp in self.campaigns:
            lines.append(
                f'  campaign {camp.name} (v{camp.version}, {len(camp.scenarios)} scenarios): '
                f'{camp.total_remapped} remapped, {camp.dropped_refs_count} dropped, '
                f'read-back={"OK" if camp.read_back_ok else "FAIL"}'
            )
            for item in camp.scenarios:
                cats = ', '.join(
                    f'{k}={v}' for k, v in sorted(item.remapped_by_category.items())
                ) or 'unchanged'
                lines.append(
                    f'    [{item.name}] v{item.scenario_version}: '
                    f'{item.total_remapped} remapped ({cats})'
                    + (f', DROPPED={len(item.dropped_refs)}' if item.dropped_refs else '')
                )
        for item in self.scenarios:
            cats = ', '.join(
                f'{k}={v}' for k, v in sorted(item.remapped_by_category.items())
            ) or 'unchanged'
            lines.append(
                f'  scenario {item.name} (v{item.scenario_version}): '
                f'{item.total_remapped} remapped ({cats}), '
                f'read-back={"OK" if item.read_back_ok else "FAIL"}'
                + (f', DROPPED={len(item.dropped_refs)}' if item.dropped_refs else '')
            )
        if self.ai_scripts_audit:
            lines.append(
                f'  advisory: {len(self.ai_scripts_audit)} .per AI script(s) have '
                f'defconst values overlapping moved unit/tech IDs (review report)'
            )
        return '\n'.join(lines)


def _safe_get(obj: Any, attr: str, unsupported_exc: type[Exception]) -> Any:
    try:
        return getattr(obj, attr)
    except (AttributeError, unsupported_exc):
        return None


def _remap_id(value: Any, space: str, maps: ScenarioMaps,
              category: str, where: str,
              by_category: Counter, by_space: Counter,
              dropped_refs: list[dict[str, Any]],
              examples: list[dict[str, Any]]) -> tuple[int | None, bool]:
    """Resolve one integer ID through `maps`.

    Returns ``(new_value, changed)``. Negative sentinels (``-1``) and ``None``
    are never remapped. A reference to a dropped source ID is recorded in
    ``dropped_refs`` and left untouched rather than silently clamped.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, False
    if isinstance(value, float):
        if not value.is_integer():
            return None, False
        int_value = int(value)
    else:
        int_value = value
    if int_value < 0:
        return None, False
    if int_value in maps.dropped_for(space):
        dropped_refs.append({
            'space': space,
            'category': category,
            'where': where,
            'source_id': int_value,
        })
        return None, False
    new_value = maps.map_for(space).get(int_value)
    if new_value is None or new_value == int_value:
        return None, False
    by_category[category] += 1
    by_space[space] += 1
    if len(examples) < 25:
        examples.append({
            'space': space,
            'category': category,
            'where': where,
            'was': int_value,
            'now': new_value,
        })
    return new_value, True


def _apply_to_loaded_scenario(
    scen: Any,
    name: str,
    maps: ScenarioMaps,
    unsupported_exc: type[Exception],
) -> ScenarioUpliftResult:
    by_category: Counter = Counter()
    by_space: Counter = Counter()
    dropped_refs: list[dict[str, Any]] = []
    examples: list[dict[str, Any]] = []

    # 1. Placed units on the map
    units = scen.unit_manager.get_all_units()
    for unit in units:
        new_id, changed = _remap_id(
            unit.unit_const, 'unit', maps,
            'placed_unit', f'unit[{unit.reference_id}]',
            by_category, by_space, dropped_refs, examples,
        )
        if changed and new_id is not None:
            unit.unit_const = new_id

    # 2. Per-player disabled techs / units / buildings in Options
    opt_sec = scen.sections.get('Options')
    if opt_sec is not None:
        option_lists = (
            ('disabled_tech_ids_player_', 'tech', 'disabled_tech'),
            ('disabled_unit_ids_player_', 'unit', 'disabled_unit'),
            ('disabled_building_ids_player_', 'unit', 'disabled_building'),
        )
        for prefix, space, category in option_lists:
            for player_num in range(1, 17):
                key = f'{prefix}{player_num}'
                if key not in opt_sec.retriever_map:
                    continue
                values = getattr(opt_sec, key, None)
                if not values:
                    continue
                updated = list(values)
                mutated = False
                for idx, entry in enumerate(updated):
                    new_id, changed = _remap_id(
                        entry, space, maps,
                        category, f'{key}[{idx}]',
                        by_category, by_space, dropped_refs, examples,
                    )
                    if changed and new_id is not None:
                        updated[idx] = new_id
                        mutated = True
                if mutated:
                    setattr(opt_sec, key, updated)

    # 3. Map terrain tiles and layers (carried mod terrains)
    tiles = scen.map_manager.terrain
    if maps.map_for('terrain'):
        for idx, tile in enumerate(tiles):
            new_t, changed = _remap_id(
                tile.terrain_id, 'terrain', maps,
                'map_terrain', f'tile[{idx}].terrain_id',
                by_category, by_space, dropped_refs, examples,
            )
            if changed and new_t is not None:
                tile.terrain_id = new_t
            if tile.layer is not None and tile.layer >= 0:
                new_l, l_changed = _remap_id(
                    tile.layer, 'terrain', maps,
                    'map_terrain_layer', f'tile[{idx}].layer',
                    by_category, by_space, dropped_refs, examples,
                )
                if l_changed and new_l is not None:
                    tile.layer = new_l

    # 4. Player civilizations (only if civ IDs moved)
    if maps.moved_ids('civ'):
        data_header = scen.sections.get('DataHeader')
        player_data = (getattr(data_header, 'player_data_1', None)
                       if data_header is not None else None)
        for p_idx, p_entry in enumerate(player_data or ()):
            civ_val = getattr(p_entry, 'civilization', None)
            new_c, changed = _remap_id(
                civ_val, 'civ', maps,
                'player_civ', f'player[{p_idx}].civilization',
                by_category, by_space, dropped_refs, examples,
            )
            if changed and new_c is not None:
                p_entry.civilization = new_c

    # 5. Triggers: Conditions & Effects
    triggers = scen.trigger_manager.triggers
    for trig in triggers:
        t_label = f'trigger[{trig.trigger_id}:{trig.name!r}]'
        for c_idx, cond in enumerate(trig.conditions):
            c_where = f'{t_label}.cond[{c_idx}]'
            for field_name, space, category in (
                ('object_list', 'unit', 'condition_unit'),
                ('technology', 'tech', 'condition_tech'),
                ('local_technology', 'tech', 'condition_local_tech'),
            ):
                val = _safe_get(cond, field_name, unsupported_exc)
                new_id, changed = _remap_id(
                    val, space, maps,
                    category, f'{c_where}.{field_name}',
                    by_category, by_space, dropped_refs, examples,
                )
                if changed and new_id is not None:
                    setattr(cond, field_name, new_id)

        for e_idx, eff in enumerate(trig.effects):
            e_where = f'{t_label}.eff[{e_idx}]'
            eff_type = getattr(eff, 'effect_type', None)
            is_resource_effect = eff_type in _RESOURCE_EFFECT_TYPES
            old_item_id = _safe_get(eff, 'item_id', unsupported_exc)

            for field_name, space, category, mirror_item in (
                ('object_list_unit_id', 'unit', 'effect_unit', not is_resource_effect),
                ('object_list_unit_id_2', 'unit', 'effect_unit_2', False),
                ('building_list', 'unit', 'effect_building', False),
                ('technology', 'tech', 'effect_tech', not is_resource_effect),
                ('local_technology', 'tech', 'effect_local_tech', False),
            ):
                val = _safe_get(eff, field_name, unsupported_exc)
                new_id, changed = _remap_id(
                    val, space, maps,
                    category, f'{e_where}.{field_name}',
                    by_category, by_space, dropped_refs, examples,
                )
                if changed and new_id is not None:
                    setattr(eff, field_name, new_id)
                    if mirror_item and isinstance(old_item_id, int) and old_item_id == val:
                        eff.item_id = new_id
                        by_category['effect_item_id_mirror'] += 1

            # Modify Attribute (`SET`) carrying a DAT ID in `quantity`
            if eff_type == _EFFECT_MODIFY_ATTRIBUTE:
                attr_id = _safe_get(eff, 'object_attributes', unsupported_exc)
                operation = _safe_get(eff, 'operation', unsupported_exc)
                attr_space = OBJECT_ATTRIBUTE_SPACES.get(attr_id)
                if attr_space is not None and operation == _OPERATION_SET:
                    qty = _safe_get(eff, 'quantity', unsupported_exc)
                    new_qty, changed = _remap_id(
                        qty, attr_space, maps,
                        f'effect_modify_attr_{attr_space}',
                        f'{e_where}.quantity(attr={attr_id})',
                        by_category, by_space, dropped_refs, examples,
                    )
                    if changed and new_qty is not None:
                        eff.quantity = float(new_qty) if isinstance(qty, float) else new_qty

    return ScenarioUpliftResult(
        name=name,
        scenario_version=str(getattr(scen, 'scenario_version', '')),
        units_checked=len(units),
        triggers_checked=len(triggers),
        tiles_checked=len(tiles),
        remapped_by_category=dict(by_category),
        remapped_by_space=dict(by_space),
        dropped_refs=dropped_refs,
        examples=examples,
    )


def _clear_asp_scenario(store: Any, scen: Any) -> None:
    if scen is None:
        return
    try:
        store.remove_scenario(scen.uuid)
    except Exception:
        pass


#: Track the scenario version first loaded into `AoE2ScenarioParser` in this
#: Python process. ASP mutates class-level manager link tables per scenario
#: version, so loading a different version in the same process (e.g. `1.53`
#: followed by `1.51` inside `Julius Caesar.aoe2campaign`) raises
#: `UnsupportedAttributeError` on write. Whenever a file's version differs from
#: `_LOADED_ASP_VERSION`, we run it in a clean child Python process.
_LOADED_ASP_VERSION: str | None = None


def _peek_scenario_version(path: Path) -> str | None:
    try:
        head = path.read_bytes()[:4]
        text = head.decode('ascii')
        if len(text) == 4 and text[0].isdigit() and text[1] == '.':
            return text
    except (OSError, UnicodeDecodeError):
        pass
    return None


def _uplift_scenario_in_subprocess(
    src: Path,
    dst: Path,
    maps: ScenarioMaps,
    *,
    verify_read_back: bool,
) -> ScenarioUpliftResult:
    """Run `uplift_scenario_file` in a fresh Python process for version isolation."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        maps_file = tmp_dir / 'maps.json'
        res_file = tmp_dir / 'result.json'
        maps_file.write_text(json.dumps({
            'spaces': {
                name: {str(k): v for k, v in mapping.items()}
                for name, mapping in maps.spaces.items()
            },
            'dropped': {
                name: sorted(ids) for name, ids in maps.dropped.items()
            },
            'source_report': maps.source_report,
        }), encoding='utf-8')
        env = dict(os.environ)
        src_root = str(Path(__file__).resolve().parents[1])
        existing_pp = env.get('PYTHONPATH', '')
        env['PYTHONPATH'] = (
            f'{src_root}{os.pathsep}{existing_pp}' if existing_pp else src_root
        )
        cmd = [
            sys.executable, '-m', 'aoe2_uplift.scenario_uplift',
            str(src), str(dst), str(maps_file), str(res_file),
            '1' if verify_read_back else '0',
        ]
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f'scenario uplift worker failed for {src.name} '
                f'(exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}'
            )
        payload = json.loads(res_file.read_text(encoding='utf-8'))
        return ScenarioUpliftResult(
            name=payload['name'],
            scenario_version=payload['scenario_version'],
            units_checked=payload['units_checked'],
            triggers_checked=payload['triggers_checked'],
            tiles_checked=payload['tiles_checked'],
            remapped_by_category=payload['remapped_by_category'],
            remapped_by_space=payload['remapped_by_space'],
            dropped_refs=payload['dropped_refs'],
            examples=payload['examples'],
            read_back_ok=payload['read_back_ok'],
        )


def uplift_scenario_file(
    source_path: Path | str,
    dest_path: Path | str,
    maps: ScenarioMaps,
    *,
    verify_read_back: bool = True,
) -> ScenarioUpliftResult:
    """Uplift one ``.aoe2scenario`` file and verify it reads back cleanly."""
    global _LOADED_ASP_VERSION
    src = Path(source_path)
    dst = Path(dest_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    ver = _peek_scenario_version(src)
    if _LOADED_ASP_VERSION is not None and ver is not None and ver != _LOADED_ASP_VERSION:
        return _uplift_scenario_in_subprocess(
            src, dst, maps, verify_read_back=verify_read_back,
        )

    AoE2DEScenario, UnsupportedAttributeError, store = _import_asp()
    scen = None
    try:
        scen = AoE2DEScenario.from_file(str(src))
        if _LOADED_ASP_VERSION is None:
            _LOADED_ASP_VERSION = str(getattr(scen, 'scenario_version', '') or ver or '')
        result = _apply_to_loaded_scenario(
            scen, src.name, maps, UnsupportedAttributeError,
        )
        scen.write_to_file(str(dst))
    finally:
        _clear_asp_scenario(store, scen)
        del scen

    if verify_read_back:
        recheck = None
        try:
            recheck = AoE2DEScenario.from_file(str(dst))
            result.read_back_ok = (
                len(recheck.unit_manager.get_all_units()) == result.units_checked
                and len(recheck.trigger_manager.triggers) == result.triggers_checked
            )
        finally:
            _clear_asp_scenario(store, recheck)
            del recheck
    return result


def uplift_campaign_file(
    source_path: Path | str,
    dest_path: Path | str,
    maps: ScenarioMaps,
    *,
    verify_read_back: bool = True,
) -> CampaignUpliftResult:
    """Unpack a ``.aoe2campaign``, uplift every embedded scenario, and repack."""
    src = Path(source_path)
    dst = Path(dest_path)
    cf = campaign.CampaignFile.from_file(src)
    results: list[ScenarioUpliftResult] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for idx, item in enumerate(cf.scenarios):
            safe_name = Path(item.filename).name or f'scenario_{idx}.aoe2scenario'
            in_path = tmp_dir / f'in_{idx}_{safe_name}'
            out_path = tmp_dir / f'out_{idx}_{safe_name}'
            in_path.write_bytes(item.data)
            res = uplift_scenario_file(
                in_path, out_path, maps, verify_read_back=verify_read_back,
            )
            res.name = item.filename
            item.data = out_path.read_bytes()
            results.append(res)

    cf.save(dst)

    read_back_ok = False
    if verify_read_back:
        reparsed = campaign.CampaignFile.from_file(dst)
        read_back_ok = (
            reparsed.version == cf.version
            and len(reparsed.scenarios) == len(cf.scenarios)
            and all(item.read_back_ok for item in results)
        )

    return CampaignUpliftResult(
        name=src.name,
        version=cf.version,
        scenarios=results,
        read_back_ok=read_back_ok,
    )


def audit_ai_scripts(mod_root: Path, maps: ScenarioMaps) -> list[dict[str, Any]]:
    """Advisory scan of ``.per`` AI scripts for ``defconst`` values matching moved IDs.

    AI ``defconst`` statements share one integer namespace across goals, timers,
    unit IDs, and tech IDs, so they are reported for review rather than
    blindly rewritten.
    """
    moved_units = maps.moved_ids('unit')
    moved_techs = maps.moved_ids('tech')
    findings: list[dict[str, Any]] = []
    for path in sorted(mod_root.rglob('*.per')):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        unit_hits: list[dict[str, Any]] = []
        tech_hits: list[dict[str, Any]] = []
        for const_name, raw_val in _PER_DEFCONST_RE.findall(text):
            val = int(raw_val)
            lower = const_name.lower()
            # Skip obvious AI goal/timer/point variables to reduce noise.
            if lower.startswith(('gl-', 'sn-', 't-', 'timer-', 'goal-')):
                continue
            if val in moved_units:
                unit_hits.append({
                    'const': const_name, 'value': val, 'moved_to': moved_units[val],
                })
            if val in moved_techs:
                tech_hits.append({
                    'const': const_name, 'value': val, 'moved_to': moved_techs[val],
                })
        if unit_hits or tech_hits:
            findings.append({
                'file': str(path.relative_to(mod_root)).replace('\\', '/'),
                'unit_id_matches': len(unit_hits),
                'tech_id_matches': len(tech_hits),
                'unit_examples': unit_hits[:10],
                'tech_examples': tech_hits[:10],
            })
    return findings


def _update_mod_info(src_info: Path, dst_info: Path, *,
                     mod_title: str | None = None,
                     mod_version: str | None = None,
                     mod_author: str | None = None,
                     mod_description: str | None = None) -> None:
    if src_info.is_file():
        try:
            document = json.loads(src_info.read_text(encoding='utf-8-sig'))
        except Exception:
            document = {}
    else:
        document = {}
    base_title = mod_title or str(document.get('Title') or dst_info.parent.name).strip()
    if mod_version:
        document['Title'] = f'{base_title} {mod_version}'
    elif mod_title:
        document['Title'] = mod_title
    elif 'Title' not in document:
        document['Title'] = f'{base_title} (uplifted)'
    if mod_author:
        document['Author'] = mod_author
    if mod_description:
        document['Description'] = mod_description
    dst_info.write_text(
        json.dumps(document, indent=2, sort_keys=True) + '\n',
        encoding='utf-8',
    )


def uplift_path(
    source: Path | str,
    output: Path | str,
    maps: ScenarioMaps,
    *,
    force: bool = False,
    mod_title: str | None = None,
    mod_version: str | None = None,
    mod_author: str | None = None,
    mod_description: str | None = None,
    report_out: Path | str | None = None,
    verify_read_back: bool = True,
) -> ModScenarioUpliftReport:
    """Uplift a ``.aoe2scenario``, ``.aoe2campaign``, or entire scenario/campaign mod folder."""
    src = Path(source)
    out = Path(output)
    report = ModScenarioUpliftReport(
        source=str(src),
        output=str(out),
        report_source=maps.source_report,
    )

    if src.is_file():
        suffix = src.suffix.lower()
        target_file = out / src.name if out.is_dir() else out
        if target_file.exists() and not force:
            raise FileExistsError(
                f'output already exists: {target_file} (pass --force to overwrite)'
            )
        if suffix == '.aoe2campaign':
            report.campaigns.append(
                uplift_campaign_file(
                    src, target_file, maps, verify_read_back=verify_read_back,
                )
            )
        elif suffix == '.aoe2scenario':
            report.scenarios.append(
                uplift_scenario_file(
                    src, target_file, maps, verify_read_back=verify_read_back,
                )
            )
        else:
            raise ValueError(
                f'unsupported scenario/campaign file extension {src.suffix!r}'
            )
    elif src.is_dir():
        if out.exists() and any(out.iterdir()):
            if not force:
                raise FileExistsError(
                    f'output directory is not empty: {out} (pass --force to replace)'
                )
            shutil.rmtree(out)
        out.mkdir(parents=True, exist_ok=True)
        for path in sorted(src.rglob('*')):
            if not path.is_file():
                continue
            rel = path.relative_to(src)
            dst = out / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            suffix = path.suffix.lower()
            if suffix == '.aoe2campaign':
                res = uplift_campaign_file(
                    path, dst, maps, verify_read_back=verify_read_back,
                )
                res.name = str(rel).replace('\\', '/')
                report.campaigns.append(res)
            elif suffix == '.aoe2scenario':
                res = uplift_scenario_file(
                    path, dst, maps, verify_read_back=verify_read_back,
                )
                res.name = str(rel).replace('\\', '/')
                report.scenarios.append(res)
            elif rel == Path('info.json'):
                _update_mod_info(
                    path, dst,
                    mod_title=mod_title,
                    mod_version=mod_version,
                    mod_author=mod_author,
                    mod_description=mod_description,
                )
                report.copied_files += 1
            else:
                shutil.copy2(path, dst)
                report.copied_files += 1
        report.ai_scripts_audit = audit_ai_scripts(src, maps)
    else:
        raise FileNotFoundError(f'source does not exist: {src}')

    # Write machine-readable report beside the output (never inside the mod).
    if report_out is not None:
        report_path = Path(report_out)
        if report_path.suffix.lower() != '.json':
            report_path = report_path / 'scenario-uplift-report.json'
    else:
        report_dir = reports.reports_dir(out if out.is_dir() else out.parent)
        report_path = report_dir / 'scenario-uplift-report.json'
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report.to_dict(), indent=2, sort_keys=True) + '\n',
        encoding='utf-8',
    )
    return report


def uplift_embedded_in_dir(
    mod_dir: Path | str,
    maps: ScenarioMaps,
    *,
    verify_read_back: bool = True,
) -> ModScenarioUpliftReport | None:
    """Uplift any ``.aoe2scenario`` / ``.aoe2campaign`` already carried into ``mod_dir``.

    Used by ``aoe2-uplift apply`` so a data mod that bundles scenarios or
    campaigns has them rewritten in-place with the exact same ID maps. Returns
    ``None`` when ``mod_dir`` contains no scenario or campaign files.
    """
    root = Path(mod_dir)
    found = [
        p for p in sorted(root.rglob('*'))
        if p.is_file() and p.suffix.lower() in ('.aoe2scenario', '.aoe2campaign')
    ]
    if not found:
        return None
    report = ModScenarioUpliftReport(
        source=str(root),
        output=str(root),
        report_source=maps.source_report,
    )
    for path in found:
        rel = str(path.relative_to(root)).replace('\\', '/')
        tmp = path.with_suffix(path.suffix + '.uplift_tmp')
        try:
            if path.suffix.lower() == '.aoe2campaign':
                res = uplift_campaign_file(
                    path, tmp, maps, verify_read_back=verify_read_back,
                )
                res.name = rel
                report.campaigns.append(res)
            else:
                res = uplift_scenario_file(
                    path, tmp, maps, verify_read_back=verify_read_back,
                )
                res.name = rel
                report.scenarios.append(res)
            tmp.replace(path)
        finally:
            if tmp.exists():
                tmp.unlink()
    report.ai_scripts_audit = audit_ai_scripts(root, maps)
    return report


def _worker_main(argv: list[str]) -> int:
    src_path, dst_path, maps_path, res_path, verify_flag = argv
    raw_maps = json.loads(Path(maps_path).read_text(encoding='utf-8'))
    maps = ScenarioMaps(
        spaces={
            name: {int(k): int(v) for k, v in mapping.items()}
            for name, mapping in raw_maps['spaces'].items()
        },
        dropped={
            name: frozenset(int(x) for x in ids)
            for name, ids in raw_maps['dropped'].items()
        },
        source_report=raw_maps.get('source_report'),
    )
    res = uplift_scenario_file(
        src_path, dst_path, maps, verify_read_back=(verify_flag == '1'),
    )
    Path(res_path).write_text(json.dumps({
        'name': res.name,
        'scenario_version': res.scenario_version,
        'units_checked': res.units_checked,
        'triggers_checked': res.triggers_checked,
        'tiles_checked': res.tiles_checked,
        'remapped_by_category': res.remapped_by_category,
        'remapped_by_space': res.remapped_by_space,
        'dropped_refs': res.dropped_refs,
        'examples': res.examples,
        'read_back_ok': res.read_back_ok,
    }), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(_worker_main(sys.argv[1:]))
