"""Show which unit fields are stable between patch levels and which are not."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.dataset import Dataset  # noqa: E402

REFERENCE = _paths.reference_data_dir()
PRE = REFERENCE / 'Pre-Chronicles' / 'resources' / '_common' / 'dat'
NOW = _paths.game_dat_dir()


def main() -> int:
    pre = Dataset.load(PRE).dat
    now = Dataset.load(NOW).dat
    print(f'pre units={len(pre.civs[0].units)}  now units={len(now.civs[0].units)}\n')

    fields = ('name', 'language_dll_name', 'language_dll_creation', 'type',
              'class_', 'hit_points', 'language_dll_help')
    same_name = 0
    differing: dict[str, int] = {field: 0 for field in fields}
    examples: dict[str, list[str]] = {field: [] for field in fields}

    limit = min(len(pre.civs[0].units), len(now.civs[0].units))
    for index in range(limit):
        old_unit = pre.civs[0].units[index]
        new_unit = now.civs[0].units[index]
        if old_unit is None or new_unit is None:
            continue
        if _norm(old_unit.name) != _norm(new_unit.name):
            continue
        same_name += 1
        for field in fields:
            old_value = getattr(old_unit, field, None)
            new_value = getattr(new_unit, field, None)
            if field == 'name':
                continue
            if old_value != new_value:
                differing[field] += 1
                if len(examples[field]) < 3:
                    examples[field].append(
                        f'{old_unit.name}: {old_value!r} -> {new_value!r}')

    print(f'{same_name} unit ids hold the same name in both versions\n')
    print(f'{"field":<24} {"changed":>8} / {same_name}')
    for field in fields:
        if field == 'name':
            continue
        print(f'{field:<24} {differing[field]:>8}   {examples[field]}')
    return 0


def _norm(value: str) -> str:
    return value.strip().upper() if isinstance(value, str) else ''


if __name__ == '__main__':
    raise SystemExit(main())
