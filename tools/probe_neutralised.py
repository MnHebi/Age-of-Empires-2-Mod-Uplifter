"""Confirm a built mod's foreign civ references are neutralised.

Two things have to hold for every technology that named a civilization the mod
does not ship, and either one alone does nothing:

* its `civ` index is back inside the civilization array (so `verify` has no
  dangling reference to report), and
* it names no research location (so no civilization can research it: `civ = -1`
  on its own means *not civ-specific*, i.e. every civilization).

Usage: py -3.12 tools/probe_neutralised.py [mod-dir] [uplift-report.json]
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402
sys.path.insert(0, str(ROOT / 'tools' / 'vendor'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.dataset import Dataset  # noqa: E402

INSTALL = Path(sys.argv[1]) if len(sys.argv) > 1 else (_paths.local_mods_dir() / 'raw-datamod-uplifted')
REPORT = Path(sys.argv[2]) if len(sys.argv) > 2 else (
    ROOT / 'test-mods' / 'raw-datamod-uplift.reports' / 'uplift-report.json')


def locations(tech) -> list[int]:
    return [location.location_id for location in tech.research_locations]


def main() -> int:
    dat = Dataset.load(INSTALL / 'resources' / '_common' / 'dat').dat
    civ_count = len(dat.civs)
    still_far = [(i, t) for i, t in enumerate(dat.techs) if t.civ >= civ_count]
    print(f'{INSTALL.name}')
    print(f'civilizations: {civ_count}  technologies: {len(dat.techs)}')
    print(f'civ index still past the end      : {len(still_far)}')
    for index, tech in still_far[:6]:
        print(f'   [{index}] {tech.name[:38]!r} civ={tech.civ}')

    neutralised = json.loads(REPORT.read_text(encoding='utf-8'))[
        'civ_refs_neutralised']
    live = [entry for entry in neutralised
            if any(location >= 0
                   for location in locations(dat.techs[entry['tech_id']]))]
    print(f'\nneutralised by the build\'s own report: {len(neutralised)}')
    print(f'  of those, still researchable somewhere: {len(live)}')
    for entry in live[:6]:
        tech = dat.techs[entry['tech_id']]
        print(f'   [{entry["tech_id"]}] {tech.name[:34]!r} '
              f'locations={locations(tech)}')
    print('\nspot checks (were the patch-inherited outliers):')
    for index in (1360, 1361, 1460, 1481, 842, 684, 779, 980, 1451, 1387):
        tech = dat.techs[index]
        print(f'   [{index}] {tech.name[:34]:<34} civ={tech.civ:<4} '
              f'locations={locations(tech)}')
    return 1 if (still_far or live) else 0


if __name__ == '__main__':
    raise SystemExit(main())
