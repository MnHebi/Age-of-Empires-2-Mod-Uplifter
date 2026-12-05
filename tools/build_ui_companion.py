"""Build the standalone GUI-companion mod for the uplifted Rome at War data.

Usage:
    py -3.12 tools/build_ui_companion.py [output dir] [--version V] [--title T]
                                        [--description D] [--author A]

`--title` matters because the installed mod's identity is its folder and its
Title: rebuilding without it resets the Title to this script's default while
the folder keeps the name the game's mod list already knows. `--description`
and `--author` do the same for the Description and Author, which are the mod
author's own values rather than something this script should generate.

Why this mod exists at all: a data mod cannot deliver `widgetui/`. The game
activates a dataset mod when a game is created, but the GUI markup is read from
the *enabled* mods at startup, and the Rome at War graphics mods ship their own
copies of the same four files. Everything the panels need therefore has to be
merged into one ordinary (non-dataset) mod that outranks those copies.

Sources, in the order they are applied on top of the installed game:

* the official datamod - its icons.json remaps Rome at War's own techs,
  buildings and units;
* the two graphics mods - their `widgetui/textures/**` artwork is referenced by
  this mod's materials, and they ship the same stale JSON we are replacing.

`RaW gfx fix` is deliberately **not** a source. Its widgetui files are the
graphics mod's own copies plus five icon patches by a third party, and its
`.wem` sounds are re-authored files whose names the graphics mod already
provides; the mod team's files are the ones this build follows. What dropping
it costs is measured in `data/gfx-analysis/gfx_fix_removal_impact.py`.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import paths, widgetui  # noqa: E402

GAME = paths.game_dat_dir()
LOCAL = paths.local_mods_dir()
SUBSCRIBED = paths.subscribed_mods_dir()

DATAMOD = SUBSCRIBED / '94764_Rome at War Datamod (Official Version)'
GRAPHICS = [
    LOCAL / '170036_Rome at War Graphics - Part 1 of 2 (Official Datamod also required)',
    LOCAL / '170037_Rome at War Graphics - Part 2 of 2 (Official Datamod also required)',
]

TITLE = 'Rome at War Datamod (uplift UI)'


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 \
        else ROOT / 'test-mods' / 'ui-companion'
    version = None
    if '--version' in sys.argv:
        version = sys.argv[sys.argv.index('--version') + 1]
    title = TITLE
    if '--title' in sys.argv:
        title = sys.argv[sys.argv.index('--title') + 1]
    description = (
        'Merged GUI layer for the uplifted Rome at War datamod, generated '
        'by aoe2-uplift. Contains only widgetui JSON: the game\'s own '
        'widgetui with the datamod\'s icon remaps and the graphics mods\' '
        'own widgetui merged in. Enable it above the Rome at War Graphics '
        'mods.')
    if '--description' in sys.argv:
        description = sys.argv[sys.argv.index('--description') + 1]
    author = None
    if '--author' in sys.argv:
        author = sys.argv[sys.argv.index('--author') + 1]
    materials_mode = 'merged'
    if '--materials-mode' in sys.argv:
        materials_mode = sys.argv[sys.argv.index('--materials-mode') + 1]

    overlays = [DATAMOD] + [path for path in GRAPHICS if path.is_dir()]
    print('GUI sources (later wins, the game\'s own file supplies the rest):')
    for path in overlays:
        shipped = sorted(
            p.name for p in (path / 'widgetui').glob('*.json')) if (path / 'widgetui').is_dir() else []
        print(f'  {path.name}: {", ".join(shipped) or "none"}')

    result = widgetui.build_ui_mod(
        GAME, out, overlays, title, author=author, version=version,
        description=description, materials_mode=materials_mode)
    print()
    print('merged GUI layer:')
    print(result.summary())
    print()
    print(f'output: {out}')
    return 0 if not result.problems else 1


if __name__ == '__main__':
    raise SystemExit(main())
