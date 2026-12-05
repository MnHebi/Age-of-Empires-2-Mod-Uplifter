"""Confirm the civ-name retargeting landed in a build."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata, reports  # noqa: E402

BUILD = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    ROOT / 'test-mods' / 'raw-datamod-uplift'
DAT = BUILD / 'resources' / '_common' / 'dat'
STRINGS = BUILD / 'resources/en/strings/key-value/key-value-modded-strings-utf8.txt'


def main():
    report = json.loads(reports.report_path(BUILD, reports.UPLIFT_REPORT)
                        .read_text(encoding='utf-8'))
    names = report.get('civilization_names', {})
    print(f'civilization_names report: applied={names.get("applied")} '
          f'ids={names.get("name_ids_redefined")} '
          f'civ_name_ids_retargeted={names.get("civ_name_ids_retargeted")} '
          f'reason={names.get("reason")}')
    if names.get('sample'):
        print(f'  sample: {names["sample"]}')
    if names.get('problems'):
        print(f'  problems: {names["problems"][:4]}')

    table = {}
    for line in STRINGS.read_text(encoding='utf-8-sig').splitlines():
        head, _, tail = line.strip().partition(' ')
        if head.isdigit():
            table[int(head)] = tail.strip().strip('"')
    print(f'\nstrings file: {STRINGS.stat().st_size} bytes, {len(table)} entries')

    document, _ = jsondata.load_json(DAT / 'civilizations.json')
    civs = document['civilization_list']
    print(f'\n{"civ":<16}{"tree":<14}{"name id":<9}shows')
    for entry in civs[1:12]:
        sid = entry.get('name_string_id')
        print(f'{entry["internal_name"]:<16}{str(entry.get("tech_tree_name")):<14}'
              f'{sid:<9}{table.get(sid, "<absent>")}')

    swapped = sum(1 for key, value in table.items()
                  if key < 10000 and value not in ('', None))
    print(f'\nentries redefining a vanilla (<10000) string id: {swapped}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
