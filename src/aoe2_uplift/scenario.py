"""Read the tile layers out of an AoE2 DE scenario or campaign file.

Why this exists: whether a map depends on terrain ids the *mod* introduced
(rather than the ones the current game ships) is a question about the map, not
about the DAT, and nothing else in the tool can answer it. It decides whether a
mod-authored terrain slot may be dropped when a mod is lifted onto a newer
patch.

The formats, as measured from real files (two user scenarios, a campaign from
the workshop, and the game's own `0_E3_Scenario`):

* a `.aoe2scenario` is a small plain header followed by one **raw-deflate**
  stream (no zlib/gzip wrapper) holding the scenario body;
* a `.aoe2campaign` is `"2.00"`, the chapter count, the chapter ids, the
  campaign name, then one such stream per mission;
* the inflated body starts with `int32`, the format version as a float, player
  data and per-player AI scripts, and somewhere in it sits the map;
* the map is stored as a **fixed-size record per tile** (7 bytes in every file
  measured so far), not as one byte per tile, with the terrain id in one of the
  record's byte positions and sentinel values (255 / 0) in the others. That is
  why a byte-per-tile search finds nothing.

The tile records are found by autocorrelation (the map is the only long stretch
of the body with a strong byte period), which also yields the record size; the
position holding the terrain id is the one whose values look like ids.
"""

from __future__ import annotations

import os
import struct
import zlib
from collections import Counter
from dataclasses import dataclass, field

#: Record sizes worth trying when hunting for the map.
RECORD_SIZES = tuple(range(2, 17))

#: A terrain id is a small number; sentinels in these records are 0 and 255.
MAX_TERRAIN_ID = 200


def inflate(data: bytes, offset: int) -> bytes:
    """Inflate the raw-deflate stream that starts at `offset`."""
    engine = zlib.decompressobj(-15)
    out = bytearray()
    view = memoryview(data)
    position = offset
    while position < len(data) and not engine.eof:
        chunk = view[position:position + 65536]
        out += engine.decompress(chunk)
        position += len(chunk)
    out += engine.flush()
    return bytes(out)


def find_payloads(data: bytes) -> list[tuple[int, float, bytes]]:
    """Every scenario body in the file, as (offset, version, body)."""
    payloads = []
    view = memoryview(data)
    for offset in range(8, len(data) - 64):
        try:
            head = zlib.decompressobj(-15).decompress(view[offset:offset + 4096], 4096)
        except Exception:
            continue
        if len(head) < 8:
            continue
        version = struct.unpack_from('<f', head, 4)[0]
        if 1.0 <= version <= 2.0:
            payloads.append((offset, version, inflate(data, offset)))
    return payloads


def _correlation(body: bytes, start: int, size: int, lag: int) -> float:
    segment = body[start:start + size]
    if len(segment) <= lag:
        return 0.0
    same = sum(1 for index in range(len(segment) - lag)
               if segment[index] == segment[index + lag])
    return same / (len(segment) - lag)


def _find_period(body: bytes) -> tuple[float, int, int]:
    """The strongest byte period in the body, with where it was seen."""
    best = (0.0, 0, 0)
    window = min(20_000, max(2_000, len(body) // 5))
    step = max(2_000, len(body) // 40)
    for probe in range(1_000, max(1_001, len(body) - window), step):
        segment = body[probe:probe + window]
        for lag in RECORD_SIZES:
            same = sum(1 for index in range(0, len(segment) - lag, 3)
                       if segment[index] == segment[index + lag])
            score = same / max(1, len(range(0, len(segment) - lag, 3)))
            if score > best[0]:
                best = (score, lag, probe)
    return best


def _extent(body: bytes, probe: int, lag: int,
            threshold: float = 0.8) -> tuple[int, int]:
    """Byte-exact bounds of the periodic region around `probe`."""
    def periodic(start: int) -> bool:
        return _correlation(body, start, 400, lag) > threshold

    start = probe
    while start > 0 and periodic(start - 100):
        start -= 100
    while start < len(body) and not periodic(start):
        start += 1
    end = probe
    while end < len(body) - 500 and periodic(end):
        end += 100
    while end > start and not periodic(end - 100):
        end -= 1
    return start, end


@dataclass
class TileLayer:
    """One map's terrain, decoded from a scenario body."""

    width: int | None
    height: int | None
    tiles: int
    record_size: int
    terrain_position: int
    start: int
    end: int
    histogram: Counter = field(default_factory=Counter)
    terrain: list[int] = field(default_factory=list)

    #: Share of tiles an id must reach to count as map terrain rather than as a
    #: stray byte caught at the region's edge (a record or two of neighbouring
    #: data can overlap the periodic region).
    STRAY_SHARE = 0.005

    def terrain_ids(self) -> list[tuple[int, int]]:
        """(id, tiles) for the ids that really cover the map."""
        return [(terrain_id, count) for terrain_id, count in self.histogram.most_common()
                if count / max(1, self.tiles) >= self.STRAY_SHARE]

    def stray_tiles(self) -> int:
        return sum(count for terrain_id, count in self.histogram.items()
                   if count / max(1, self.tiles) < self.STRAY_SHARE)

    def summary(self, names: list[str] | None = None) -> str:
        size = (f"{self.width}x{self.height}" if self.width
                else f"{self.tiles} tiles (no tidy factor pair)")
        lines = [f'  map {size}, {self.tiles} tiles, {self.record_size}-byte records '
                 f'at {self.start}..{self.end} (terrain in byte {self.terrain_position})']
        main = self.terrain_ids()
        lines.append(f'    {len(main)} terrain ids used:')
        for terrain_id, count in main[:18]:
            share = count / max(1, self.tiles) * 100
            name = ''
            if names is not None:
                name = (repr(names[terrain_id]) if terrain_id < len(names)
                        else '<not in this data set>')
            lines.append(f'      id {terrain_id:>3}  {count:>7} tiles ({share:5.1f}%)  {name}')
        strays = self.stray_tiles()
        if strays:
            lines.append(f'    plus {strays} tiles ('
                         f'{strays / max(1, self.tiles) * 100:.2f}%) in ids that are '
                         f'below {self.STRAY_SHARE * 100:.1f}% - edge noise, not map terrain')
        return '\n'.join(lines)


def _factor(width_from: int, tiles: int) -> tuple[int, int] | None:
    best = None
    for width in range(24, 481):
        if tiles % width:
            continue
        height = tiles // width
        if not (24 <= height <= 480):
            continue
        score = abs(width - height)
        if best is None or score < best[0]:
            best = (score, width, height)
    return (best[1], best[2]) if best else None


def decode_tile_layer(body: bytes, minimum_correlation: float = 0.9) -> TileLayer | None:
    """Find the map inside a scenario body and decode its terrain ids."""
    score, lag, probe = _find_period(body)
    if score < minimum_correlation:
        return None
    start, end = _extent(body, probe, lag)
    # The region must divide into whole records; trim any trailing partial one.
    length = (end - start) // lag * lag
    end = start + length
    tiles = length // lag
    if tiles < 100:
        return None

    positions = [Counter() for _ in range(lag)]
    for index in range(tiles):
        record = body[start + index * lag:start + (index + 1) * lag]
        for byte, value in enumerate(record):
            positions[byte][value] += 1
    # The terrain id is the column that looks like a set of ids: mostly small
    # numbers, more than one of them, and not one of the 0/255 sentinel columns
    # that make up the rest of the record. A handful of stray bytes can sit in
    # the region's edges, so judge by share rather than by the maximum.
    scores = []
    for byte, counter in enumerate(positions):
        small = sum(count for value, count in counter.items()
                    if value <= MAX_TERRAIN_ID) / tiles
        top_value, top_count = counter.most_common(1)[0]
        sentinel = top_value in (0, 255) and top_count / tiles >= 0.95
        if small >= 0.985 and len(counter) > 1 and not sentinel:
            scores.append((len(counter), small, byte))
    if not scores:
        return None
    scores.sort(reverse=True)
    terrain_position = scores[0][2]
    terrain = [body[start + index * lag + terrain_position] for index in range(tiles)]
    # The periodic region can start or end a record or two inside neighbouring
    # data, which shows up as a handful of out-of-range ids at the edges. Trim
    # those rather than reporting them as terrain.
    first, last = 0, len(terrain)
    while first < last and terrain[first] > MAX_TERRAIN_ID:
        first += 1
    while last > first and terrain[last - 1] > MAX_TERRAIN_ID:
        last -= 1
    terrain = terrain[first:last]
    start += first * lag
    end = start + len(terrain) * lag
    tiles = len(terrain)
    factors = _factor(24, tiles)
    return TileLayer(
        width=factors[0] if factors else None,
        height=factors[1] if factors else None,
        tiles=tiles,
        record_size=lag,
        terrain_position=terrain_position,
        start=start,
        end=end,
        histogram=Counter(terrain),
        terrain=terrain,
    )


def layers_of(path: str | 'os.PathLike[str]') -> list[tuple[int, float, TileLayer]]:
    """Every map in a scenario or campaign file: (stream offset, version, layer)."""
    with open(path, 'rb') as handle:
        data = handle.read()
    found = []
    for offset, version, body in find_payloads(data):
        layer = decode_tile_layer(body)
        if layer is not None:
            found.append((offset, version, layer))
    return found
