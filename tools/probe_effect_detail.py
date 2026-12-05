"""Print the type inventory of effect commands plus samples of rare types."""

import collections
import sys
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))

from genieutils.datfile import DatFile  # noqa: E402

DAT = (_paths.game_dat_dir() / 'empires2_x2_p1.dat')

# Types whose parameter roles the published table does not settle cleanly.
SUSPECT = {7, 9, 13, 14, 16, 17, 19, 25, 27, 28, 37, 38, 39}


def main() -> int:
    dat = DatFile.parse(DAT)
    counts: collections.Counter = collections.Counter()
    samples: dict[int, list] = collections.defaultdict(list)
    for effect in dat.effects:
        for cmd in effect.effect_commands:
            counts[cmd.type] += 1
            if len(samples[cmd.type]) < 8:
                samples[cmd.type].append((cmd.a, cmd.b, cmd.c, cmd.d))

    print('types present (type:count)')
    print('  ' + '  '.join(f'{t}:{counts[t]}' for t in sorted(counts)))
    print()
    for cmd_type in sorted(counts):
        if cmd_type not in SUSPECT:
            continue
        print(f'type {cmd_type} samples (a, b, c, d):')
        for row in samples[cmd_type]:
            print(f'    a={row[0]:<6} b={row[1]:<6} c={row[2]:<6} d={row[3]:<10.2f}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
