"""Reading a scenario body: payload discovery and the tile layer decoder."""

import struct
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import scenario  # noqa: E402


def build_body(width: int, height: int, record_size: int = 7,
               terrain_position: int = 1) -> bytes:
    """A scenario body with a recognisable map: grass, water, forest bands.

    The data around the map is deliberately *not* periodic - in a real scenario
    it is player data and unit records - so the map is the only region with a
    strong byte period, exactly as in the files this reader was built against.
    """
    def noise(count: int, seed: int = 12345) -> bytes:
        out = bytearray()
        value = seed
        for _ in range(count):
            value = (value * 1103515245 + 12345) & 0x7FFFFFFF
            out.append((value >> 16) & 0xFF)
        return bytes(out)

    header = struct.pack('<i', 0) + struct.pack('<f', 1.47) + bytes(64)
    filler = noise(3000)
    records = bytearray()
    for index in range(width * height):
        record = bytearray([255] * record_size)
        record[2] = 0
        record[3] = 0
        record[terrain_position] = (index // (width * 2)) % 3
        records += record
    return header + filler + bytes(records) + noise(3000, 999)


def build_scenario(body: bytes) -> bytes:
    return b'1.57' + struct.pack('<i', 0) + zlib.compress(body)[2:-4]


class PayloadTest(unittest.TestCase):
    def test_a_deflated_scenario_payload_is_found(self):
        body = build_body(60, 60)
        scenario_file = b'1.57' + bytes(124) + zlib.compress(body)[2:-4]
        payloads = scenario.find_payloads(scenario_file)
        self.assertEqual(len(payloads), 1)
        offset, version, inflated = payloads[0]
        self.assertAlmostEqual(version, 1.47, places=2)
        self.assertEqual(inflated, body)


class TileLayerTest(unittest.TestCase):
    def test_the_map_is_found_and_decoded(self):
        body = build_body(60, 60)
        layer = scenario.decode_tile_layer(body)
        self.assertIsNotNone(layer)
        self.assertEqual(layer.record_size, 7)
        # The region's edges are found to within a record or two; what matters is
        # that the map is found and its terrain ids are the fixture's.
        self.assertLess(abs(layer.tiles - 3600), 60)
        # The ids that cover the map are the fixture's; anything else is stray
        # bytes picked up at the region's edge, which the tool reports apart.
        self.assertEqual([terrain_id for terrain_id, _ in layer.terrain_ids()], [0, 1, 2])
        self.assertLess(layer.stray_tiles(), layer.tiles * 0.02)
        counts = dict(layer.terrain_ids())
        for terrain_id in (0, 1, 2):        # the fixture's three bands
            self.assertGreaterEqual(counts[terrain_id], 1100)

    def test_a_body_without_a_map_is_rejected(self):
        noise = bytes((index * 37 + index // 7) % 251 for index in range(200000))
        self.assertIsNone(scenario.decode_tile_layer(noise))

    def test_foreign_records_beside_the_map_do_not_break_it(self):
        body = build_body(60, 60)
        marker = bytearray([255] * 7)
        marker[1] = 250          # a record-shaped run of other data
        body_with_junk = body[:4 + 68] + bytes(marker) + body[4 + 68:]
        layer = scenario.decode_tile_layer(body_with_junk)
        self.assertIsNotNone(layer)
        self.assertGreaterEqual(layer.tiles, 3500)   # essentially the whole map
        for terrain_id in layer.histogram:
            self.assertLessEqual(terrain_id, scenario.MAX_TERRAIN_ID)


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
