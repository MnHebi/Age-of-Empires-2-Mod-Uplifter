"""Dump every GenieClass dataclass and its fields, grouped by module.

This is the input to the hand-annotated ID-reference schema in
`src/aoe2_uplift/refs.py`: it shows exactly which scalar fields exist in the
DAT model so none are silently forgotten.
"""

import dataclasses
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))

MODULES = [
    'genieutils.unitheaders',
    'genieutils.task',
    'genieutils.civ',
    'genieutils.unit',
    'genieutils.effect',
    'genieutils.tech',
    'genieutils.graphic',
    'genieutils.sound',
    'genieutils.techtree',
    'genieutils.terrainrestriction',
    'genieutils.terrainblock',
    'genieutils.randommaps',
    'genieutils.playercolour',
]


def main() -> int:
    for module_name in MODULES:
        module = importlib.import_module(module_name)
        print(f'===== {module_name}')
        for name in dir(module):
            obj = getattr(module, name)
            if not dataclasses.is_dataclass(obj) or not isinstance(obj, type):
                continue
            if obj.__module__ != module_name:
                continue
            print(f'  class {name}')
            for field in dataclasses.fields(obj):
                print(f'    {field.name}: {field.type}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
