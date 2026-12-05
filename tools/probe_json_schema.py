"""Inventory every numeric key path in the DE JSON side data.

Prints value ranges per key so each field can be classified as a unit, tech,
building or plain scalar reference using evidence rather than guesswork.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

BASE = _paths.game_dat_dir()
MOD = (_paths.local_mods_dir() / 'RaW data fix' / 'resources' / '_common' / 'dat')


def collect(node, path: str, out: dict, depth: int = 0) -> None:
    if depth > 8:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            collect(value, f'{path}.{key}', out, depth + 1)
        return
    if isinstance(node, list):
        for item in node:
            collect(item, f'{path}[]', out, depth + 1)
        return
    if isinstance(node, bool):
        return
    if isinstance(node, (int, float)):
        stats = out[path]
        stats['n'] += 1
        stats['min'] = min(stats['min'], node)
        stats['max'] = max(stats['max'], node)
        stats['values'].add(node)


def load_json(path: Path):
    """Read a DE JSON file, tolerating concatenated documents."""
    text = path.read_text(encoding='utf-8-sig')
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        index = 0
        documents = []
        while index < len(text):
            while index < len(text) and text[index].isspace():
                index += 1
            if index >= len(text):
                break
            value, index = decoder.raw_decode(text, index)
            documents.append(value)
        return documents


def report(label: str, path: Path, *, sample: dict | None = None) -> None:
    out: dict[str, dict] = defaultdict(lambda: {'n': 0, 'min': float('inf'),
                                                'max': float('-inf'),
                                                'values': set()})
    collect(sample if sample is not None else load_json(path), '', out)
    print(f'===== {label}  ({path.name})')
    for key, stats in sorted(out.items()):
        print(f'  {key:<58} n={stats["n"]:<6} min={stats["min"]:<8g} '
              f'max={stats["max"]:<8g} distinct={len(stats["values"])}')


def main() -> int:
    files = ['linkedTechs.json', 'linkedUnits.json', 'unitlines.json',
             'unitcategories.json', 'civilizations.json', 'sharedbuildings.json',
             'dropsites.json', 'objreplacement.json']
    for name in files:
        for label, base in (('BASE', BASE), ('MOD', MOD)):
            candidate = base / name
            if candidate.is_file():
                report(f'{label} {name}', candidate)
        print()

    for label, base in (('BASE', BASE), ('MOD', MOD)):
        directory = base / 'CivTechTrees'
        if directory.is_dir():
            sample = load_json(directory / 'BRITONS.json')
            report(f'{label} CivTechTrees/BRITONS.json', directory / 'BRITONS.json',
                   sample=sample)
        elif (base / 'civTechTrees.json').is_file():
            payload = load_json(base / 'civTechTrees.json')
            report(f'{label} civTechTrees.json[civ0]', base / 'civTechTrees.json',
                   sample=payload['civs'][0])
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
