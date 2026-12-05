"""Read-only triage of several candidate mods: one JSON report, one table.

What it is for: choosing the next test case for the uplift. Every number here
is a *measurement* of a candidate as it ships, taken with the same stages the
uplift runs - `describe` (`dataset.layout`), `lineage` (`lineage.compute`),
`audit` (`refs.audit`) and `verify` (`verify.verify_dat`) - but with no plan,
no output and no writes into the candidate.

Three rules shape the design:

* **Read only.** A candidate is opened for reading and never written to. The
  cache and the report are the only outputs, and `Cache` refuses to write
  inside any candidate it is told to protect.
* **The parse is cached.** Parsing a DAT dominates every stage (a total
  conversion takes minutes), so the measurements that need the parsed model are
  computed once per file and cached under a fingerprint of the file's contents.
  A second run over the same mods does no parsing at all. What is cached is the
  *facts* - layout, per-space identity keys, verify and audit aggregates - and
  not the parsed object graph: the keys are everything `lineage` and the
  agreement tests need, while a pickle of the model would be large enough to
  dominate the cache it is meant to save.
* **Generic.** No mod is known by name here. A candidate is a folder, a
  reference is a folder holding a DAT, and the "value as a test case" comes
  from which of the tool's own code paths the measurements show a candidate
  would exercise - nothing else.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from aoe2_uplift import (effect_commands, identity, jsondata, lineage, paths,
                         refs, resources, scenario, spaces, verify)
from aoe2_uplift.dataset import SIDE_DATA_FILES, Dataset, locate_data_dir

#: Bump when the shape of a cached payload changes, so a stale cache cannot be
#: mistaken for a measurement of the current code.
FACTS_VERSION = 1

#: The file a data set is built around.
DAT_NAME = 'empires2_x2_p1.dat'

#: File kinds a candidate may ship that are worth inventorying.
SCENARIO_SUFFIXES = ('.aoe2scenario', '.aoe2scenario1', '.aoe2campaign')
MAP_SUFFIXES = ('.rms', '.rms2')

#: Folders whose contents are user-visible text.
TEXT_FOLDERS = ('strings', 'history')

#: Where the installed game keeps its data set: the default `--target`, and the
#: reference a candidate is compared against when no base is given. Read only,
#: and overridable with `AOE2_GAME_DATA` when the game lives elsewhere.
GAME_DAT_DIR = paths.game_dat_dir()


def _now() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def file_fingerprint(path: Path) -> dict:
    """Identify a file by content, so a moved or edited file misses the cache."""
    stat = path.stat()
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return {
        'path': str(path),
        'size': stat.st_size,
        'mtime_ns': stat.st_mtime_ns,
        'sha256': digest.hexdigest(),
    }


def folder_fingerprint(root: Path) -> dict:
    """Identify a folder tree by the names, sizes and stamps of its files.

    Walking a mod folder is cheap; hashing every file in it is not, and the
    price of a wrong cache hit here is only a re-read of the JSON inventory.
    """
    digest = hashlib.sha256()
    files = 0
    total = 0
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        stat = path.stat()
        relative = str(path.relative_to(root)).replace('\\', '/')
        digest.update(f'{relative}|{stat.st_size}|{stat.st_mtime_ns}\n'.encode())
        files += 1
        total += stat.st_size
    return {
        'path': str(root),
        'files': files,
        'bytes': total,
        'tree_sha256': digest.hexdigest(),
    }


@dataclass
class Cache:
    """A facts cache, one JSON file per measured file, keyed by fingerprint."""

    directory: Path
    refresh: bool = False
    #: Candidate roots: nothing is ever written inside these.
    protected: tuple[Path, ...] = ()
    hits: int = 0
    misses: int = 0
    writes: int = 0
    _seen: dict[str, Path] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self.directory = Path(self.directory)
        self.protected = tuple(Path(item).resolve() for item in self.protected)
        self.guard(self.directory)

    def guard(self, target: Path) -> None:
        """Refuse a cache or report location inside a candidate."""
        resolved = Path(target).resolve()
        for root in self.protected:
            if resolved == root or root in resolved.parents:
                raise ValueError(
                    f'refusing to write {resolved}: it is inside the '
                    f'candidate {root}; triage never writes into a candidate')

    def _path(self, kind: str, fingerprint: str) -> Path:
        return self.directory / kind / f'{fingerprint}.json'

    def get(self, kind: str, fingerprint: str) -> dict | None:
        if self.refresh:
            self.misses += 1
            return None
        path = self._path(kind, fingerprint)
        if not path.is_file():  # pragma: no cover - defensive
            self.misses += 1
            return None
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.misses += 1
            return None
        if payload.get('facts_version') != FACTS_VERSION:
            self.misses += 1
            return None
        self.hits += 1
        self._seen[kind] = path
        return payload

    def put(self, kind: str, fingerprint: str, source: dict,
            facts: dict) -> None:
        self.writes += 1
        path = self._path(kind, fingerprint)
        self.guard(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            'facts_version': FACTS_VERSION,
            'measured_at': _now(),
            'source': source,
            'facts': facts,
        }
        path.write_text(json.dumps(document, indent=1, sort_keys=True),
                        encoding='utf-8')


def _jsonable(value: object) -> object:
    """Identity keys hold tuples of strings, ints and floats."""
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def data_dir_of(root: Path | str) -> Path:
    """The `dat` folder inside a candidate, DAT or not.

    `locate_data_dir` finds a data set by its DAT, which a candidate without a
    DAT cannot answer - and a graphics or UI mod is a legitimate test case for
    the GUI side, so the side-data files are the fallback evidence that this
    folder is the data folder.
    """
    root = Path(root).resolve()
    for candidate in (root / 'resources' / '_common' / 'dat', root):
        if (candidate / DAT_NAME).is_file() \
                or any((candidate / name).is_file() for name in SIDE_DATA_FILES):
            return candidate
    return locate_data_dir(root)


def _keys_of(dataset: Dataset) -> dict[str, list[list]]:
    keys: dict[str, list[list]] = {}
    for name in spaces.SPACES:
        entries = dataset.entries(name)
        keys[name] = [_jsonable(identity.key_for(name, entry))
                      for entry in entries]
    return keys


def _empty_slots(dataset: Dataset) -> dict[str, int]:
    counts = {}
    for name in spaces.SPACES:
        counts[name] = sum(1 for entry in dataset.entries(name)
                           if entry is None)
    return counts


def _effect_command_types(dataset: Dataset) -> dict:
    """Which effect command types the mod uses, and which carry no known roles.

    A command type absent from `effect_commands.COMMAND_REFS` has no declared
    ID parameters, so the remapper cannot rewrite whatever ids it holds. Seeing
    one in a candidate is exactly the evidence that the table needs extending.
    """
    seen: Counter = Counter()
    with_values = Counter()
    for effect in dataset.dat.effects:
        for command in getattr(effect, 'effect_commands', []):
            seen[command.type] += 1
            if command.type not in effect_commands.COMMAND_REFS:
                parameters = [getattr(command, name, 0)
                              for name in ('a', 'b', 'c')]
                if any(isinstance(value, int) and value > 0
                       for value in parameters):
                    with_values[command.type] += 1
    return {
        'commands': sum(seen.values()),
        'distinct_types': len(seen),
        'known_types': sorted(t for t in seen
                              if t in effect_commands.COMMAND_REFS),
        'undeclared_types': {str(t): c for t, c in sorted(with_values.items())},
    }


def _terrain_restrictions(dataset: Dataset) -> dict:
    shapes = Counter(len(entry.passable_buildable_dmg_multiplier)
                     for entry in dataset.dat.terrain_restrictions)
    return {
        'count': len(dataset.dat.terrain_restrictions),
        'shapes': {str(length): count for length, count in sorted(shapes.items())},
        'uniform': len(shapes) <= 1,
    }


def measure_dat(path: Path | str, cache: Cache, *,
                with_verify: bool = True, with_audit: bool = True,
                verify_examples: int = 3, audit_top: int = 12,
                progress=None) -> dict:
    """Every DAT-derived measurement for one data set, cached by content.

    Returns the facts dict (see `_dat_facts`), not a `Dataset`: nothing here
    hands out a parsed model, which is what keeps a caller from mutating a
    candidate in memory and writing it back.
    """
    data_dir = locate_data_dir(Path(path))
    dat_path = data_dir / DAT_NAME
    if not dat_path.is_file():
        raise FileNotFoundError(f'no {DAT_NAME} under {data_dir}')
    source = file_fingerprint(dat_path)
    kind = 'dat' + ('' if with_verify else '-noverify') \
        + ('' if with_audit else '-noaudit')
    cached = cache.get(kind, source['sha256'])
    if cached is not None:
        return cached['facts']
    if progress is not None:
        progress(f'parsing {dat_path} ({source["size"] / 1e6:.0f} MB)')
    dataset = Dataset.load(data_dir)
    facts = _dat_facts(dataset, source, with_verify=with_verify,
                       with_audit=with_audit,
                       verify_examples=verify_examples, audit_top=audit_top)
    cache.put(kind, source['sha256'], source, facts)
    return facts


def _dat_facts(dataset: Dataset, source: dict, *, with_verify: bool,
               with_audit: bool, verify_examples: int,
               audit_top: int) -> dict:
    dat = dataset.dat
    layout = dataset.layout()
    layout.pop('data_dir', None)
    facts: dict = {
        'data_dir': str(dataset.data_dir),
        'dat': source,
        'version': str(dat.version),
        'layout': layout,
        'spaces': spaces.space_lengths(dat),
        'civ_names': [civ.name for civ in dat.civs],
        'terrain_names': [(terrain.name or terrain.name_2)
                          for terrain in dat.terrain_block.terrains],
        'terrain_restrictions': _terrain_restrictions(dataset),
        'unit_headers': {
            'count': len(dat.unit_headers),
            'exists': sum(1 for header in dat.unit_headers if header.exists),
        },
        'empty_slots': _empty_slots(dataset),
        'effect_commands': _effect_command_types(dataset),
        # The identity keys, in array order: everything lineage and the
        # base-agreement tests need, and the reason a cached run is enough.
        'keys': _keys_of(dataset),
        'verify': None,
        'audit': None,
    }
    if with_verify:
        report = verify.verify_dat(dat, collect_examples=verify_examples)
        facts['verify'] = {
            'ok': report.ok,
            'refs_checked': report.refs_checked,
            'out_of_range': {f'{space}.{where}': count for (space, where), count
                             in report.out_of_range.most_common()},
            'out_of_range_total': sum(report.out_of_range.values()),
            'negative_sentinels': sum(report.negative_sentinels.values()),
            'self_index': {space: indices[:20]
                           for space, indices in report.self_index.items()},
            'examples': {f'{space}.{where}': values[:verify_examples]
                         for (space, where), values in report.examples.items()},
        }
    if with_audit:
        counts = refs.audit(dat)
        top = sorted(counts.items(), key=lambda item: -item[1])[:audit_top]
        facts['audit'] = {
            'fields': len(counts),
            'occurrences': sum(counts.values()),
            'top': [[f'{class_name}.{name}', count] for (class_name, name),
                    count in top],
        }
    return facts


def _json_health(path: Path) -> dict:
    """Repairs the tolerant reader had to make, or why the file could not read."""
    try:
        _, issues = jsondata.load_json(path)
    except Exception as error:  # noqa: BLE001 - any failure is the measurement
        return {'file': str(path), 'error': str(error), 'issues': []}
    return {'file': str(path), 'error': None, 'issues': issues}


def measure_mod(path: Path | str, cache: Cache, *,
                json_limit: int = 200, with_scenarios: bool = True,
                progress=None) -> dict:
    """Everything about a candidate that is not the DAT: what it ships.

    A candidate with no DAT at all is still measurable - a graphics or UI mod
    is a legitimate test case for the GUI side - so this never requires one.
    """
    root = Path(path).resolve()
    data_dir = data_dir_of(root)
    has_dat = (data_dir / DAT_NAME).is_file()
    mod_root = resources.mod_root_of(data_dir) or root
    source = folder_fingerprint(root)
    kind = f'mod-json{json_limit}' + ('' if with_scenarios else '-nomaps')
    cached = cache.get(kind, source['tree_sha256'])
    if cached is not None:
        return cached['facts']
    if progress is not None:
        progress(f'inventorying {root}')
    facts = _mod_facts(root, data_dir, has_dat, mod_root, source,
                       json_limit=json_limit, with_scenarios=with_scenarios)
    cache.put(kind, source['tree_sha256'], source, facts)
    return facts


def _mod_facts(root: Path, data_dir: Path, has_dat: bool, mod_root: Path,
               source: dict, *, json_limit: int,
               with_scenarios: bool) -> dict:
    facts: dict = {
        'root': str(root),
        'data_dir': str(data_dir),
        'has_dat': has_dat,
        'tree': source,
        'info': None,
        'side_data': {},
        'tech_tree': None,
        'widgetui': None,
        'payload': None,
        'maps': None,
        'json_health': [],
    }

    info_path = mod_root / 'info.json'
    if info_path.is_file():
        try:
            facts['info'] = json.loads(info_path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as error:
            facts['info'] = {'unreadable': str(error)}

    side_data: dict[str, dict] = {}
    health = []
    for name in SIDE_DATA_FILES:
        path = data_dir / name
        entry = {'present': path.is_file(),
                 'bytes': path.stat().st_size if path.is_file() else 0,
                 'issues': []}
        if path.is_file():
            measured = _json_health(path)
            entry['issues'] = measured['issues']
            if measured['error']:
                entry['error'] = measured['error']
            if measured['issues'] or measured['error']:
                health.append(measured)
        side_data[name] = entry
    per_civ = sorted((data_dir / 'CivTechTrees').glob('*.json')) \
        if (data_dir / 'CivTechTrees').is_dir() else []
    facts['side_data'] = side_data
    facts['tech_tree'] = {
        'kind': ('per_civ' if per_civ else
                 'monolithic' if side_data['civTechTrees.json']['present']
                 else 'none'),
        'per_civ_files': len(per_civ),
        'per_civ_names': [item.stem for item in per_civ],
        'present': [name for name, entry in side_data.items() if entry['present']],
        'missing': [name for name, entry in side_data.items()
                    if not entry['present']],
    }

    widgetui = mod_root / 'widgetui'
    if widgetui.is_dir():
        files = [path for path in sorted(widgetui.rglob('*')) if path.is_file()]
        by_folder: Counter = Counter()
        by_suffix: Counter = Counter()
        textures = 0
        texture_bytes = 0
        json_files = []
        for path in files:
            relative = path.relative_to(widgetui)
            by_folder[str(relative.parent).replace('\\', '/') or '.'] += 1
            by_suffix[path.suffix.lower()] += 1
            if 'textures' in relative.parts:
                textures += 1
                texture_bytes += path.stat().st_size
            if path.suffix.lower() == '.json':
                json_files.append(path)
        parsed = 0
        for path in json_files[:json_limit]:
            parsed += 1
            measured = _json_health(path)
            if measured['issues'] or measured['error']:
                health.append(measured)
        facts['widgetui'] = {
            'present': True,
            'files': len(files),
            'bytes': sum(path.stat().st_size for path in files),
            'textures': {'files': textures, 'bytes': texture_bytes},
            'json': [path.name for path in json_files],
            'json_parsed': parsed,
            'by_suffix': {suffix or '(none)': count
                          for suffix, count in sorted(by_suffix.items())},
            'by_folder': {folder: count
                          for folder, count in sorted(by_folder.items())},
        }

    text_files = []
    other_files = 0
    other_bytes = 0
    for path in sorted(mod_root.rglob('*')):
        if not path.is_file():
            continue
        relative = path.relative_to(mod_root)
        if relative.parts and relative.parts[0] in ('widgetui',):
            continue
        if 'resources' in relative.parts and '_common' in relative.parts \
                and 'dat' in relative.parts:
            continue
        other_files += 1
        other_bytes += path.stat().st_size
        if any(part in TEXT_FOLDERS for part in relative.parts):
            text_files.append(str(relative).replace('\\', '/'))
    facts['payload'] = {
        'mod_root': str(mod_root) if resources.mod_root_of(data_dir) else None,
        'text_files': text_files,
        'other_files': other_files,
        'other_bytes': other_bytes,
    }

    scenarios = []
    campaigns = []
    maps = []
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        relative = str(path.relative_to(root)).replace('\\', '/')
        if suffix in SCENARIO_SUFFIXES:
            (campaigns if suffix.startswith('.aoe2campaign') else scenarios).append(
                relative)
        elif suffix in MAP_SUFFIXES:
            maps.append(relative)
    facts['maps'] = {
        'scenarios': scenarios,
        'campaigns': campaigns,
        'random_map_scripts': maps,
        'terrain': {},
    }
    if with_scenarios:
        for relative in (scenarios + campaigns)[:16]:
            path = root / relative
            try:
                layers = scenario.layers_of(path)
            except Exception as error:  # noqa: BLE001 - report, do not fail
                facts['maps']['terrain'][relative] = {'error': str(error)}
                continue
            ids = sorted({terrain_id for _, _, layer in layers
                          for terrain_id, _ in layer.terrain_ids()})
            facts['maps']['terrain'][relative] = {
                'maps': len(layers),
                'terrain_ids': ids,
                'max_terrain_id': max(ids) if ids else None,
            }

    facts['json_health'] = health
    return facts


def agreement(candidate_keys: list, base_keys: list) -> dict:
    """Share of a base's sampled entries the candidate still contains."""
    if not base_keys:
        return {'agreement': 0.0, 'sampled': 0, 'found': 0}
    step = max(1, len(base_keys) // 400)
    sampled = [key for index, key in enumerate(base_keys)
               if index % step == 0 and key]
    present = {json.dumps(key, sort_keys=True) for key in candidate_keys if key}
    found = sum(1 for key in sampled
                if json.dumps(key, sort_keys=True) in present)
    return {'agreement': found / len(sampled) if sampled else 0.0,
            'sampled': len(sampled), 'found': found}


def _as_tuples(keys: list) -> list[tuple]:
    return [tuple(item if isinstance(item, (str, int, float, bool)) else
                  tuple(item) if isinstance(item, list) else str(item)
                  for item in key)
            for key in keys]


def _dat_view(facts: dict | None) -> dict | None:
    """The facts without the identity keys.

    The keys are what the cache exists to hold - tens of thousands per data
    set, and the only part of the measurement too large for a report that is
    meant to be read. Their counts stay, so the report still says what the
    cache is carrying.
    """
    if facts is None:
        return None
    view = {key: value for key, value in facts.items() if key != 'keys'}
    view['keys_cached'] = {space: len(keys)
                           for space, keys in facts.get('keys', {}).items()}
    return view


def lineage_counts(old_keys: list, new_keys: list, space: str) -> dict:
    """The lineage stage's own counts for one space, from cached keys."""
    result = lineage.compute_from_keys(space, _as_tuples(old_keys),
                                      _as_tuples(new_keys))
    deltas = Counter(new - old for old, new in result.mapping.items())
    return {
        'old_length': result.old_length,
        'new_length': result.new_length,
        'exact': len(result.matches),
        'inferred': len(result.inferred),
        'unmapped': len(result.old_only) - len(result.inferred),
        'old_only': len(result.old_only),
        'new_only': len(result.new_only),
        'has_keys': result.has_keys,
        'shifts': {str(delta): count for delta, count in
                   sorted(deltas.items(), key=lambda item: -item[1])[:6]},
    }


def _sequence_diff(candidate: list, reference: list) -> dict:
    """Which entries a reference has that the candidate lacks, and vice versa."""
    candidate_set = {json.dumps(item) for item in candidate}
    reference_set = {json.dumps(item) for item in reference}
    return {
        'count': len(candidate),
        'reference_count': len(reference),
        'missing_from_candidate': [item for item in reference
                                   if json.dumps(item) not in candidate_set][:24],
        'added_by_candidate': [item for item in candidate
                               if json.dumps(item) not in reference_set][:24],
        'same_order': candidate == reference,
    }


#: The tool's own code paths a candidate can exercise, with what each one tests.
#: These are ids, not mod knowledge: a trigger looks only at measurements.
ENGINE_PATHS: dict[str, str] = {
    'lineage/declared-base':
        'lineage against a base the caller declared, so placements are exact',
    'lineage/inferred-base':
        'lineage against the reference patch the candidate still contains',
    'lineage/self-base':
        'lineage with the mod as its own base: no reference to align against',
    'lineage/inferred-placements':
        '`lineage._infer`, placing IDs the anchors do not cover',
    'lineage/unplaceable':
        'entries no mapping can carry: the author-decision path',
    'lineage/mid-array-shift':
        'insertions or deletions inside an array, not only appended IDs',
    'spaces/empty-slots':
        'sparse arrays with empty slots (`allows_empty`)',
    'spaces/terrain-grown':
        'a terrain count the reference does not have',
    'spaces/restrictions-alone':
        'terrain restrictions whose length does not follow the terrains',
    'spaces/legacy-unit-headers':
        'the fixed-length legacy unit-command table',
    'effects/undeclared-commands':
        'effect command types with no declared ID roles (for review)',
    'side-data/per-civ-trees':
        'per-civilization tech tree files, split and merged',
    'side-data/monolithic-tree':
        'a single `civTechTrees.json`, split on the way in',
    'side-data/partial':
        'a side-data set the patch has files for that the mod does not',
    'json/tolerant-repair':
        'JSON the tolerant reader had to repair',
    'verify/out-of-range':
        'references past the end of an array: the neutralisation path',
    'verify/self-index':
        'self-index fields that do not match their position',
    'audit/undeclared-fields':
        'int fields the remapper does not touch (the audit gap)',
    'gui/merge':
        'a `widgetui` file set merged over the game\'s',
    'gui/own-textures':
        'mod artwork that has to be packed into a sheet of its own',
    'resources/carry':
        'files outside the DAT folder that have to travel with it',
    'scenario/terrain-decode':
        'scenario or campaign tile layers, decoding terrain dependencies',
    'maps/random-map-scripts':
        'random map scripts shipping with the mod',
    'civ/lineup-changed':
        'a civilization lineup that differs from the reference',
    'dat/version-differs':
        'a DAT version the reference does not have',
}


def _exercises(candidate: dict) -> list[dict]:
    """Which engine paths the measurements say this candidate would exercise."""
    found: list[dict] = []

    def note(path: str, evidence: str) -> None:
        found.append({'path': path, 'description': ENGINE_PATHS[path],
                      'evidence': evidence})

    origin = candidate['lineage']['reference_origin']
    note({'declared': 'lineage/declared-base',
          'inferred': 'lineage/inferred-base',
          'self': 'lineage/self-base'}.get(origin, 'lineage/self-base'),
         f'{candidate["lineage"]["reference"]} -> '
         f'{candidate["lineage"]["target"]}')
    totals = Counter()
    shifted = []
    for space, counts in candidate['lineage']['spaces'].items():
        totals['exact'] += counts['exact']
        totals['inferred'] += counts['inferred']
        totals['unmapped'] += counts['unmapped']
        non_zero = {delta for delta in counts['shifts'] if delta != '0'}
        if non_zero and counts['exact']:
            shifted.append(space)
    if totals['inferred']:
        note('lineage/inferred-placements', f'{totals["inferred"]} entries')
    if totals['unmapped']:
        note('lineage/unplaceable', f'{totals["unmapped"]} entries')
    if shifted:
        note('lineage/mid-array-shift', ', '.join(sorted(shifted)[:6]))

    dat = candidate.get('dat')
    if dat:
        for space, count in dat['empty_slots'].items():
            if count:
                note('spaces/empty-slots', f'{space}: {count}')
        reference_terrains = candidate['terrain'].get('reference_count')
        if (reference_terrains is not None
                and dat['spaces'].get('terrain') != reference_terrains):
            note('spaces/terrain-grown',
                 f'{dat["spaces"].get("terrain")} terrains against '
                 f'{reference_terrains}')
        restrictions = dat['terrain_restrictions']
        terrains = dat['spaces'].get('terrain')
        shapes = restrictions['shapes']
        if not restrictions['uniform']:
            note('spaces/restrictions-alone',
                 f'mixed entry shapes {json.dumps(shapes)}: the array header '
                 f'describes every entry with one length')
        elif shapes and str(terrains) not in shapes:
            note('spaces/restrictions-alone',
                 f'{restrictions["count"]} entries spanning '
                 f'{next(iter(shapes))} terrains against a terrain table of '
                 f'{terrains}: the restriction array has to be realigned')
        if dat['unit_headers']['count'] != spaces.get(
                'unit_header').fixed_length:
            note('spaces/legacy-unit-headers',
                 f'{dat["unit_headers"]["count"]} entries')
        undeclared = dat['effect_commands']['undeclared_types']
        if undeclared:
            note('effects/undeclared-commands',
                 ', '.join(f'type {t} x{c}' for t, c in
                           list(undeclared.items())[:6]))
        if dat['verify'] and not dat['verify']['ok']:
            if dat['verify']['out_of_range_total']:
                note('verify/out-of-range',
                     f'{dat["verify"]["out_of_range_total"]} references in '
                     f'{len(dat["verify"]["out_of_range"])} fields')
            if dat['verify']['self_index']:
                note('verify/self-index',
                     ', '.join(sorted(dat['verify']['self_index'])))
        if dat['audit'] and dat['audit']['occurrences']:
            note('audit/undeclared-fields',
                 f'{dat["audit"]["fields"]} fields, '
                 f'{dat["audit"]["occurrences"]} occurrences')

    side_data = candidate['side_data']['layout']
    if side_data['kind'] == 'per_civ':
        note('side-data/per-civ-trees', f'{side_data["per_civ_files"]} files')
    elif side_data['kind'] == 'monolithic':
        note('side-data/monolithic-tree', 'civTechTrees.json')
    if side_data['present'] and side_data['missing']:
        note('side-data/partial',
             f'{len(side_data["present"])} of '
             f'{len(side_data["present"]) + len(side_data["missing"])} files')

    gui = candidate['widgetui']
    if gui and gui['present']:
        note('gui/merge', f'{gui["files"]} files')
        if gui['textures']['files']:
            note('gui/own-textures',
                 f'{gui["textures"]["files"]} images, '
                 f'{gui["textures"]["bytes"] / 1e6:.1f} MB')

    payload = candidate['payload']
    if payload['text_files'] or payload['other_files']:
        note('resources/carry',
             f'{payload["other_files"]} files outside the DAT folder')

    maps = candidate['maps']
    if maps['scenarios'] or maps['campaigns']:
        note('scenario/terrain-decode',
             f'{len(maps["scenarios"])} scenarios, '
             f'{len(maps["campaigns"])} campaigns')
    if maps['random_map_scripts']:
        note('maps/random-map-scripts',
             f'{len(maps["random_map_scripts"])} scripts')

    if candidate['lineup'].get('missing_from_candidate') or \
            candidate['lineup'].get('added_by_candidate'):
        note('civ/lineup-changed', candidate['lineup']['summary'])

    if candidate.get('dat') and candidate['reference'].get('version'):
        if candidate['dat']['version'] != candidate['reference']['version']:
            note('dat/version-differs',
                 f'{candidate["dat"]["version"]} against '
                 f'{candidate["reference"]["version"]}'
                 + (' (already at the target\'s version)'
                    if candidate['source_patch'].get('at_target_version')
                    else ''))

    for entry in candidate['json_health']:
        if entry.get('error') or entry.get('issues'):
            note('json/tolerant-repair', Path(entry['file']).name)
            break
    return found


# -- the report ---------------------------------------------------------


def _short(path: str) -> str:
    return Path(path).name


def target_label(path: Path | str, data_dir: Path) -> str:
    """A readable name for the patch level a candidate is lifted onto."""
    resolved = Path(path).resolve()
    if GAME_DAT_DIR.is_dir() and data_dir.resolve() == GAME_DAT_DIR.resolve():
        return 'installed game'
    root = resources.mod_root_of(data_dir)
    return root.name if root is not None else Path(resolved).name


def base_label(path: Path | str) -> str:
    """A readable name for a base data set the caller named by path alone."""
    data_dir = data_dir_of(path)
    root = resources.mod_root_of(data_dir)
    if root is not None:
        return root.name
    return data_dir.parent.name or data_dir.name


def _terrain_diff(candidate_keys: list, reference_keys: list) -> dict:
    reference = {name for name in reference_keys}
    here = {name for name in candidate_keys}
    return {
        'candidate_count': len(candidate_keys),
        'reference_count': len(reference_keys),
        'added_by_candidate': [name for name in candidate_keys
                               if name not in reference][:12],
        'missing_from_candidate': [name for name in reference_keys
                                   if name not in here][:12],
    }


def _restriction_diff(candidate: dict, reference: dict | None) -> dict:
    if reference is None:
        return {'candidate': candidate['terrain_restrictions'],
                'reference': None, 'differs': None}
    return {
        'candidate': candidate['terrain_restrictions'],
        'reference': reference['terrain_restrictions'],
        'differs': (candidate['terrain_restrictions']
                    != reference['terrain_restrictions']
                    or candidate['spaces'].get('terrain_restriction')
                    != reference['spaces'].get('terrain_restriction')),
    }


def triage(candidates: list[Path | str], *,
           bases: list[tuple[str, Path | str]] = (),
           target: Path | str | None = None,
           based_on: dict[str, Path | str] | None = None,
           cache: Cache | None = None,
           with_verify: bool = True,
           with_audit: bool = True,
           with_scenarios: bool = True,
           json_limit: int = 200,
           progress=None) -> dict:
    """Measure every candidate and assemble the report.

    `bases` are reference patch levels (`(name, path)`) used to infer which
    patch a candidate was built on. `based_on` maps a candidate path to a base
    path when that is known; a candidate with neither is aligned against itself,
    which is the identity fallback the uplift would also use.
    """
    roots = [Path(item).resolve() for item in candidates]
    if cache is None:
        cache = Cache(Path('data/cache/triage'))
    cache.protected = tuple(list(cache.protected) + roots)
    based_on = {str(Path(key).resolve()): Path(value).resolve()
                for key, value in (based_on or {}).items()}

    def say(message: str) -> None:
        if progress is not None:
            progress(message)

    target_entry = None
    if target is not None:
        say(f'target: {target}')
        target_dir = locate_data_dir(Path(target))
        target_entry = {
            'name': target_label(target, target_dir),
            'data_dir': str(target_dir),
            'facts': measure_dat(target, cache, with_verify=False,
                                 with_audit=False, progress=say),
        }

    base_entries = []
    for name, path in bases:
        say(f'reference: {name}')
        base_entries.append({
            'name': name,
            'data_dir': str(locate_data_dir(Path(path))),
            'facts': measure_dat(path, cache, with_verify=False,
                                 with_audit=False, progress=say),
        })

    report_candidates = []
    for root in roots:
        say(f'candidate: {root}')
        mod = measure_mod(root, cache, json_limit=json_limit,
                          with_scenarios=with_scenarios, progress=say)
        dat = None
        error = None
        if mod['has_dat']:
            try:
                dat = measure_dat(mod['data_dir'], cache,
                                  with_verify=with_verify,
                                  with_audit=with_audit, progress=say)
            except Exception as failure:  # noqa: BLE001 - report the candidate
                error = str(failure)
        else:
            error = f'no {DAT_NAME} under {mod["data_dir"]}'

        entry = _candidate_report(root, mod, dat, error)

        # Which reference patch does this candidate still contain?
        agreements = []
        if dat is not None:
            for base in base_entries:
                score = agreement(dat['keys']['unit'],
                                  base['facts']['keys']['unit'])
                agreements.append({
                    'name': base['name'],
                    'data_dir': base['data_dir'],
                    'version': base['facts']['version'],
                    'agreement': round(score['agreement'], 4),
                    'sampled': score['sampled'],
                    'found': score['found'],
                })
            agreements.sort(key=lambda item: -item['agreement'])
        entry['base_agreement'] = agreements
        if dat is not None:
            entry['source_patch']['inferred'] = (
                {'name': agreements[0]['name'],
                 'version': agreements[0]['version'],
                 'agreement': agreements[0]['agreement']}
                if agreements else None)
            # How much of the patch it would be lifted onto it already
            # contains, and whether it is already written at that version: the
            # inference above only knows the references it was handed.
            if target_entry is not None:
                score = agreement(dat['keys']['unit'],
                                  target_entry['facts']['keys']['unit'])
                entry['target_agreement'] = {
                    'name': target_entry['name'],
                    'version': target_entry['facts']['version'],
                    'agreement': round(score['agreement'], 4),
                    'sampled': score['sampled'],
                    'found': score['found'],
                    'same_dat_version':
                        dat['version'] == target_entry['facts']['version'],
                }
            else:
                entry['target_agreement'] = None
            entry['source_patch']['at_target_version'] = bool(
                entry['target_agreement']
                and entry['target_agreement']['same_dat_version'])

        declared = based_on.get(str(root))
        if declared is not None:
            reference = next((item for item in base_entries
                              if Path(item['data_dir']) ==
                              locate_data_dir(declared)), None)
            if reference is None:
                reference = {'name': base_label(declared),
                             'data_dir': str(locate_data_dir(declared)),
                             'facts': measure_dat(declared, cache,
                                                  with_verify=False,
                                                  with_audit=False,
                                                  progress=say)}
                base_entries.append(reference)
                if dat is not None:
                    score = agreement(dat['keys']['unit'],
                                      reference['facts']['keys']['unit'])
                    agreements.append({
                        'name': reference['name'],
                        'data_dir': reference['data_dir'],
                        'version': reference['facts']['version'],
                        'agreement': round(score['agreement'], 4),
                        'sampled': score['sampled'],
                        'found': score['found'],
                    })
                    agreements.sort(key=lambda item: -item['agreement'])
            entry['reference'] = {'name': reference['name'],
                                  'version': reference['facts']['version'],
                                  'origin': 'declared'}
        elif agreements:
            best = agreements[0]
            entry['reference'] = {'name': best['name'],
                                  'version': best['version'],
                                  'origin': 'inferred'}
        else:
            entry['reference'] = {'name': _short(str(root)),
                                  'version': dat['version'] if dat else None,
                                  'origin': 'self'}

        if dat is not None:
            entry['lineage'] = _lineage_for(entry, target_entry, base_entries)
            reference_facts = _reference_facts(entry, base_entries, target_entry)
            entry['terrain'] = _terrain_diff(
                dat['terrain_names'],
                reference_facts['terrain_names'] if reference_facts else [])
            entry['terrain']['vs'] = entry['reference']['name'] \
                if reference_facts is not None else None
            entry['terrain']['reference_count'] = (
                len(reference_facts['terrain_names']) if reference_facts else None)
            entry['terrain_restrictions'] = _restriction_diff(
                dat, reference_facts)
            entry['lineup'] = _sequence_diff(dat['civ_names'],
                                             reference_facts['civ_names']
                                             if reference_facts else [])
            entry['lineup']['summary'] = (
                f'{entry["lineup"]["count"]} civs against '
                f'{entry["lineup"]["reference_count"]}'
                + ('' if entry['lineup']['same_order'] else ', reordered')
                + (f', {len(entry["lineup"]["missing_from_candidate"])} absent'
                   if entry['lineup']['missing_from_candidate'] else ''))
        else:
            entry['lineage'] = {'reference': entry['reference']['name'],
                                'reference_origin': 'self',
                                'target': entry['reference']['name'],
                                'target_version': None,
                                'spaces': {}}
            entry['terrain'] = {'candidate_count': None, 'reference_count': None,
                                'added_by_candidate': [],
                                'missing_from_candidate': [], 'vs': None}
            entry['terrain_restrictions'] = {'candidate': None,
                                             'reference': None, 'differs': None}
            entry['lineup'] = {'count': None, 'reference_count': None,
                               'missing_from_candidate': [],
                               'added_by_candidate': [], 'same_order': None,
                               'summary': 'no DAT'}
        entry['exercises'] = _exercises(entry)
        report_candidates.append(entry)

    # Which candidate is the only one exercising a path: that is its value.
    coverage: dict[str, list[str]] = {}
    for entry in report_candidates:
        for item in entry['exercises']:
            coverage.setdefault(item['path'], []).append(entry['name'])
    for entry in report_candidates:
        for item in entry['exercises']:
            item['unique_in_run'] = len(coverage[item['path']]) == 1
        # The report keeps the measurements, not the cache: the identity keys
        # are what the cache exists to hold.
        entry['dat'] = _dat_view(entry['dat'])

    return {
        'tool': 'aoe2-uplift triage',
        'generated_at': _now(),
        'facts_version': FACTS_VERSION,
        'cache': {'directory': str(cache.directory),
                  'hits': cache.hits, 'misses': cache.misses,
                  'writes': cache.writes},
        'target': ({'name': target_entry['name'],
                    'data_dir': target_entry['data_dir'],
                    'version': target_entry['facts']['version']}
                   if target_entry else None),
        'references': [{'name': base['name'], 'data_dir': base['data_dir'],
                        'version': base['facts']['version'],
                        'civs': base['facts']['layout'].get('civs'),
                        'spaces': base['facts']['spaces']}
                       for base in base_entries],
        'candidates': report_candidates,
        'coverage': [{'path': path, 'description': ENGINE_PATHS[path],
                      'candidates': names}
                     for path, names in sorted(coverage.items())],
        'untested_paths': sorted(set(ENGINE_PATHS) - set(coverage)),
    }


def _reference_facts(entry: dict, base_entries: list[dict],
                     target_entry: dict | None) -> dict | None:
    """The facts of the data set the candidate is compared against.

    The declared or inferred base when there is one, and the target otherwise:
    a candidate measured against the patch it would be lifted onto is still a
    meaningful comparison, and it is the one an uplift plan starts from.
    """
    wanted = entry['reference']['name']
    for base in base_entries:
        if base['name'] == wanted:
            return base['facts']
    if target_entry is not None and target_entry['name'] == wanted:
        return target_entry['facts']
    return None


def _lineage_for(entry: dict, target_entry: dict | None,
                 base_entries: list[dict]) -> dict:
    """Lineage counts per space, from cached keys.

    The counts that matter for a candidate are its *own* entries against the
    patch it would be lifted onto - that is what says how much of it is exact,
    how much has to be inferred, and how much has no destination at all. The
    reference's own mapping onto the target is reported alongside it as totals,
    because it is the same for every candidate that shares that reference.
    """
    dat = entry['dat']
    new_facts = target_entry['facts'] if target_entry is not None else dat
    counts = {}
    for space in spaces.SPACES:
        counts[space] = lineage_counts(dat['keys'][space],
                                       new_facts['keys'][space], space)
    reference_facts = _reference_facts(entry, base_entries, target_entry)
    reference_totals = None
    if reference_facts is not None and reference_facts is not dat:
        reference_totals = dict.fromkeys(
            ('exact', 'inferred', 'unmapped', 'old_only', 'new_only'), 0)
        for space in spaces.SPACES:
            per_space = lineage_counts(reference_facts['keys'][space],
                                       new_facts['keys'][space], space)
            for key in reference_totals:
                reference_totals[key] += per_space[key]
    return {
        'reference': entry['reference']['name'],
        'reference_origin': entry['reference']['origin'],
        'method': 'candidate-to-target',
        'target': target_entry['name'] if target_entry is not None else entry['name'],
        'target_version': new_facts['version'],
        'spaces': counts,
        'reference_totals': reference_totals,
    }


def table(report: dict) -> str:
    """The comparison, one row per candidate."""
    columns = (
        ('candidate', 24),
        ('DAT', 8),
        ('units', 6),
        ('techs', 6),
        ('civs', 5),
        ('graphics', 8),
        ('source patch', 22),
        ('base agree', 10),
        ('tech tree', 12),
        ('side data', 9),
        ('widgetui', 9),
        ('maps', 10),
        ('terrain', 11),
        ('refs', 12),
        ('audit', 10),
        ('lineage e/i/u', 14),
        ('value', 6),
    )
    lines = []
    target = report.get('target')
    references = report.get('references') or []
    context = [f'target: {target["name"]} ({target["version"]})' if target
               else 'target: none (candidates aligned against themselves)']
    if references:
        context.append('references: ' + ', '.join(
            f'{item["name"]} ({item["version"]})' for item in references[:6]))
    lines.extend(context)
    lines.append('')
    header = '  '.join(name[:size].ljust(size) for name, size in columns)
    lines.append(header)
    lines.append('  '.join('-' * size for _, size in columns))
    for entry in report['candidates']:
        dat = entry['dat']
        spaces_ = dat['spaces'] if dat else {}
        reference = entry['reference']
        # The agreement shown is the one with the reference actually used; the
        # report keeps every reference's agreement, sorted.
        agreement_ = next((item for item in entry['base_agreement']
                           if item['name'] == reference['name']), None) \
            or (entry['base_agreement'][0] if entry['base_agreement'] else None)
        source = (f'{reference["name"]} ({reference["origin"][:3]})'
                  if reference['name'] else '-')
        gui = entry['widgetui']
        gui_cell = (f'{gui["files"]}f' if gui and gui['present'] else 'no')
        maps = entry['maps']
        maps_cell = (f'{len(maps["scenarios"])}s/'
                     f'{len(maps["campaigns"])}c/'
                     f'{len(maps["random_map_scripts"])}r')
        terrain = entry['terrain']
        terrain_cell = ('-' if terrain.get('candidate_count') is None else
                        f'{terrain["candidate_count"]}'
                        + (f' vs {terrain["reference_count"]}'
                           if terrain.get('reference_count') is not None else ''))
        verify_ = (dat['verify'] if dat else None) or {}
        refs_cell = ('-' if dat is None else
                     ('ok' if verify_.get('ok') else
                      f'{verify_.get("out_of_range_total", 0)} oor'
                      + (f'/{len(verify_.get("self_index", {}))} si'
                         if verify_.get('self_index') else '')))
        audit = (dat['audit'] if dat else None) or {}
        audit_cell = ('-' if dat is None else
                      f'{audit.get("fields", 0)}f/'
                      f'{audit.get("occurrences", 0)}x')
        counts = entry['lineage']['spaces']
        total = Counter()
        for value in counts.values():
            total['exact'] += value['exact']
            total['inferred'] += value['inferred']
            total['unmapped'] += value['unmapped']
        lineage_cell = (f'{total["exact"]}/{total["inferred"]}/'
                        f'{total["unmapped"]}' if counts else '-')
        unique = sum(1 for item in entry['exercises']
                     if item.get('unique_in_run'))
        values = (
            entry['name'][:24],
            (dat['version'] if dat else 'no DAT')[:8],
            str(spaces_.get('unit', '-'))[:6],
            str(spaces_.get('tech', '-'))[:6],
            str((dat['layout'].get('civs') if dat else '-'))[:5],
            str(spaces_.get('graphic', '-'))[:8],
            source[:22],
            (f'{agreement_["agreement"]:.0%}' if agreement_ else '-')[:10],
            (entry['side_data']['layout']['kind'])[:12],
            (f'{len(entry["side_data"]["layout"]["present"])}'
             f'/{len(entry["side_data"]["layout"]["present"]) + len(entry["side_data"]["layout"]["missing"])}')[:9],
            gui_cell[:9],
            maps_cell[:10],
            terrain_cell[:11],
            refs_cell[:12],
            audit_cell[:10],
            lineage_cell[:14],
            str(unique)[:6],
        )
        lines.append('  '.join(value.ljust(size)
                               for value, (_, size) in zip(values, columns)))
    lines.append('')
    lines.append('DAT = the version the mod was written for; source patch = the '
                 'reference it was measured against (decl/declared, '
                 'inf/inferred, self);')
    lines.append('base agree = share of that reference the candidate still '
                 'contains; side data = files present of the ones the patch '
                 'has; refs = verify;')
    lines.append('lineage e/i/u = exact / inferred / unmapped entries, the '
                 'candidate\'s own against the target; value = engine paths '
                 'only this candidate exercises.')
    return '\n'.join(lines)


def value_table(report: dict) -> str:
    """Which paths each candidate exercises, unique ones first."""
    lines = []
    for entry in report['candidates']:
        unique = [item for item in entry['exercises']
                  if item.get('unique_in_run')]
        shared = [item for item in entry['exercises']
                  if not item.get('unique_in_run')]
        lines.append(f'{entry["name"]}: {len(entry["exercises"])} paths, '
                     f'{len(unique)} unique to it')
        for item in unique + shared:
            mark = 'only' if item.get('unique_in_run') else '  ~ '
            lines.append(f'    [{mark}] {item["path"]:<30} '
                         f'{item["evidence"][:54]}')
    if report['untested_paths']:
        lines.append('paths no candidate in this run exercises:')
        for path in report['untested_paths']:
            lines.append(f'    -     {path:<30} {ENGINE_PATHS[path][:54]}')
    return '\n'.join(lines)


def default_cache() -> Path:
    return Path('data/cache/triage')


def default_report() -> Path:
    return Path('data/out/triage-report.json')


def _declared_source(mod: dict, dat: dict | None) -> dict:
    """What the candidate itself says about the patch it came from.

    There is no field for this in a mod, so the honest answer is the DAT
    version it was written for plus any version-looking token in its own
    `info.json` - a description that names the patch is the only declaration a
    mod can make. Nothing here guesses.
    """
    info = mod.get('info') or {}
    tokens = []
    for key in ('Title', 'Description', 'Version'):
        text = info.get(key)
        if not isinstance(text, str):
            continue
        for piece in text.replace(',', ' ').split():
            if any(character.isdigit() for character in piece) \
                    and any(character == '.' for character in piece):
                cleaned = piece.strip('().;:')
                if cleaned and cleaned not in tokens:
                    tokens.append(cleaned)
    return {
        'dat_version': dat['version'] if dat else None,
        'info_title': info.get('Title'),
        'info_author': info.get('Author'),
        'version_tokens': tokens[:8],
    }


def _candidate_report(root: Path, mod: dict, dat: dict | None,
                      error: str | None) -> dict:
    """One candidate's part of the report, before the comparisons are added."""
    return {
        'name': root.name,
        'root': str(root),
        'data_dir': mod['data_dir'],
        'error': error,
        'dat': dat,
        'source_patch': {'declared': _declared_source(mod, dat),
                         'inferred': None,
                         'at_target_version': None},
        'target_agreement': None,
        'info': mod['info'],
        'side_data': {
            'layout': mod['tech_tree'],
            'files': {name: {'present': item['present'],
                             'bytes': item['bytes'],
                             'issues': item['issues']}
                      for name, item in mod['side_data'].items()},
        },
        'widgetui': mod['widgetui'],
        'payload': mod['payload'],
        'maps': mod['maps'],
        'json_health': mod['json_health'],
        'tree': mod['tree'],
    }


def build_parser(parser=None):
    import argparse

    parser = parser or argparse.ArgumentParser(
        prog='triage_mods',
        description='Measure candidate data mods for uplift testing. '
                    'Reads only: nothing is written into a candidate, and no '
                    'uplift is produced.')
    parser.add_argument('candidates', nargs='+',
                        help='candidate mod folders (or bare dat folders)')
    parser.add_argument('--based-on', action='append', default=[],
                        metavar='[CANDIDATE=]BASE',
                        help='the base data a candidate was built on; without '
                             'a candidate prefix it applies to every candidate')
    parser.add_argument('--base', action='append', default=[],
                        metavar='NAME=PATH',
                        help='a reference patch level to compare agreement '
                             'against and to infer the source patch from')
    parser.add_argument('--bases-from', metavar='DIR',
                        help='discover reference patch levels: each immediate '
                             'subdirectory holding a DAT is one')
    parser.add_argument('--target', metavar='PATH',
                        help='the patch level a candidate would be lifted onto '
                             '(default: the installed game data)')
    parser.add_argument('--cache', metavar='DIR', default=None,
                        help='facts cache (default: data/cache/triage)')
    parser.add_argument('--json', metavar='PATH', default=None,
                        help='report path (default: data/out/triage-report.json)')
    parser.add_argument('--no-table', action='store_true',
                        help='write the JSON without printing the table')
    parser.add_argument('--refresh', action='store_true',
                        help='ignore cached facts and measure again')
    parser.add_argument('--no-verify', action='store_true')
    parser.add_argument('--no-audit', action='store_true')
    parser.add_argument('--no-scenarios', action='store_true',
                        help='skip decoding scenario tile layers')
    parser.add_argument('--json-limit', type=int, default=200,
                        help='how many widgetui JSON files to health-check')
    parser.add_argument('--quiet', action='store_true')
    return parser


def _pair(value: str) -> tuple[str | None, str]:
    if '=' in value:
        left, _, right = value.partition('=')
        return left, right
    return None, value


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    candidates = [Path(item).resolve() for item in args.candidates]
    missing = [path for path in candidates if not path.exists()]
    if missing:
        for path in missing:
            print(f'no such candidate: {path}')
        return 2

    bases: list[tuple[str, Path]] = []
    for value in args.base:
        name, path = _pair(value)
        bases.append((name or Path(path).name, Path(path)))
    if args.bases_from:
        for child in sorted(Path(args.bases_from).iterdir()):
            if child.is_dir() and locate_data_dir(child).joinpath(DAT_NAME).is_file():
                bases.append((child.name, child))

    based_on: dict[str, Path] = {}
    default_base: Path | None = None
    for value in args.based_on:
        key, path = _pair(value)
        if key is None:
            default_base = Path(path)
        else:
            match = next((item for item in candidates
                          if item.name == key or str(item) == str(Path(key))),
                         None)
            if match is None:
                print(f'--based-on names no candidate: {key}')
                return 2
            based_on[str(match)] = Path(path)
    if default_base is not None:
        for path in candidates:
            based_on.setdefault(str(path), default_base)

    target = Path(args.target) if args.target else None
    if target is None and GAME_DAT_DIR.is_dir():
        target = GAME_DAT_DIR

    cache = Cache(Path(args.cache) if args.cache else default_cache(),
                  refresh=args.refresh, protected=tuple(candidates))
    report_path = Path(args.json) if args.json else default_report()
    cache.guard(report_path)

    def progress(message: str) -> None:
        if not args.quiet:
            print(f'  {message}', flush=True)

    report = triage(candidates, bases=bases, target=target, based_on=based_on,
                    cache=cache, with_verify=not args.no_verify,
                    with_audit=not args.no_audit,
                    with_scenarios=not args.no_scenarios,
                    json_limit=args.json_limit, progress=progress)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=1, sort_keys=True),
                           encoding='utf-8')

    if not args.no_table:
        print()
        print(table(report))
        print()
        print(value_table(report))
    print()
    print(f'report: {report_path}')
    print(f'cache : {cache.directory} '
          f'({cache.hits} hit, {cache.misses} miss, {cache.writes} written; '
          f'nothing was written into a candidate)')
    return 0
