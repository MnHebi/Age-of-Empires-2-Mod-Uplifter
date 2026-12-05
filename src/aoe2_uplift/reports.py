"""Where a build's diagnostics live.

`uplift-report.json` and `migration-report.json` are for the person running the
uplift: they record the plan, every placement decision, and the absolute paths
the build was made from. That makes them worthless to a player and, because
they name those paths, unwanted in anything that gets distributed - so a build
writes them *beside* the mod tree, never inside it:

    test-mods/raw-datamod-uplift/           the mod, and only the mod
    test-mods/raw-datamod-uplift.reports/   uplift-report.json, migration-report.json

`apply --report-out <dir>` overrides the location.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

#: Suffix of the directory a build's diagnostics go in.
REPORT_SUFFIX: Final = '.reports'

#: The reports a build writes, and the file names they keep.
UPLIFT_REPORT: Final = 'uplift-report.json'
MIGRATION_REPORT: Final = 'migration-report.json'


def reports_dir(mod_dir: Path | str,
                override: Path | str | None = None) -> Path:
    """The directory a build's diagnostics belong in."""
    if override:
        return Path(override)
    mod_dir = Path(mod_dir)
    return mod_dir.with_name(mod_dir.name + REPORT_SUFFIX)


def report_path(mod_dir: Path | str, name: str,
                override: Path | str | None = None) -> Path:
    """Where one named report for `mod_dir` goes."""
    return reports_dir(mod_dir, override) / name
