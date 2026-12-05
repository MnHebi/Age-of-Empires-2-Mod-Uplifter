"""Content the game hands to only some civilizations, in a mod with none of them.

`Tech.civ` is not the whole story. The current game also gates content by the
node lists in `CivTechTrees/`: 'Heavy Rocket Cart' carries `civ = -1`, so a
`civ`-only rule reads it as everyone's, yet only 4 of the game's 62
civilizations name it. The mod's own trees name it not at all - and the mod's
civilizations are in neither group, so the Siege Workshop offered it to all of
them. This probe measures the class on both sides and reads back what the
uplift did with it.

Usage: py -3.12 tools/probe_tree_leaks.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402
sys.path.insert(0, str(ROOT / 'tools' / 'vendor'))

from genieutils.datfile import DatFile          # noqa: E402
from aoe2_uplift import jsondata                # noqa: E402

GAME = _paths.game_dat_dir()
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'
REPORT = ROOT / 'test-mods' / 'raw-datamod-uplift.reports' / 'uplift-report.json'


def named_technologies(paths) -> set[int]:
    found: set[int] = set()
    for path in paths:
        document = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        found |= jsondata.tech_ids_named_by_tree(document)
    return found


def located(tech) -> bool:
    return any(location.location_id > 0 for location in tech.research_locations)


def main() -> int:
    game = DatFile.parse(GAME / 'empires2_x2_p1.dat')
    game_trees = sorted((GAME / 'CivTechTrees').glob('*.json'))
    mentions: Counter = Counter()
    for path in game_trees:
        for tech_id in named_technologies([path]):
            mentions[tech_id] += 1
    per_civ = [(index, tech) for index, tech in enumerate(game.techs)
               if tech.civ == -1 and located(tech)
               and 0 < mentions[index] < len(game_trees)]
    print(f"the game ships {len(game_trees)} civilization tech trees")
    print(f'technologies it hands to only some of them (civ = -1, named by a '
          f'share of the trees, with a building): {len(per_civ)}')
    for index, tech in per_civ[:8]:
        print(f'   tech[{index:>4}] named by {mentions[index]:>2}/'
              f'{len(game_trees)} civs  '
              f'buildings={[l.location_id for l in tech.research_locations]}  '
              f'{tech.name!r}')
    print('   ...')

    mod_named = named_technologies(
        sorted((BUILD / 'resources' / '_common' / 'dat' / 'CivTechTrees')
               .glob('*.json')))
    print(f'\nthe mod\'s own 34 trees name {len(mod_named)} technologies '
          f'between them')
    unclaimed = [item for item in per_civ if item[0] not in mod_named]
    print(f'  of the game\'s {len(per_civ)} per-civ technologies, '
          f'{len(unclaimed)} are named by no mod tree:')
    for index, tech in unclaimed:
        print(f'   tech[{index:>4}] named by {mentions[index]:>2} civs  '
              f'{tech.name!r}')

    retired = json.loads(REPORT.read_text(encoding='utf-8'))[
        'civ_refs_neutralised']
    by_tree = [entry for entry in retired
               if any('tree' in reason or 'index the mod uses' in reason
                      for reason in entry.get('why', []))]
    print(f'\nthe built mod retired {len(retired)} technologies '
          f'({len(by_tree)} of them for a tree reason):')
    for entry in by_tree:
        print(f'   tech[{entry["tech_id"]:>4}] was civ {entry["was_civ"]:<3} '
              f'at {entry["was_locations"]}  {entry["name"]!r}')

    dataset = DatFile.parse(BUILD / 'resources' / '_common' / 'dat'
                            / 'empires2_x2_p1.dat')
    live = [index for index, _ in unclaimed
            if located(dataset.techs[index]) and dataset.techs[index].civ == -1]
    print(f'\nof those, still naming a building after the uplift: {len(live)} '
          f'{live[:8]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
