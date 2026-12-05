"""Confirm the Pompeii-mode Persian name id was redefined too."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import reports  # noqa: E402

BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'
STRINGS = BUILD / 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'


def main():
    report = json.loads(reports.report_path(BUILD, reports.UPLIFT_REPORT)
                        .read_text(encoding='utf-8'))
    names = report['civilization_names']
    ids = [int(key) for key in names.get('sample', {})]
    print(f'applied={names["applied"]} redefined={names["name_ids_redefined"]}')
    print(f'sample ids: {ids}')

    table = {}
    for line in STRINGS.read_text(encoding='utf-8-sig').splitlines():
        head, _, tail = line.strip().partition(' ')
        if head.isdigit():
            table[int(head)] = tail.strip().strip('"')
    print(f'strings file: {STRINGS.stat().st_size} bytes, {len(table)} entries')
    for identifier in (10278, 310279, 10297, 10272):
        print(f'  {identifier:<8} -> {table.get(identifier)!r}')
    print(f'\nPompeii Persian id 310279 defined: {310279 in table}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
