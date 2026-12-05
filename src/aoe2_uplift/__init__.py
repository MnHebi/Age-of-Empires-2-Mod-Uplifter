"""aoe2-uplift: move AoE2 DE data mods forward across patches and expansions.

The package vendors the `genieutils` DAT reader/writer under `tools/vendor`;
importing this package makes it importable.
"""

import sys
from pathlib import Path

__all__ = ['__version__']

__version__ = '0.1.0'

_VENDOR = Path(__file__).resolve().parents[2] / 'tools' / 'vendor'
if _VENDOR.is_dir() and str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))
