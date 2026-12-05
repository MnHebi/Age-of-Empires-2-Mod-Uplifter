"""Do the mod's widgetui JSON files carry DAT IDs that a lift would have to remap?"""

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: F401,E402
from aoe2_uplift import jsondata  # noqa: E402

MOD = (_paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)')


def main() -> int:
    folder = MOD / 'widgetui'
    for path in sorted(folder.glob('*.json')):
        document, issues = jsondata.load_json(path)
        counts = jsondata.audit_keys(document)
        interesting = {key: value for key, value in counts.items()
                       if any(word in key.lower() for word in
                              ('id', 'unit', 'tech', 'graphic', 'object'))}
        print(f'== {path.name}  ({path.stat().st_size:,} bytes)')
        if issues:
            print(f'   issues: {issues}')
        print(f'   numeric keys: {len(counts)}')
        top = Counter(interesting).most_common(12)
        for key, count in top:
            print(f'     {key:<34} x{count}')
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
