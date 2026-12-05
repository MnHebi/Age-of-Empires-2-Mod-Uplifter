"""Run the aoe2-uplift CLI straight from a checkout.

    py -3.12 tools/uplift.py describe <path>
    py -3.12 tools/uplift.py apply <source> <target> -o <outdir>
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from aoe2_uplift.cli import main  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(main())
