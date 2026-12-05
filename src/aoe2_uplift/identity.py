"""Stable identity keys used to line two ID spaces up across versions.

Patches insert and delete entries, so array positions are not stable. The
internal names the game itself uses (`ARCHR`, `KNGHT`, graphic names, tech
names) *are* stable for content that was not renamed, which makes them the
right anchor for reconstructing how one version's IDs map to another's.

Fields deliberately kept **out** of these keys, with the evidence:

* `language_dll_name` / `language_dll_creation` / `language_dll_help` - patches
  renumber string ids. Between the July 2024 and current data, 83 of the 1838
  units that kept their name changed `language_dll_name` (for example
  `DWOLF: 5553 -> 21316`). Using it as identity silently loses those matches.
* `hit_points` and other stats - balance changes are the whole point of a
  patch (`GALLY: 135 -> 125`).

`type` *is* used: it was unchanged for all 1838 same-named units across the
same span, and it separates same-named entries such as a unit from its corpse.
"""

from __future__ import annotations

from typing import Any


def _clean(value: Any) -> str:
    return value.strip().upper() if isinstance(value, str) else ''


def unit_key(unit: Any) -> tuple:
    if unit is None:
        return ('<empty>',)
    return (_clean(unit.name), unit.type)


def unit_name_key(unit: Any) -> tuple:
    """Name-only key, for callers that want the loosest possible match."""
    if unit is None:
        return ('<empty>',)
    return (_clean(unit.name),)


def graphic_key(graphic: Any) -> tuple:
    if graphic is None:
        return ('<empty>',)
    name = _clean(graphic.name)
    if not name:
        return (_clean(graphic.file_name),)
    return (name,)


def sound_key(sound: Any) -> tuple:
    """Sounds are identified by the files they play, not by their position.

    `Sound.id` mirrors the array index, so using it would make every sound
    match itself and hide insertions in the middle of the table.
    """
    files = tuple(_clean(item.filename) for item in sound.items)
    return (sound.play_delay, sound.cache_time, files)


def tech_key(tech: Any) -> tuple:
    return (_clean(tech.name),)


def effect_key(effect: Any) -> tuple:
    return (_clean(effect.name),)


def terrain_key(terrain: Any) -> tuple:
    return (_clean(terrain.name), terrain.name_2)


def unit_header_key(header: Any) -> tuple:
    """Legacy per-unit command table: only its position carries meaning."""
    return (header.exists,)


def civ_key(civ: Any) -> tuple:
    return (_clean(civ.name),)


KEY_FUNCTIONS: dict[str, Any] = {
    'unit': unit_key,
    'graphic': graphic_key,
    'sound': sound_key,
    'tech': tech_key,
    'effect': effect_key,
    'terrain': terrain_key,
    'unit_header': unit_header_key,
    'civ': civ_key,
}


def key_for(space: str, entry: Any) -> tuple:
    function = KEY_FUNCTIONS.get(space)
    if function is None:
        return (repr(entry),)
    return function(entry)


def describe_entry(space: str, entry: Any) -> str:
    """Short human label used in reports and the review UI."""
    if entry is None:
        return '<empty>'
    if space == 'unit':
        return f'{entry.name} #{entry.id}'
    if space == 'graphic':
        return f'{entry.name} <{entry.file_name}>'
    if space == 'sound':
        names = ', '.join(item.filename for item in entry.items[:2])
        return f'{entry.id}: {names}'
    if space == 'tech':
        return entry.name
    if space == 'effect':
        return entry.name
    if space == 'terrain':
        return entry.name or entry.name_2
    if space == 'civ':
        return entry.name
    if space == 'unit_header':
        return f'exists={entry.exists}'
    return repr(entry)[:60]
