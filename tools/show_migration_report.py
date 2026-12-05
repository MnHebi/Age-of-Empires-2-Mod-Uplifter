"""Print the summary and key sections of a migration-report.json."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import migration, reports  # noqa: E402

DEFAULT = reports.report_path(ROOT / 'test-mods' / 'raw-datamod-uplift',
                              reports.MIGRATION_REPORT)


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    report = json.loads(path.read_text(encoding='utf-8'))
    print(f'{path}\n')
    print(migration.summarise(report, held_limit=int(sys.argv[2]) if len(sys.argv) > 2 else 8))

    print()
    print('per-space breakdown of held records:')
    by_space: dict[str, dict[str, int]] = {}
    for record in report['held_records']:
        bucket = by_space.setdefault(record['space'], {})
        bucket[record['classification']] = bucket.get(record['classification'], 0) + 1
    for space, buckets in sorted(by_space.items()):
        print(f'  {space:<20} ' + ', '.join(f'{k}={v}' for k, v in sorted(buckets.items())))

    print()
    print('per-space breakdown of dropped records:')
    by_space = {}
    for record in report['dropped_records']:
        bucket = by_space.setdefault(record['space'], {'referenced': 0, 'orphan': 0,
                                                       'base_uses_id': 0})
        bucket['referenced' if record['reachable_in_raw_mod'] else 'orphan'] += 1
        if record['current_base_slot_used']:
            bucket['base_uses_id'] += 1
    for space, buckets in sorted(by_space.items()):
        print(f'  {space:<20} ' + ', '.join(f'{k}={v}' for k, v in sorted(buckets.items())))

    print()
    print('evidence dimensions actually populated:')
    for field in ('raw_mod_dat_refs', 'raw_mod_sidecar_refs', 'generated_sidecar_refs',
                  'current_base_dat_refs', 'current_base_sidecar_refs',
                  'based_on_dat_refs'):
        records = report['held_records'] + report['dropped_records']
        hits = [r for r in records if r[field]]
        print(f'  {field:<26} non-zero for {len(hits):>5} of {len(records)} records')

    print()
    print('side-data reachability problems:')
    for problem in report['side_data_reachability_problems']:
        print(f'  {problem}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
