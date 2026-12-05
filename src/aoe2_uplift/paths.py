"""Default path discovery for local AoE2:DE installs, mods, and reference data.

Every default can be overridden via environment variables so scripts and tests
never embed machine-specific usernames, Steam IDs, or drive letters:

* ``AOE2_GAME_DATA`` — path to ``resources/_common/dat`` (or game root).
* ``AOE2_MODS_DIR`` — path to ``<profile>/mods`` (containing ``local/`` and
  ``subscribed/``).
* ``AOE2_REFERENCE_DIR`` — path to archived reference game versions (e.g.
  ``Pre-Chronicles/``).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_DAT_SUFFIX = Path('resources') / '_common' / 'dat'
_VDF_PATH_RE = re.compile(r'"path"\s+"([^"]+)"')


def _safe_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _safe_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _steam_library_roots() -> list[Path]:
    """Candidate Steam library folders on this machine, without hardcoding drives."""
    roots: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path) -> None:
        if path not in seen:
            seen.add(path)
            roots.append(path)

    steam_bases = [
        Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')) / 'Steam',
        Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')) / 'Steam',
    ]
    for steam_base in steam_bases:
        add(steam_base)
        vdf = steam_base / 'steamapps' / 'libraryfolders.vdf'
        if _safe_is_file(vdf):
            try:
                text = vdf.read_text(encoding='utf-8', errors='ignore')
            except OSError:
                text = ''
            for raw in _VDF_PATH_RE.findall(text):
                add(Path(raw.replace('\\\\', '\\')))

    for drive in 'CDEFGH':
        add(Path(f'{drive}:\\SteamLibrary'))
        add(Path(f'{drive}:\\Steam'))
    return roots


def game_install_dir() -> Path:
    """Locate the installed AoE2:DE root directory."""
    override = os.environ.get('AOE2_GAME_DATA') or os.environ.get('AOE2_GAME_DIR')
    if override:
        path = Path(override)
        if path.name.lower() == 'dat' and len(path.parents) >= 3:
            return path.parents[2]
        return path
    for root in _steam_library_roots():
        candidate = root / 'steamapps' / 'common' / 'AoE2DE'
        if _safe_is_file(candidate / _DAT_SUFFIX / 'empires2_x2_p1.dat'):
            return candidate
    return Path('AoE2DE')


def game_dat_dir() -> Path:
    """Locate the installed AoE2:DE ``resources/_common/dat`` directory."""
    override = os.environ.get('AOE2_GAME_DATA') or os.environ.get('AOE2_GAME_DIR')
    if override:
        path = Path(override)
        if _safe_is_file(path / 'empires2_x2_p1.dat') or path.name.lower() == 'dat':
            return path
        return path / _DAT_SUFFIX
    return game_install_dir() / _DAT_SUFFIX


def _mod_entry_count(mods_path: Path) -> int:
    total = 0
    for sub in ('local', 'subscribed'):
        folder = mods_path / sub
        if _safe_is_dir(folder):
            try:
                total += sum(1 for _ in folder.iterdir())
            except OSError:
                pass
    return total


def mods_dir() -> Path:
    """Locate the user's AoE2:DE ``<steam-profile>/mods`` directory."""
    override = os.environ.get('AOE2_MODS_DIR')
    if override:
        return Path(override)
    base = Path.home() / 'Games' / 'Age of Empires 2 DE'
    if _safe_is_dir(base):
        try:
            children = list(base.iterdir())
        except OSError:
            children = []
        profiles = [
            child for child in children
            if _safe_is_dir(child) and child.name.isdigit()
            and _safe_is_dir(child / 'mods')
        ]
        if profiles:
            # Prefer non-'0' Steam profiles that actually contain mods; '0' is
            # AoE2:DE's empty offline placeholder profile.
            profiles.sort(
                key=lambda p: (p.name != '0', _mod_entry_count(p / 'mods'), p.name),
                reverse=True,
            )
            return profiles[0] / 'mods'
    return base / 'mods'


def local_mods_dir() -> Path:
    """Locate the user's ``mods/local`` directory."""
    return mods_dir() / 'local'


def subscribed_mods_dir() -> Path:
    """Locate the user's ``mods/subscribed`` directory."""
    return mods_dir() / 'subscribed'


def reference_data_dir() -> Path:
    """Locate the sibling archived reference-data directory (e.g. Pre-Chronicles)."""
    override = os.environ.get('AOE2_REFERENCE_DIR')
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / 'Age of Empires 2 Reference Data'


def default_base_dir() -> Path:
    """Default ``--based-on`` directory (Pre-Chronicles reference capture)."""
    return reference_data_dir() / 'Pre-Chronicles'
