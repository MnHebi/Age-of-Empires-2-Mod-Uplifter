"""Try to read every side-data file in a data directory and report failures."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import jsondata  # noqa: E402

DEFAULT = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)' / 'resources' / '_common' / 'dat')


def main() -> int:
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    print(f'{directory}\n')
    for path in sorted(directory.glob('*.json')):
        try:
            document, issues = jsondata.load_json(path)
        except Exception as error:  # noqa: BLE001 - reporting is the point
            print(f'  {path.name:<34} FAILED  {error}')
            _diagnose(path)
            continue
        kind = type(document).__name__
        size = len(document) if hasattr(document, '__len__') else ''
        print(f'  {path.name:<34} ok  {kind} {size} '
              f'{"issues=" + str(issues) if issues else ""}')
    return 0


def _diagnose(path: Path) -> None:
    text = path.read_text(encoding='utf-8-sig')
    print(f'      length={len(text)}')
    print(f'      head={text[:120]!r}')
    print(f'      tail={text[-120:]!r}')


if __name__ == '__main__':
    raise SystemExit(main())
