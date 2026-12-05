"""Confirm the out-of-range-civ technologies were carried over unchanged."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import reports  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402

BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'


def main() -> int:
    report = json.loads(reports.report_path(BUILD, reports.MIGRATION_REPORT)
                        .read_text(encoding='utf-8'))
    entries = report['civ_reference_outliers']['entries']
    source_dir = Path(report['source']['data_dir'])
    target_dir = Path(report['target']['data_dir'])
    output_dir = BUILD / 'resources' / '_common' / 'dat'

    source = Dataset.load(source_dir).dat
    output = Dataset.load(output_dir).dat
    base = Dataset.load(target_dir).dat
    print(f'outlier technologies: {len(entries)}')
    print(f'source techs={len(source.techs)} output techs={len(output.techs)} '
          f'current-base techs={len(base.techs)}')
    print(f'output civilizations: {len(output.civs)}\n')

    # An outlier index holds whatever landed there, so the record must be
    # attributed to its source before comparing: the mod's own records and the
    # patch's inherited records both appear in this array.
    fields = ('civ', 'name', 'effect_id', 'icon_id', 'repeatable', 'type')
    changed = []
    providers = {'raw_mod': 0, 'current_base': 0, 'unattributed': 0}
    for entry in entries:
        index = entry['tech_id']
        new = output.techs[index]
        old, provider = None, 'unattributed'
        if index < len(source.techs) and source.techs[index].name == new.name:
            old, provider = source.techs[index], 'raw_mod'
        elif index < len(base.techs) and base.techs[index].name == new.name:
            old, provider = base.techs[index], 'current_base'
        providers[provider] += 1
        if old is None:
            changed.append((index, 'unattributed', new.name, None))
            continue
        for field in fields:
            if getattr(old, field, None) != getattr(new, field, None):
                changed.append((index, field,
                                getattr(old, field, None),
                                getattr(new, field, None)))

    print(f'attribution: {providers}\n')
    print(f'fields differing from the providing record: {len(changed)}')
    for item in changed[:10]:
        print(f'  tech[{item[0]}].{item[1]}: {item[2]!r} -> {item[3]!r}')
    if not changed:
        print('  every outlier technology is carried over unchanged, as instructed')
    return 0 if not changed else 1


if __name__ == '__main__':
    raise SystemExit(main())
