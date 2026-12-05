"""Verify the vendored DAT reader/writer round-trips real files losslessly."""

import sys
import time
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))

from genieutils.datfile import DatFile  # noqa: E402

SCRATCH = Path(__file__).resolve().parents[1] / 'data' / 'scratch'

DEFAULT_TARGETS = [
    (_paths.game_dat_dir() / 'empires2_x2_p1.dat'),
    (_paths.local_mods_dir() / 'RaW data fix' / 'resources' / '_common' / 'dat' / 'empires2_x2_p1.dat'),
]


def check(path: Path) -> bool:
    # The game install is read-only for us; write scratch output inside the repo.
    SCRATCH.mkdir(parents=True, exist_ok=True)
    out = SCRATCH / f'{path.stem}.roundtrip.dat'
    start = time.time()
    dat = DatFile.parse(path)
    parsed = time.time() - start
    start = time.time()
    dat.save(out)
    saved = time.time() - start
    original = path.read_bytes()
    rewritten = out.read_bytes()

    same_decompressed = False
    import zlib

    a = zlib.decompress(original, wbits=-15)
    b = zlib.decompress(rewritten, wbits=-15)
    same_decompressed = a == b

    print(f'--- {path.name} ({path.parent.parent.parent.name})')
    print(f'    parse {parsed:.1f}s  save {saved:.1f}s')
    print(f'    bytes equal          : {original == rewritten}')
    print(f'    uncompressed equal   : {same_decompressed} '
          f'(orig {len(a)} vs new {len(b)})')
    if not same_decompressed:
        first = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), None)
        print(f'    first differing byte : {first}')
    out.unlink(missing_ok=True)
    return same_decompressed


def main() -> int:
    targets = [Path(p) for p in sys.argv[1:]] or DEFAULT_TARGETS
    results = [check(t) for t in targets if t.exists()]
    print()
    print('ROUND-TRIP OK' if all(results) else 'ROUND-TRIP FAILED')
    return 0 if all(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
