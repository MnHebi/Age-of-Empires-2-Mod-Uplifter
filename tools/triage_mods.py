"""Measure several candidate mods at once, read only, and compare them.

    py -3.12 tools/triage_mods.py <candidate> [<candidate> ...]
    py -3.12 tools/triage_mods.py <candidate> --based-on <base data dir>
    py -3.12 tools/triage_mods.py <candidate> --based-on <candidate>=<base>
    py -3.12 tools/triage_mods.py <candidate> --bases-from <reference root>

Runs the equivalent of `describe`, `lineage`, `audit` and `verify` over each
candidate without a plan, an output, or a write anywhere inside a candidate,
and writes one JSON report plus one comparison table (see
`aoe2_uplift.triage`). `--bases-from` takes a folder of reference patch levels
- each immediate subdirectory holding a DAT is one - which is what makes the
"which patch was this built on" column and the base-agreement percentage
possible.

Parsing a DAT is the expensive part of every stage, so the measurements that
need it are cached under `data/cache/triage` keyed by file content: the second
run over the same mods does no parsing. `--refresh` ignores the cache.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import triage  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(triage.main())
