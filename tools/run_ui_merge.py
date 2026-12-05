"""Run just the GUI-layer merge against an existing build (no DAT rebuild)."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import paths, reports, widgetui  # noqa: E402

GAME = paths.game_dat_dir()
LOCAL = paths.local_mods_dir()
GRAPHICS = [
    LOCAL / '170036_Rome at War Graphics - Part 1 of 2 (Official Datamod also required)',
    LOCAL / '170037_Rome at War Graphics - Part 2 of 2 (Official Datamod also required)',
]
GFX_FIX = LOCAL / 'RaW gfx fix'
DATAMOD = paths.subscribed_mods_dir() / '94764_Rome at War Datamod (Official Version)'


def main():
    build = Path(sys.argv[1]) if len(sys.argv) > 1 else \
        ROOT / 'test-mods' / 'raw-datamod-uplift'
    overlays = [DATAMOD] + [path for path in GRAPHICS if path.is_dir()]
    if GFX_FIX.is_dir():
        overlays.append(GFX_FIX)
    print('overlay sources (later wins):')
    for path in overlays:
        print(f'  {path.name}: '
              f'{len(list((path / "widgetui").glob("*.json")))} widgetui files')

    result = widgetui.build_ui_layer(GAME, build, overlays)
    print()
    print('merged GUI layer:')
    print(result.summary())

    report_path = reports.report_path(build, reports.UPLIFT_REPORT)
    if report_path.is_file():
        document = json.loads(report_path.read_text(encoding='utf-8'))
        document['gui_layer'] = {
            'written': result.written,
            'skipped': result.skipped,
            'detail': result.detail,
            'problems': result.problems,
        }
        report_path.write_text(json.dumps(document, indent=2) + '\n',
                               encoding='utf-8')
        print(f'\nupdated {report_path}')
    return 0 if not result.problems else 1


if __name__ == '__main__':
    raise SystemExit(main())
