"""Why `civ = -1` alone is not "retire this technology".

The uplift must deal with patch technologies whose `civ` index names a
civilization the mod does not ship. They are unreachable as they stand - no
civilization matches - and the mod's own raw data ships that shape. Writing -1
to make them "not civ-specific" instead *publishes* them, because -1 in that
field means every civilization: the base game's 601 common technologies all
carry it, each with a real research location. This probe is the evidence, read
back off the built mod, the installed game data and the raw mod:

* the neutralised records and the location they used to name,
* the base game's `civ` values, and how many of its generic technologies have
  no research location (the shape a retired record needs),
* the raw mod's own out-of-range `civ` indices, with their real locations -
  the mod shipped those and never saw them in game.

Usage: py -3.12 tools/probe_neutralised_techs.py
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'vendor'))

from genieutils.datfile import DatFile  # noqa: E402

GAME_DAT = (_paths.game_dat_dir() / 'empires2_x2_p1.dat')
MOD_DAT = (ROOT / 'test-mods' / 'raw-datamod-uplift' / 'resources' / '_common'
           / 'dat' / 'empires2_x2_p1.dat')
REPORT = (ROOT / 'test-mods' / 'raw-datamod-uplift.reports'
          / 'uplift-report.json')
SOURCE_DAT = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)' / 'resources' / '_common' / 'dat' / 'empires2_x2_p1.dat')


def load_dat(path: Path) -> DatFile:
    start = time.time()
    dat = DatFile.parse(path)
    print(f'parsed {path.name} in {time.time() - start:.1f}s '
          f'(version {dat.version}, civs {len(dat.civs)}, '
          f'techs {len(dat.techs)})')
    return dat


def locations(tech) -> list[tuple[int, int]]:
    return [(loc.location_id, loc.research_time)
            for loc in tech.research_locations]


def main() -> int:
    neutralised = json.loads(REPORT.read_text(encoding='utf-8'))[
        'civ_refs_neutralised']
    mod = load_dat(MOD_DAT)
    print(f'\n--- the built mod: {len(neutralised)} technologies neutralised, '
          f'shown with the location each used to name')
    print(f'{"id":>5}  {"civ":>4}  {"was at":<10}  {"now at":<8}  name')
    for entry in neutralised[:24]:
        tech = mod.techs[entry['tech_id']]
        print(f'{entry["tech_id"]:>5}  {tech.civ:>4}  '
              f'{str(entry["was_locations"]):<10}  '
              f'{str([loc for loc, _ in locations(tech)]):<8}  {tech.name!r}')
    print(f'  ... {max(0, len(neutralised) - 24)} more')
    at_building = [entry for entry in neutralised
                   if any(location >= 0 for location in entry['was_locations'])]
    still = [entry for entry in neutralised
             if any(location >= 0
                    for location, _ in locations(mod.techs[entry['tech_id']]))]
    print(f'  of them, naming a real research location: '
          f'{len(at_building)} before the fix, {len(still)} now')
    out_of_range = [tech for tech in mod.techs if tech.civ >= len(mod.civs)]
    print(f'  technologies still naming a civ past the end: '
          f'{len(out_of_range)}')

    game = load_dat(GAME_DAT)
    game_values = Counter(tech.civ for tech in game.techs)
    in_range = sum(n for c, n in game_values.items()
                   if 0 <= c < len(game.civs))
    beyond = sorted(c for c in game_values if not 0 <= c < len(game.civs))
    print(f'\n--- game tech civ values ({len(game.civs)} civilizations)')
    print(f'  civ = -1 : {game_values[-1]} technologies')
    print(f'  in range : {in_range} technologies')
    print(f'  below -1 : {beyond}')
    generic = [tech for tech in game.techs if tech.civ == -1]
    researchable = [tech for tech in generic
                    if any(location >= 0 for location, _ in locations(tech))]
    retired = [tech for tech in generic if tech not in researchable]
    print(f'\n  the {len(generic)} generic (civ = -1) technologies:')
    for tech in researchable[:6]:
        print(f'    researchable somewhere   : {tech.name!r} -> '
              f'{locations(tech)}')
    print(f'    ... {len(researchable)} of them are common technologies')
    for tech in retired[:4]:
        print(f'    no research location     : {tech.name!r} -> '
              f'{locations(tech)}')
    print(f'    ... {len(retired)} of them are effect carriers that cannot be '
          f'researched anywhere')

    source = load_dat(SOURCE_DAT)
    print(f'\n--- the raw mod, which never showed these in game '
          f'({len(source.civs)} civilizations, '
          f'{len(source.techs)} technologies)')
    foreign = [tech for tech in source.techs
               if not 0 <= tech.civ < len(source.civs)]
    named = [tech for tech in foreign if tech.civ >= len(source.civs)]
    print(f'  generic (civ = -1): {len(foreign) - len(named)};  '
          f'past the end of its 35 civs: {len(named)}')
    for tech in named:
        print(f'    civ {tech.civ:>3}  {str(locations(tech)):<12}  '
              f'{tech.name!r}')
    print('\n--- what a research location id is, in the built mod')
    for uid in (0, 68, 82, 84, 87, 101, 109):
        unit = mod.civs[0].units[uid]
        if unit is None:
            print(f'    unit {uid:>4}: <null>')
        else:
            print(f'    unit {uid:>4}: {unit.name!r} type {unit.type}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
