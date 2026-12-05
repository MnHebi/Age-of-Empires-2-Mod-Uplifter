"""Re-run the migration/collision analysis for an existing test build.

The analysis depends only on the source mod, the pristine target, the optional
base and the placement decisions already recorded in `uplift-report.json`, so
it can be recomputed without redoing the multi-minute DAT rebuild.
"""

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import migration, reports  # noqa: E402
from aoe2_uplift.dataset import Dataset  # noqa: E402
from aoe2_uplift.uplift import SpaceOutcome, UpliftReport  # noqa: E402

DEFAULT_BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'


@dataclass
class RecordedContext:
    """Just enough of an UpliftContext for the analysis."""

    source: Dataset
    target_dir: Path
    base: Dataset | None = None
    based_on_supplied_base: bool = False
    target: object = None


def main() -> int:
    build = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_BUILD
    uplift_path = reports.report_path(build, reports.UPLIFT_REPORT)
    uplift = json.loads(uplift_path.read_text(encoding='utf-8'))
    plan = uplift['plan']
    source_dir = Path(plan['source'])
    target_dir = Path(plan['target'])
    data_dir = build / 'resources' / '_common' / 'dat'

    print(f'source      {source_dir}')
    print(f'target      {target_dir}')
    print(f'based on    {plan.get("base") or "(not supplied)"}')
    print(f'build       {data_dir}\n')

    report = UpliftReport()
    for name, payload in uplift['outcomes'].items():
        outcome = SpaceOutcome(space=name, policy=payload['policy'])
        for key, value in payload.items():
            if hasattr(outcome, key):
                setattr(outcome, key, value)
        report.outcomes[name] = outcome

    base = Dataset.load(plan['base']) if plan.get('base') else None
    context = RecordedContext(
        source=Dataset.load(source_dir),
        target_dir=target_dir,
        base=base,
        based_on_supplied_base=base is not None,
    )
    uplifted = Dataset.load(data_dir)
    assessment = migration.assess(
        context, report, target_dir=target_dir, generated_dir=data_dir,
        uplifted_dat=uplifted.dat)
    path = reports.report_path(build, reports.MIGRATION_REPORT)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(assessment, indent=2) + '\n', encoding='utf-8')
    print(migration.summarise(assessment))
    print(f'\nwrote {path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
