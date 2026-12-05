"""Parse an uplifted DAT stage by stage to find where the write desyncs."""

import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from genieutils.common import ByteHandler  # noqa: E402
from genieutils.civ import Civ  # noqa: E402
from genieutils.effect import Effect  # noqa: E402
from genieutils.graphic import Graphic  # noqa: E402
from genieutils.playercolour import PlayerColour  # noqa: E402
from genieutils.randommaps import RandomMaps  # noqa: E402
from genieutils.sound import Sound  # noqa: E402
from genieutils.tech import Tech  # noqa: E402
from genieutils.techtree import TechTree  # noqa: E402
from genieutils.terrainblock import TerrainBlock  # noqa: E402
from genieutils.terrainrestriction import TerrainRestriction  # noqa: E402
from genieutils.unitheaders import UnitHeaders  # noqa: E402
from genieutils.versions import Version  # noqa: E402

OUT = ROOT / 'data' / 'out' / 'raw-datamod-uplift' / 'resources' / '_common' / 'dat'


def main() -> int:
    path = OUT / 'empires2_x2_p1.dat'
    data = zlib.decompress(path.read_bytes(), wbits=-15)
    content = ByteHandler(memoryview(data))
    print(f'decompressed {len(data):,} bytes')

    try:
        version = content.read_string(8)
        content.version = Version(version)
        print(f'version={version!r} offset={content.offset}')

        tr_size = content.read_int_16()
        terrains_used = content.read_int_16()
        print(f'terrain_restrictions={tr_size} terrains_used={terrains_used}')
        content.read_int_32_array(tr_size)
        content.read_int_32_array(tr_size)
        content.read_class_array_with_param(TerrainRestriction, tr_size,
                                            terrains_used)
        print(f'  after terrain_restrictions offset={content.offset}')

        colours = content.read_int_16()
        content.read_class_array(PlayerColour, colours)
        print(f'player_colours={colours} offset={content.offset}')

        sounds = content.read_int_16()
        content.read_class_array(Sound, sounds)
        print(f'sounds={sounds} offset={content.offset}')

        graphics = content.read_int_16()
        pointers = content.read_int_32_array(graphics)
        print(f'graphics={graphics} nonzero_pointers={sum(1 for p in pointers if p)} '
              f'offset={content.offset}')
        for index in range(graphics):
            if not pointers[index]:
                continue
            try:
                Graphic.from_bytes(content)
            except Exception as error:  # noqa: BLE001
                print(f'  FAILED at graphic index {index} offset='
                      f'{content.offset}: {error}')
                return 1
        print(f'  all graphics read, offset={content.offset}')

        content.read_class(TerrainBlock)
        print(f'terrain_block offset={content.offset}')
        content.read_class(RandomMaps)
        print(f'random_maps offset={content.offset}')

        effects = content.read_int_32()
        content.read_class_array(Effect, effects)
        print(f'effects={effects} offset={content.offset}')

        headers = content.read_int_32()
        content.read_class_array(UnitHeaders, headers)
        print(f'unit_headers={headers} offset={content.offset}')

        civs = content.read_int_16()
        print(f'civs={civs}')
        for index in range(civs):
            try:
                Civ.from_bytes(content)
            except Exception as error:  # noqa: BLE001
                print(f'  FAILED at civ index {index} offset={content.offset}: {error}')
                return 1
        print(f'  all civs read, offset={content.offset}')

        techs = content.read_int_16()
        content.read_class_array(Tech, techs)
        print(f'techs={techs} offset={content.offset}')
        content.read_int_32_array(7)
        content.read_class(TechTree)
        print(f'tech_tree offset={content.offset}')
    except Exception as error:  # noqa: BLE001
        print(f'FAILED at offset {content.offset}: {error}')
        return 1

    print(f'\nparsed to the end: {content.offset:,} / {len(data):,}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
