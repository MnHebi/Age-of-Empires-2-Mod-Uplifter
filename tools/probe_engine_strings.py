"""Which civ-related files does the game executable actually reference?"""

import sys
from pathlib import Path
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

EXE = (_paths.game_install_dir() / 'AoE2DE_s.exe')

CANDIDATES = [
    b'civilizations.json',
    b'civTechTrees.json',
    b'CivTechTrees',
    b'name_string_id',
    b'tech_tree_name',
    b'data_name',
    b'internal_name',
    b'tech_tree_description_string_id',
    b'LOCSTRINGID',
    b'VALUE FOR LOCSTRINGID',
    b'key-value-modded-strings',
    b'key-value-strings',
    b'futuravailableunits.json',
    b'objreplacement.json',
    b'selection_group_def.json',
    b'eras.json',
    b'hotkeys.json',
]


def main() -> int:
    data = EXE.read_bytes()
    print(f'{EXE.name}: {len(data):,} bytes\n')
    for needle in CANDIDATES:
        count = data.count(needle)
        offsets = []
        start = data.find(needle)
        while start != -1 and len(offsets) < 3:
            window = data[max(0, start - 40):start + 60]
            printable = ''.join(chr(byte) if 32 <= byte < 127 else '.'
                                for byte in window)
            offsets.append(printable)
            start = data.find(needle, start + 1)
        print(f'{needle.decode():<34} occurrences={count}')
        for text in offsets:
            print(f'    ...{text}...')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
