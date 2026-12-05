"""List the technologies whose `civ` index has no civilization in the build."""

import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.dataset import Dataset  # noqa: E402

GAME = _paths.game_install_dir()
MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')
BUILD = ROOT / 'test-mods' / 'raw-datamod-uplift'


def main():
    build = Dataset.load(BUILD / 'resources' / '_common' / 'dat').dat
    source = Dataset.load(MOD / 'resources' / '_common' / 'dat').dat
    base = Dataset.load(GAME / 'resources' / '_common' / 'dat').dat

    civ_count = len(build.civs)
    print(f'build civilizations: {civ_count} (valid indices 0..{civ_count - 1})')
    print(f'build technologies : {len(build.techs)}\n')

    outliers = [(index, tech) for index, tech in enumerate(build.techs)
                if tech.civ >= civ_count]
    print(f'technologies whose .civ index is past the end: {len(outliers)}\n')

    by_civ = defaultdict(list)
    origin = Counter()
    for index, tech in outliers:
        by_civ[tech.civ].append((index, tech.name))
        if index < len(source.techs) and source.techs[index].name == tech.name:
            origin['came from the mod'] += 1
        else:
            origin['inherited from the patch'] += 1

    print('origin:')
    for label, count in origin.items():
        print(f'  {label:<26} {count}')
    print()
    print(f'{"civ index":<11}{"techs":<7}examples')
    for civ_index in sorted(by_civ):
        entries = by_civ[civ_index]
        sample = ', '.join(f'[{i}] {name[:34]}' for i, name in entries[:2])
        slot = base.civs[civ_index].name if civ_index < len(base.civs) else '?'
        print(f'{civ_index:<11}{len(entries):<7}base civ {slot!r}: {sample}')

    print()
    print('in the raw mod before the uplift:')
    raw = [(i, t) for i, t in enumerate(source.techs) if t.civ >= len(source.civs)]
    print(f'  {len(raw)} technologies, e.g. '
          + ', '.join(f'[{i}] {t.name[:30]} (civ={t.civ})' for i, t in raw[:3]))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
