"""Repack multi-part AoE2:DE graphics/UI mods onto the current game's GUI format.

Legacy AoE2:DE graphics mods (especially total conversions split across
standard-definition and UHD `_x2` parts) bundle stale full `widgetui/materials.json`
files alongside hundreds of megabytes of sprites, sounds and textures. When DE
patches its UI atlases, those stale copies break the interface; under the
Winter 2026+ `moddedmaterials.json` pipeline, the graphics packs themselves
are rebuilt so no part ships a stale `materials.json`.

This module reads pristine source mod folders (never modifying them), strips
stale UI JSON and junk files, deduplicates identical assets across parts,
routes stray `_x2` sprites from SD packs into the UHD pack, applies optional
DAT-verified sprite filename fixes, builds a clean GUI layer via `widgetui`
(`moddedmaterials.json` or legacy `materials.json`), and deterministically
partitions outputs into size-bounded mod folders ready for local install or
Workshop upload.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from aoe2_uplift import widgetui
from aoe2_uplift.dataset import Dataset

#: Default per-part size ceiling (1,200 MB, comfortably under DE Workshop caps).
DEFAULT_MAX_PART_BYTES = 1_200_000_000

#: OS / editor junk filenames excluded when `cleanup=True`.
JUNK_FILENAMES = frozenset({'desktop.ini', 'thumbs.db', '.ds_store'})

#: Folder names excluded when `cleanup=True` (matched case-insensitively).
JUNK_DIR_NAMES = frozenset({'backup'})

#: Root-level files that belong to each mod's own packaging, never carried raw.
ROOT_METADATA = frozenset({'info.json', 'thumbnail.png'})

#: Legacy/generated `widgetui/*.json` files rebuilt by `widgetui.build_ui_layer`.
REBUILT_WIDGETUI_JSON = frozenset(
    name.lower() for name in widgetui.UI_FILES + (widgetui.MODDED_MATERIALS_FILE,)
)

#: Relative directory where DE sprite sheets live.
GRAPHICS_SUBDIR = Path('resources') / '_common' / 'drs' / 'graphics'

#: Matches `<base>_x1` or `<base>_x2` sprite stems.
RES_SUFFIX_RE = re.compile(r'^(?P<base>.+?)(?P<suffix>_x[12])$', re.IGNORECASE)


def _fold_stem(name: str) -> str:
    """Fold case, underscores and hyphens for unambiguous typo matching."""
    return name.lower().replace('_', '').replace('-', '')


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _is_junk(relative: Path) -> bool:
    if relative.name.lower() in JUNK_FILENAMES:
        return True
    return any(part.lower() in JUNK_DIR_NAMES for part in relative.parts[:-1])


def _is_rebuilt_widgetui(relative: Path) -> bool:
    return (len(relative.parts) == 2
            and relative.parts[0].lower() == 'widgetui'
            and relative.parts[1].lower() in REBUILT_WIDGETUI_JSON)


def _is_sprite(relative: Path) -> bool:
    parts = tuple(part.lower() for part in relative.parts)
    return len(parts) == 5 and parts[:4] == ('resources', '_common', 'drs', 'graphics')


def _is_x2_sprite(relative: Path) -> bool:
    if not _is_sprite(relative):
        return False
    return relative.stem.lower().endswith('_x2')


def dat_graphic_stems(dat_or_path) -> set[str]:
    """Return all base sprite stems (without `_x1`/`_x2`) declared by a DAT."""
    dat = (Dataset.load(dat_or_path).dat
           if isinstance(dat_or_path, (str, Path)) else dat_or_path)
    stems: set[str] = set()
    for graphic in getattr(dat, 'graphics', ()):
        if graphic is None:
            continue
        file_name = getattr(graphic, 'file_name', None)
        if not isinstance(file_name, str) or not file_name:
            continue
        stem = Path(file_name).stem
        match = RES_SUFFIX_RE.match(stem)
        stems.add(match.group('base') if match else stem)
    return stems


@dataclass
class AssetEntry:
    """One logical file scheduled for placement into a repacked mod part."""

    relative: Path
    source: Path
    size: int
    origin_mod: str


@dataclass
class PartSummary:
    tier: str
    part_index: int
    part_count: int
    folder: str
    title: str
    files: int
    bytes: int
    has_widgetui: bool


@dataclass
class RepackReport:
    out_dir: str
    materials_mode: str
    max_part_bytes: int
    sd_sources: list[str] = field(default_factory=list)
    uhd_sources: list[str] = field(default_factory=list)
    ui_extra_sources: list[str] = field(default_factory=list)
    parts: list[PartSummary] = field(default_factory=list)
    stripped_junk: list[dict] = field(default_factory=list)
    deduplicated: list[dict] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)
    moved_to_uhd: list[dict] = field(default_factory=list)
    sprites_renamed: list[dict] = field(default_factory=list)
    ui_written: list[str] = field(default_factory=list)
    ui_notes: list[str] = field(default_factory=list)
    ui_problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.conflicts and not self.ui_problems

    def to_json(self) -> dict:
        return {
            'out_dir': self.out_dir,
            'materials_mode': self.materials_mode,
            'max_part_bytes': self.max_part_bytes,
            'sd_sources': self.sd_sources,
            'uhd_sources': self.uhd_sources,
            'ui_extra_sources': self.ui_extra_sources,
            'parts': [vars(part) for part in self.parts],
            'counts': {
                'parts': len(self.parts),
                'total_files': sum(part.files for part in self.parts),
                'total_bytes': sum(part.bytes for part in self.parts),
                'stripped_junk': len(self.stripped_junk),
                'deduplicated': len(self.deduplicated),
                'conflicts': len(self.conflicts),
                'moved_to_uhd': len(self.moved_to_uhd),
                'sprites_renamed': len(self.sprites_renamed),
            },
            'stripped_junk': self.stripped_junk,
            'deduplicated': self.deduplicated,
            'conflicts': self.conflicts,
            'moved_to_uhd': self.moved_to_uhd,
            'sprites_renamed': self.sprites_renamed,
            'ui': {
                'written': self.ui_written,
                'notes': self.ui_notes,
                'problems': self.ui_problems,
            },
        }

    def summary(self) -> str:
        lines = [
            f'output root   : {self.out_dir}',
            f'materials mode: {self.materials_mode}',
            f'parts written : {len(self.parts)}',
        ]
        for part in self.parts:
            tag = ' [UI]' if part.has_widgetui else ''
            lines.append(
                f'  {part.folder:<44} {part.files:>5} files  '
                f'{part.bytes / 1e6:>7.2f} MB{tag}')
        if self.stripped_junk:
            lines.append(f'stripped junk : {len(self.stripped_junk)}')
        if self.deduplicated:
            lines.append(f'deduplicated  : {len(self.deduplicated)}')
        if self.moved_to_uhd:
            lines.append(f'moved to UHD  : {len(self.moved_to_uhd)}')
        if self.sprites_renamed:
            lines.append(f'DAT renames   : {len(self.sprites_renamed)}')
        for conflict in self.conflicts[:6]:
            lines.append(f'  CONFLICT {conflict["relative"]}: '
                         f'{conflict["first"]} vs {conflict["second"]}')
        for problem in self.ui_problems[:6]:
            lines.append(f'  UI PROBLEM {problem}')
        return '\n'.join(lines)


def _collect_tier(sources: Sequence[Path], *, cleanup: bool,
                  report: RepackReport) -> dict[str, AssetEntry]:
    """Scan a tier's source folders into a deduplicated relative-path map."""
    collected: dict[str, AssetEntry] = {}
    for folder in sources:
        folder = Path(folder)
        for path in sorted(folder.rglob('*')):
            if not path.is_file():
                continue
            relative = path.relative_to(folder)
            if len(relative.parts) == 1 and relative.name.lower() in ROOT_METADATA:
                continue
            if _is_rebuilt_widgetui(relative):
                continue
            if cleanup and _is_junk(relative):
                report.stripped_junk.append({
                    'mod': folder.name,
                    'relative': relative.as_posix(),
                })
                continue
            key = relative.as_posix().lower()
            size = path.stat().st_size
            existing = collected.get(key)
            if existing is not None:
                if existing.size == size and _sha256(existing.source) == _sha256(path):
                    report.deduplicated.append({
                        'relative': relative.as_posix(),
                        'kept': existing.origin_mod,
                        'dropped': folder.name,
                        'bytes': size,
                    })
                else:
                    report.conflicts.append({
                        'relative': relative.as_posix(),
                        'first': existing.origin_mod,
                        'second': folder.name,
                        'first_bytes': existing.size,
                        'second_bytes': size,
                    })
                continue
            collected[key] = AssetEntry(
                relative=relative,
                source=path,
                size=size,
                origin_mod=folder.name,
            )
    return collected


def _apply_dat_sprite_renames(tier: dict[str, AssetEntry],
                              dat_stems: set[str],
                              tier_name: str,
                              report: RepackReport) -> None:
    """Fix unambiguous sprite filename typos proven against DAT `Graphic.file_name`.

    A sprite whose base stem (before `_x1`/`_x2`) is absent from the DAT is
    renamed only if folding case, underscores and hyphens matches **one**
    exact DAT stem and the destination relative path is not already occupied.
    """
    if not dat_stems:
        return
    exact_lower = {stem.lower() for stem in dat_stems}
    by_folded: dict[str, list[str]] = {}
    for stem in sorted(dat_stems):
        by_folded.setdefault(_fold_stem(stem), []).append(stem)

    updates: list[tuple[str, str, AssetEntry]] = []
    for key, entry in sorted(tier.items()):
        if not _is_sprite(entry.relative):
            continue
        match = RES_SUFFIX_RE.match(entry.relative.stem)
        if not match:
            continue
        base, suffix = match.group('base'), match.group('suffix')
        if base.lower() in exact_lower:
            continue
        candidates = by_folded.get(_fold_stem(base), [])
        if len(candidates) != 1:
            continue
        target_name = f'{candidates[0].lower()}{suffix.lower()}{entry.relative.suffix.lower()}'
        new_relative = entry.relative.with_name(target_name)
        new_key = new_relative.as_posix().lower()
        if new_key in tier:
            continue
        updates.append((key, new_key, AssetEntry(
            relative=new_relative,
            source=entry.source,
            size=entry.size,
            origin_mod=entry.origin_mod,
        )))
        report.sprites_renamed.append({
            'tier': tier_name,
            'was': entry.relative.as_posix(),
            'now': new_relative.as_posix(),
            'matched_dat_stem': candidates[0],
            'origin_mod': entry.origin_mod,
        })
    for old_key, new_key, renamed in updates:
        tier.pop(old_key, None)
        tier[new_key] = renamed


def _partition_entries(entries: Sequence[AssetEntry], *,
                       reserved_first_bytes: int,
                       max_part_bytes: int) -> list[list[AssetEntry]]:
    """Deterministically pack `entries` into size-bounded buckets.

    Part 1 already accounts for `reserved_first_bytes` (UI + non-sprite payload).
    When `max_part_bytes <= 0`, everything stays in Part 1.
    """
    ordered = sorted(entries, key=lambda item: item.relative.as_posix().lower())
    if max_part_bytes <= 0:
        return [ordered]
    buckets: list[list[AssetEntry]] = [[]]
    used = reserved_first_bytes
    for item in ordered:
        if (buckets[-1] or len(buckets) == 1 and used > 0) \
                and used + item.size > max_part_bytes:
            buckets.append([])
            used = 0
        buckets[-1].append(item)
        used += item.size
    return buckets


def _materialize(source: Path, destination: Path, *, hardlink: bool) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if hardlink:
        try:
            os.link(source, destination)
            return
        except OSError:
            pass
    shutil.copy2(source, destination)


def _write_info_json(mod_dir: Path, *, title: str, version: str | None,
                     author: str, description: str) -> None:
    full_title = ' '.join(part for part in (title, version) if part)
    payload = {
        'Author': author,
        'CacheStatus': 0,
        'Description': description,
        'Title': full_title,
    }
    path = mod_dir / 'info.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')


def _part_folder_name(prefix: str, index: int, total: int) -> str:
    return prefix if total == 1 else f'{prefix}-part-{index}-of-{total}'


def _part_title(base_title: str, index: int, total: int) -> str:
    return base_title if total == 1 else f'{base_title} - Part {index} of {total}'


def repack(
    target_data_dir: Path | str,
    sd_sources: Sequence[Path | str],
    out_dir: Path | str,
    *,
    uhd_sources: Sequence[Path | str] = (),
    ui_extra_sources: Sequence[Path | str] = (),
    dat_stems: set[str] | None = None,
    dat_path: Path | str | None = None,
    materials_mode: str = 'modded',
    max_part_bytes: int = DEFAULT_MAX_PART_BYTES,
    cleanup: bool = True,
    hardlink: bool = False,
    force: bool = False,
    sd_prefix: str = 'raw-graphics-uplifted',
    uhd_prefix: str = 'raw-enhanced-graphics-uplifted',
    sd_title: str = 'Rome at War Graphics',
    uhd_title: str = 'Rome at War Enhanced Graphics',
    author: str = 'aoe2-uplift',
    version: str | None = None,
    sd_description: str | None = None,
    uhd_description: str | None = None,
    report_path: Path | str | None = None,
) -> RepackReport:
    """Repack multi-part SD + UHD graphics mods into clean, size-bounded parts."""
    if materials_mode not in widgetui.MATERIALS_MODES:
        raise ValueError(
            f'materials_mode must be one of {widgetui.MATERIALS_MODES}, '
            f'got {materials_mode!r}')

    sd_paths = [Path(p) for p in sd_sources]
    uhd_paths = [Path(p) for p in uhd_sources]
    ui_extras = [Path(p) for p in ui_extra_sources]

    for label, paths in (('sd', sd_paths), ('uhd', uhd_paths),
                         ('ui_extra', ui_extras)):
        for folder in paths:
            if not folder.is_dir():
                raise FileNotFoundError(
                    f'{label} source folder does not exist: {folder}')
    if not sd_paths and not uhd_paths:
        raise ValueError('at least one SD or UHD graphics source is required')

    out_root = Path(out_dir)
    if out_root.exists() and any(out_root.iterdir()):
        if not force:
            raise FileExistsError(
                f'output directory {out_root} is not empty; pass force=True '
                f'to replace it')
        shutil.rmtree(out_root)
    out_root.mkdir(parents=True, exist_ok=True)

    report = RepackReport(
        out_dir=str(out_root),
        materials_mode=materials_mode,
        max_part_bytes=max_part_bytes,
        sd_sources=[str(p) for p in sd_paths],
        uhd_sources=[str(p) for p in uhd_paths],
        ui_extra_sources=[str(p) for p in ui_extras],
    )

    sd_tier = _collect_tier(sd_paths, cleanup=cleanup, report=report)
    uhd_tier = _collect_tier(uhd_paths, cleanup=cleanup, report=report)

    # Route stray `_x2` sprites found in SD packs into the UHD pack when UHD
    # packs are being repacked (or `cleanup=True` with UHD present).
    if cleanup and uhd_paths:
        for key in list(sd_tier):
            entry = sd_tier[key]
            if not _is_x2_sprite(entry.relative):
                continue
            sd_tier.pop(key)
            existing = uhd_tier.get(key)
            if existing is not None:
                if existing.size == entry.size \
                        and _sha256(existing.source) == _sha256(entry.source):
                    report.deduplicated.append({
                        'relative': entry.relative.as_posix(),
                        'kept': existing.origin_mod,
                        'dropped': entry.origin_mod,
                        'bytes': entry.size,
                    })
                else:
                    report.conflicts.append({
                        'relative': entry.relative.as_posix(),
                        'first': existing.origin_mod,
                        'second': entry.origin_mod,
                        'first_bytes': existing.size,
                        'second_bytes': entry.size,
                    })
                continue
            uhd_tier[key] = entry
            report.moved_to_uhd.append({
                'relative': entry.relative.as_posix(),
                'from_mod': entry.origin_mod,
                'bytes': entry.size,
            })

    # Apply DAT-verified sprite filename typo repairs (e.g. missing underscore).
    if cleanup and (dat_stems is not None or dat_path is not None):
        stems = dat_stems if dat_stems is not None else dat_graphic_stems(dat_path)
        _apply_dat_sprite_renames(sd_tier, stems, 'sd', report)
        _apply_dat_sprite_renames(uhd_tier, stems, 'uhd', report)

    # Build the clean UI layer in a staging area first so we know its exact
    # byte footprint before partitioning SD Part 1 vs Part 2..N.
    ui_stage = out_root / '_ui_stage'
    staged_ui_files: dict[str, Path] = {}
    staged_ui_bytes = 0
    if sd_paths or ui_extras:
        ui_overlays = ui_extras + sd_paths
        ui_result = widgetui.build_ui_layer(
            Path(target_data_dir), ui_stage, ui_overlays,
            materials_mode=materials_mode)
        report.ui_written = list(ui_result.written)
        report.ui_notes = list(ui_result.notes)
        report.ui_problems = list(ui_result.problems)
        if ui_stage.is_dir():
            for path in sorted(ui_stage.rglob('*')):
                if path.is_file():
                    rel = path.relative_to(ui_stage).as_posix().lower()
                    staged_ui_files[rel] = path
                    staged_ui_bytes += path.stat().st_size

    # Separate SD fixed assets (audio, wpfg, widgetui textures not already in
    # ui_stage) from SD sprites so Part 1 always holds the complete UI/audio
    # layer plus as many SD sprites as fit under `max_part_bytes`.
    if sd_paths or staged_ui_files:
        sd_fixed: list[AssetEntry] = []
        sd_sprites: list[AssetEntry] = []
        for key, entry in sorted(sd_tier.items()):
            if key in staged_ui_files:
                continue  # already emitted by build_ui_layer (e.g. shipped textures)
            if _is_sprite(entry.relative):
                sd_sprites.append(entry)
            else:
                sd_fixed.append(entry)

        reserved_sd_part1 = staged_ui_bytes + sum(item.size for item in sd_fixed)
        sd_buckets = _partition_entries(
            sd_sprites,
            reserved_first_bytes=reserved_sd_part1,
            max_part_bytes=max_part_bytes)
        sd_total = len(sd_buckets)

        for index, sprite_bucket in enumerate(sd_buckets, start=1):
            folder_name = _part_folder_name(sd_prefix, index, sd_total)
            part_dir = out_root / folder_name
            part_dir.mkdir(parents=True, exist_ok=True)
            part_files = 0
            part_bytes = 0
            has_ui = index == 1 and bool(staged_ui_files)
            if index == 1:
                for staged in sorted(staged_ui_files.values()):
                    rel = staged.relative_to(ui_stage)
                    dest = part_dir / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(staged), str(dest))
                    part_files += 1
                    part_bytes += dest.stat().st_size
                for entry in sd_fixed:
                    dest = part_dir / entry.relative
                    _materialize(entry.source, dest, hardlink=hardlink)
                    part_files += 1
                    part_bytes += entry.size
            for entry in sprite_bucket:
                dest = part_dir / entry.relative
                _materialize(entry.source, dest, hardlink=hardlink)
                part_files += 1
                part_bytes += entry.size
            title = _part_title(sd_title, index, sd_total)
            desc = sd_description or (
                f'{title} repacked by aoe2-uplift '
                f'({"additive moddedmaterials.json" if materials_mode == "modded" else "merged materials.json"}).'
            )
            _write_info_json(part_dir, title=title, version=version,
                             author=author, description=desc)
            part_files += 1
            part_bytes += (part_dir / 'info.json').stat().st_size
            report.parts.append(PartSummary(
                tier='sd',
                part_index=index,
                part_count=sd_total,
                folder=folder_name,
                title=' '.join(part for part in (title, version) if part),
                files=part_files,
                bytes=part_bytes,
                has_widgetui=has_ui,
            ))

    if ui_stage.exists():
        shutil.rmtree(ui_stage)

    # Partition UHD `_x2` sprites into size-bounded pure-sprite parts.
    if uhd_tier:
        uhd_buckets = _partition_entries(
            list(uhd_tier.values()),
            reserved_first_bytes=0,
            max_part_bytes=max_part_bytes)
        uhd_total = len(uhd_buckets)
        for index, sprite_bucket in enumerate(uhd_buckets, start=1):
            folder_name = _part_folder_name(uhd_prefix, index, uhd_total)
            part_dir = out_root / folder_name
            part_dir.mkdir(parents=True, exist_ok=True)
            part_files = 0
            part_bytes = 0
            for entry in sprite_bucket:
                dest = part_dir / entry.relative
                _materialize(entry.source, dest, hardlink=hardlink)
                part_files += 1
                part_bytes += entry.size
            title = _part_title(uhd_title, index, uhd_total)
            desc = uhd_description or (
                f'{title} repacked by aoe2-uplift (UHD _x2 sprites; '
                f'requires regular graphics).'
            )
            _write_info_json(part_dir, title=title, version=version,
                             author=author, description=desc)
            part_files += 1
            part_bytes += (part_dir / 'info.json').stat().st_size
            report.parts.append(PartSummary(
                tier='uhd',
                part_index=index,
                part_count=uhd_total,
                folder=folder_name,
                title=' '.join(part for part in (title, version) if part),
                files=part_files,
                bytes=part_bytes,
                has_widgetui=False,
            ))

    # Write machine-readable report beside the output root (never inside a mod).
    out_report = (Path(report_path) if report_path
                  else out_root.with_name(out_root.name + '.repack-report.json'))
    out_report.parent.mkdir(parents=True, exist_ok=True)
    out_report.write_text(
        json.dumps(report.to_json(), indent=2) + '\n', encoding='utf-8')
    return report
