# HANDOFF — aoe2-uplift (Rome at War / generic AoE2 DE data-mod uplift)

Written at the end of a long working session. Everything below is either
verified from data or explicitly marked as inferred. Read
`README.md` first for the tool's own documentation; this file is the state of
play, the findings that are expensive to rediscover, and what is still open.

## 1. What exists

`<repo-root>` — a Python 3.12 tool that
moves an AoE2 DE **data mod** forward onto a newer patch/DLC, with the author
deciding where each unit lands.

```
src/aoe2_uplift/
  spaces.py           ID spaces; which arrays are ID-indexed, which can be empty,
                      which may not be mixed (terrain_restrictions)
  refs.py             every declared ID reference in the DAT + the audit
  effect_commands.py  effect-command parameter roles, per command type
  identity.py         stable identity keys per space (and the evidence for what
                      must NOT be a key)
  lineage.py          identity alignment -> old id -> new id mapping
  plan.py             policies + per-id overrides; the author's document
  uplift.py           the apply engine (permute/overlay, self-index, neutralise)
  jsondata.py         JSON side data: tolerant read, repair, ID remap, layout
                      conversion, civ tech-tree/name realignment, schemas
  tolerant_json.py    JSON reader that accepts what the game accepts, plus the
                      bounded repair for files that are worse than that
  resources.py        carries the mod's non-DAT payload (strings, history) -
                      without it a mod ships data and no names
  widgetui.py         merges a mod's GUI layer over the game's (not replace)
  scenario.py         reads .aoe2scenario/.aoe2campaign, to establish which
                      terrain ids a shipped map actually uses
  reports.py          where a build's diagnostics go (beside the mod, never in)
  verify.py           structural checks on a DAT
  migration.py        held/dropped classification + machine-readable report
  reach.py            inbound-reference indexes (who points at an id)
  review.py           local web page where the author decides placements
  cli.py              command line
tools/
  uplift.py           run the CLI from a checkout
  install-test-mod.ps1  first install of a test mod (manifest, never overwrites)
  update-test-mod.ps1   update ONE installed mod in place (manifest-driven)
  build_ui_companion.py build just the GUI companion mod (no DAT rebuild)
  compare_versions.py   what actually moved between two patch levels
  run_ui_merge.py       re-run only the GUI merge (no DAT rebuild)
  rebuild_migration_report.py  re-run only the migration analysis
  triage_mods.py       measure several candidate mods at once (JSON + table)
  validate_build.py    the publish gate: named checks over a built or installed mod
  probe_patch_content.py  what a build lost that the patch it lifted onto has
  probe_triage_readonly.py  prove a triage run touched no candidate
  probe_*.py          44 diagnostics; each documents a finding, see section 4
  vendor/genieutils/  vendored DAT reader/writer (round-trips the real 12 MB DAT
                      byte-exactly at the uncompressed level)
tests/                164 tests, `py -3.12 -m unittest discover -s tests -t .`
test-mods/raw-datamod-uplift/   the data-mod build (130 files)
test-mods/ui-companion/         the GUI build (4 merged JSON + info.json)
data/                 scratch, outputs, install/update manifests, trash
```

## 2. Current state

**Two mods, both installed and confirmed working in game.**

| mod | installed folder | title |
| --- | --- | --- |
| dataset mod | `...\mods\local\raw-datamod-uplifted` | `raw-datamod-uplifted 2026-09-26.29` |
| UI companion (regular mod, no DAT) | `...\mods\local\raw-gui-uplifted` | `raw-gui-uplifted 2026-09-26.15` |

Both folders were renamed on 2026-09-26 from `aoe2-uplift_raw-datamod_smoketest_v4_20260926`
and `aoe2-uplift_ui-companion`, and their Titles/Descriptions followed. The
folder name is the mod's identity for a local mod, so the rename also rewrote
the two `Path` entries in `...\<steam-id>\mods\mod-status.json` (the
game's enabled/priority list); nothing else in that file changed, and copies of
it as it was before the rename and before the cached-Title refresh are in
`data/trash/mod-status-before-rename-20260926.json` and
`data/trash/mod-status-before-title-refresh-20260926.json`.

Titles are `<name> <build version>`. The Descriptions are the user's own
wording, supplied per build rather than generated:

```powershell
--mod-description    "Rome at War datamod upgraded to The Viking Sagas with in-development AoE2 Mod Uplift Tool"
--ui-mod-description "Fixes Rome at War GUI so the mod functions properly in The Viking Sagas, made with in-development AoE2 Mod Uplift Tool"
```

The generated *default* description names no file-system path either, and the
install script never appends to a Description — the version lives in the Title.
The build's provenance (source, target, plan, every path involved) is in
`uplift-report.json` and `migration-report.json`, not in the mod blurb — and
those two now live in a sibling folder, `test-mods/raw-datamod-uplift.reports/`,
so the mod tree itself is only what ships (128 files: `info.json` + `resources/`).

Confirmed in game by the user: civilisation names, tech trees, civ content and
the terrain change; and on the *previous* companion build the GUI merge —
tech-tree bleed, black-box icons and the literal `<b>` markup were all fixed.
The current companion is the same code path with `RaW gfx fix` dropped as a
source, so section 5 lists what is worth re-checking.

* builds: `test-mods/raw-datamod-uplift` (130 files, and deliberately **no**
  `widgetui/`) plus `test-mods/ui-companion` (6 files).
* one mod per role, updated in place — never a new folder per version.
* three obsolete test builds were moved to `data/trash/deleted-test-mods/`
  (recoverable; not purged).

### Commands

The GUI layer cannot ride in the data mod (section 4), so one `apply` writes
both mods: `--no-ui-layer` keeps `widgetui/` out of the data mod, and
`--ui-mod-out` writes it as its own regular mod.

```powershell
# full rebuild of both mods, about 170 s (DAT parsing dominates)
py -3.12 tools/uplift.py apply `
  "%USERPROFILE%\Games\Age of Empires 2 DE\<steam-id>\mods\subscribed\94764_Rome at War Datamod (Official Version)\resources\_common\dat" `
  "<AoE2DE>\resources\_common\dat" `
  --based-on "<reference-data>\Pre-Chronicles\resources\_common\dat" `
  --plan "data/out/plan-follow-game.json" `
  -o "test-mods/raw-datamod-uplift" `
  --mod-title "raw-datamod-uplifted" --mod-version 2026-09-26.15 `
  --mod-description "Rome at War datamod upgraded to The Viking Sagas with in-development AoE2 Mod Uplift Tool" `
  --no-ui-layer `
  --ui-mod-out "test-mods/ui-companion" `
  --ui-mod-title "raw-gui-uplifted" --ui-mod-version 2026-09-26.4 `
  --ui-mod-description "Fixes Rome at War GUI so the mod functions properly in The Viking Sagas, made with in-development AoE2 Mod Uplift Tool" `
  --ui-from "%USERPROFILE%\Games\Age of Empires 2 DE\<steam-id>\mods\local\170036_Rome at War Graphics - Part 1 of 2 (Official Datamod also required);%USERPROFILE%\Games\Age of Empires 2 DE\<steam-id>\mods\local\170037_Rome at War Graphics - Part 2 of 2 (Official Datamod also required)" `
  --force
```

Then push each build into its installed folder in place (never a new folder):

```powershell
& tools/update-test-mod.ps1 -Source "test-mods/raw-datamod-uplift" `
  -Destination "%USERPROFILE%\Games\Age of Empires 2 DE\<steam-id>\mods\local\raw-datamod-uplifted" `
  -PreviousManifest "data\out\update-manifest-raw-datamod-uplifted_20260926-15.json" `
  -ManifestPath "data\out\update-manifest-raw-datamod-uplifted_20260926-16.json" `
  -Version 2026-09-26.15
# ...and the same with test-mods/ui-companion and the mods\local\raw-gui-uplifted folder
```

Manifest files written before the rename keep their names; only the
`destination` recorded inside them is historical.

The update script now copies the build's own `info.json` (then re-stamps the
version on top) instead of only editing the installed one, so the installed
description tracks the build rather than accumulating a `Build ...` clause per
update. Files the previous manifest lists and the build no longer has are
removed — that is how the data mod's four `widgetui` files disappeared.

Other `apply` flags: `--plan`, `--side-data {convert,copy,none}`, `--layout`,
`--no-carry-resources`, `--no-neutralise-civ-refs`,
`--neutralise-owned-civ-refs`, `--mod-author`, `--mod-title`,
`--mod-version`, `--mod-description`, `--ui-from "<mod root>;<mod root>"` (the
mods whose `widgetui` should be merged), `--no-ui-layer`, `--ui-mod-out <dir>`,
`--ui-mod-title`, `--ui-mod-version`, `--ui-mod-description`, `--report-out`.

Single stages:

```powershell
py -3.12 tools/build_ui_companion.py "test-mods/ui-companion" --version 2026-09-26.4
py -3.12 tools/rebuild_migration_report.py test-mods/raw-datamod-uplift
py -3.12 tools/uplift.py describe "<data dir>"
py -3.12 tools/uplift.py verify "<data dir>"
py -3.12 tools/uplift.py audit "<data dir>"
py -3.12 tools/uplift.py review <mod> "<game data>" --based-on "<old base>" --plan uplift-plan.json
```

## 3. Data locations

| what | path |
|---|---|
| game install / current base | `<AoE2DE>` (data in `resources\_common\dat`; override via `AOE2_GAME_DATA`) |
| Chronicles mode data | `...\AoE2DE\modes\Pompeii\resources\_common\dat` |
| reference patch levels | `<reference-data>\{Pre-Chronicles, Patch Chronicles, Post-Chronicles}` (override via `AOE2_REFERENCE_DIR`) |
| local mods (the user's) | `%USERPROFILE%\Games\Age of Empires 2 DE\<steam-id>\mods\local` (override via `AOE2_MODS_DIR`) |
| source mod (official datamod) | `...\mods\subscribed\94764_Rome at War Datamod (Official Version)` |
| GUI overlay sources | `...\local\170036_Rome at War Graphics - Part 1 of 2 (Official Datamod also required)` and `...\170037_... Part 2 of 2` — `RaW gfx fix` is deliberately **not** one |
| game session logs | `%USERPROFILE%\Games\Age of Empires 2 DE\logs` (usually empty) |

## 4. Findings that are expensive to rediscover

Run `tools/probe_*.py` for the evidence behind each.

**Patch timeline (measured, `compare_versions.py`)**

| | Pre-Chronicles Jul 2024 | Chronicles Oct 2024 | Post Nov 2024 | now |
|---|---|---|---|---|
| DAT version | `VER 7.8` | `VER 7.8` | `VER 7.8` | `VER 8.9` |
| units / techs / effects | 1901 / 981 / 981 | 2382 / 1268 / 1218 | same | 2750 / 1510 / 1500 |
| `linkedTechs.json` | absent | present | present | present |
| tech tree | monolithic `civTechTrees.json` | same | same | per-civ `CivTechTrees/` folder |

The Chronicles patch **appended** — every pre-existing unit/tech/effect kept its
ID (`delta 0` for all). The layout break came later, with `VER 8.9`.

**What the engine actually reads** (literals inside `AoE2DE_s.exe`):
`civilizations.json` with key `civilization_list`, beside `eras.json`;
the format string `CivTechTrees/%s.json`; `key-value\key-value-modded-strings-utf8.txt`;
`futuravailableunits.json`, `hotkeys.json`, `objreplacement.json`. Field names
`name_string_id`, `tech_tree_name`, `internal_name`, `data_name`, `hud_style`,
`tech_tree_description_string_id` are all present.

**How the current game names a civilization (the big one).** The lobby names a
civ from the *vanilla civ whose tech tree it occupies*, not from the mod's
`name_string_id`. So a mod renames civs by **redefining the vanilla name string
id of the slot** in `key-value-modded-strings-utf8.txt`. Consequences:

* `tech_tree_name` must be the vanilla tech tree name of the slot the civ
  occupies, derived from `data_name` (`FRANKISH-CIV` -> `FRANKS`). Validated
  **60/60** against an install-local reference data set.
* A slot can be defined by **more than one dataset**: the base and every
  `modes/*`. The Persian slot is `10278` in the base and `310279` in Pompeii.
  Redefining only the base's leaves the other unresolved, which is what
  `NO VALUE FOR LOCSTRINGID: 310279` was.
* Invents ids (`800001+`) are ignored — that is why the official datamod and the
  user's `RaW data fix` both show vanilla civ names on the current patch.

**Identity keys.** `language_dll_name` is renumbered by patches (83 of 1838
same-named units changed it, e.g. `DWOLF: 5553 -> 21316`) — it must not be part
of a key. `type` is stable. `unit_headers` is unit-indexed (1701 entries).
`id`, `copy_id`, `base_id` are self-indexing, not references.

**Effect commands.** `101`/`103` take a **tech** id in `a`; `102` takes the
**tech** in `d` and a **unit** in `a` (the published reference says otherwise —
base data has `a=1795` Dromon with `d=903..911`).

**A technology's `civ = -1` means *every* civilization, not *none*.** All 601
of the base game's common technologies carry it (`Loom`, `Banking`, ...), every
one of them with a real research location. A technology whose `civ` names a
civilization the mod does not ship is unreachable as it stands - no
civilization matches - and the mod's *own* raw data ships exactly that shape
(records naming civ 35..42 with real Castle/Stable locations, e.g. `Elite
Leitis` -> 82), which is the evidence that an out-of-range index is the mod's
own inert convention and not a defect to tidy away. Writing -1 to neutralise
such a record therefore *publishes* it instead of retiring it: all 93 ended up
researchable by every civilization. Retiring one needs both halves -
`civ = -1` and the research location gone - which is exactly how the base game
writes the 424 technologies that exist, carry an effect and cannot be
researched anywhere (`Spearman (make avail)`, `STBL (make avail)`, `[SCEN]
Move Huskarl`: `civ = -1`, `locations [(-1, 0, 0, -1)]`). Evidence:
`tools/probe_neutralised_techs.py`.

**`civ` is not the only gate: the current game also gates content by the
`CivTechTrees/` node lists.** 63 of its technologies carry `civ = -1` *and* a
real research location while being named by only some of the 62 civilization
trees - 'Heavy Rocket Cart' (980) by 4, 'Elite Genitour' (599) by 1, 'War
Galley' / 'Husbandry' / 'Cavalier' by 56 (the 6 that skip them are the
Antiquity civs). The mod's own 34 trees name 312 technologies between them, and
34 of the game's per-civ ones are named by none of them, so the mod's
civilizations - which are in neither group - get them anyway. Two of them
reached the user in game: 'Heavy Rocket Cart' in the Siege Workshop, and the
mirror case 'Elite Plumed Archer' (civ 16 in the game = the mod's *Nubians*,
because the mod's line-up reuses the slot indices) - which the rule *detects*
but leaves alone, because the mod's own Mayan-slot tree names it on purpose.
The uplift now retires an
*inherited* technology (the plan did not claim it) when it names a building
(id > 0; slot 0 is the dummy, and no mod tree lists unit 0) and either the game
does not give it to every civilization and no mod tree names it, or its `civ`
index names one of the mod's civilizations. Records the plan claims are
untouched: 905 in the game is 'Demolition Ship' but in the build it is the
mod's own 'Quinquereme', and 46 is the mod's placeholder where the game has
'Devotion', so both stay exactly as the mod has them. Rome at War: 10 more
retirements (980, 1359/1373 'Trade x% wood', 1387 'Elite War Dog', 1402, 1404,
1451, 1452, 1454, 1496), 103 in total. Evidence:
`tools/probe_tree_leaks.py`.

**A mod renames the civilization *in* a slot, and the game reads the slot's
name, description and icon - not the mod's.** The name was already re-pointed
(`slot_name_overrides`), but two more fields were not:

* **Tech-tree description.** The game reads
  `tech_tree_description_string_id` from its own entry for the slot, and the
  ids are numbered *by civilization index* (`120149 + index`). Rome at War's
  `civilizations.json` has no such field at all (`--based-on`'s
  Pre-Chronicles file does not either), so its descriptions - written one per
  civ at the id of its own index - were read for whichever civilization
  occupies that index now: every civ showed another civ's text. The uplift now
  reads the mod's text for civ `i` from the id the game's civ at index `i`
  declares and writes it onto the slot's description id, and sets the field on
  the entry (35 entries, 34 descriptions; Gaia has none and is noted).
  `tools/probe_civ_display.py` is the table.
* **Civ icons.** `icons.json`'s `CivTechTree`/`CivEmblem` name an image per
  slot, which resolves through a `materials.json` atlas row. A row's box is
  normalized against its sheet's `MaxWidth`/`MaxHeight`, and **the sheet that
  loads is the game's** - no mod ships `textures/atlas/*.dds` (checked: the
  graphics mod ships 132 `.dds`, none under `atlas/`). `restore_base_layout`
  restored the game's *rows* but left the *mod's* sheet size, so every box in
  `ingameicons` (mod 1336x1384 vs game 1440x1592) and `ingamepanels`
  (4096x2608 vs 4096x3144) was denormalized against the wrong size and the
  icons came out as garbage - the user's "Britons have a corrupted icon". The
  boxes and the row set belong to *each other*: a sheet is a packing computed
  for the rows it had, so mixing the game's rows into the mod's sheet (or the
  mod's extra rows into the game's) re-lays it and every box in that sheet
  samples the wrong region. The screenshot that settled it: in the in-match
  tech tree every technology icon was correct while the civ emblem was garbage -
  the emblem lives in `ingamepanels`, one of the sheets the merge had extended
  (356 rows -> 362), and the technology icons do not. **The lesson, learned the
  hard way on 26 Sep - it took three wrong answers to get here:**

  1. keeping the mod's canvas under the game's boxes -> every box denormalized;
  2. taking the game's sheet but *resizing* it to make room -> the whole sheet
     re-laid, and the lobby dropdowns, mod manager rows, statistics table and
     in-game bottom panel all came out as striped garbage;
  3. taking the game's size and putting the mod's rows in the *free space* ->
     safe by geometry, but the shipped sheet has no art of the mod's in it, so
     those icons sampled their neighbours: "tech tree icons were still
     corrupted".

  **The rule that holds: the game's sheets are never touched, and the mod's own
  artwork travels in a sheet of its own.** Every sheet the game defines is
  copied **byte-identically** - size, rows, boxes - and the mod's rows are not
  placed in them at all (that is what sampled the neighbours). Verified on the
  installed build: 40 of 40 sheets byte-identical to the game's.

  The mod's own images then get `modcivicons`: one extra `AtlasDef` plus
  `widgetui/textures/atlas/modcivicons.dds`, built by `atlas.py` from the mod's
  own artwork (126 images, uncompressed DDS via Pillow, which
  the tool reaches for in the desktop runtime's bundled site-packages when the
  interpreter has none of its own). The engine resolves a row by its `RefName`
  across every atlas it has loaded - the game itself keeps `CivEmblem*` and
  `IconsMenuTechtree*` in different sheets, both reached from the same
  `icons.json` - so a sheet of our own can hold them.
  *A row's artwork is not always a PNG*: the in-game tech and unit icons are
  DDS, and reading only PNG headers silently skipped them, which is what made
  unique techs fall back to the game's icon (`atlas.image_size` now reads both
  headers). *And a row is reached through its material*: `Materials` entries
  name the sheet *and* the row, so a row that moves to the mod's sheet takes its
  material with it (120 re-pointed here) - otherwise the tool's own resolver
  keeps looking for it in a game sheet that never held it, and the icon id is
  replaced by the game's. `atlas.verify` reads the
  written DDS back and compares every row's box with its source image: 105 of
  105 pixel-identical when the sheet was first built (127 now), 0 missing. That
  is the check the three earlier attempts
  never had, and its absence is exactly why they shipped layouts with no
  artwork under them.

  Two smaller pieces of the same story, both found by following one icon end to
  end: a mod's row can name its file with different case or separators than the
  file it ships (`143_water_wheel.dds` against `143_waterwheel.dds`), and a row
  can be spelled differently from the name its own `icons.json` asks for
  (`TechIconsT143WaterWheel` against `TechIconsT143Waterwheel`). Both now fold
  to the name that will actually be looked up, which is what brought tech 143
  (Waterwheel) back to the **mod team's** art - shipped by graphics mod part 1 -
  rather than the game's Incendiaries fallback or anything from `RaW gfx fix`.

  What that changes for the icons:

  * `align_civ_icons` points each civ's icon table at the art it declares,
    whether that row is in a game sheet or in `modcivicons`. **The key is the
    one the game's own file uses for that civilization** - its position in the
    game's civ list, so the Gothic slot is `003` and the Hun slot is `017`
    whatever order the mod's own line-up is in. Keying by the mod's civ index
    instead is what made Goths show the Celts emblem, Huns the Numidians' and
    the Britons slot the Persians' (73 icon ids here, against 61 when only the
    game's rows were available);
  * `repair_icon_values` falls back to the game's entry for an id the game has
    (34 ids), and **blanks** an id the game does not have whose artwork cannot
    be drawn at all. An empty value is what the game's own file uses for "no
    icon"; a name that resolves to nothing draws garbage.

  `tools/probe_atlas_sheets.py` is the check that matters after every build:
  every game sheet at the game's own size with every game row present, and the
  count of the mod's rows that could not be drawn.
  `tools/probe_civ_icons.py` shows the three layers side by side. Two further
  steps make the *mod's* civs draw *their* art where it fits:

  * `align_civ_icons` sets `CivTechTree`/`CivEmblem`/`InGameCivEmblem` per civ
    from the art that civ *declares* in its own `civilizations.json`
    (`tech_tree_image_path`, `emblem_image_path`), at the key the game's own
    file uses for that civilization (`data_name` -> the game's civ index: the
    Gothic slot is `003`, the Hun slot `017`). Left alone, each mod civ shows
    whatever the game's civ at its *own* index shows.
  * `add_civ_icon_rows` writes a row for a civ's own artwork when the game's
    atlas has none, pointing at the mod's own `widgetui/textures/...` file (7
    rows here: its civ emblems and one tech-tree button).
  * Left unresolved on this build: the mod's Phoenicians civ declares
    `civ_emblems/phoencicians.png` while the file it ships is
    `phoenicians.png` - a typo in the mod's own data - so that one civ's emblem
    falls back to the game's art for its index. Worth telling the mod team.

**Terrain restrictions share one `terrains_used` header** taken from the first
entry, so mixing a mod entry with the base's desyncs the whole file while the
in-memory data looks fine. `apply` therefore reads its own output back.

**The side-data schema sends a tree node's `Node ID` through the *unit* map**,
which is right for unit and building nodes and wrong for research nodes, whose
`Node ID` is a technology id. Measured on the game's own files: of its 5,229
research nodes, 5,032 name the technology they sit on, the rest being renames
(`Flaming Arrows` -> `Chemistry`) rather than mis-points. It is latent on this
build - the mod's unit mapping left 183 of one civ's 192 node ids alone and
moved only the 9 unit nodes - but a plan that moves a unit whose id collides
with a technology id would silently mis-point the tree, and the tree is now
load-bearing: `jsondata.tech_tree_map` reads it for the retirement rule.

**A data mod is more than its `dat` folder.** Dropping `resources/<lang>/...`
loses every display name. That was the first wrong diagnosis; it is a real
defect and now carried automatically.

**Shipped files are not always well-formed JSON.** Trailing commas
(`hotkeys.json`, `futuravailableunits.json` in the datamod), a top-level object
closed early (`unitcategories.json`), members with no separator at all
(`unitlines.json`). Two of them go past what even a lenient reader accepts —
`futuravailableunits.json` has an unclosed list and `hotkeys.json` a trailing
comma — and are repaired before use, see below.

**GUI files replace, they do not patch.** The game ships 132 `widgetui/*.json`;
the datamod ships 3 and the graphics mods 4, all older. A mod's copy *replaces*
the game's file, so `materials.json` (game 4800 entries vs mod 4081) and
`icons.json` (game 2177 icon ids vs mod 1069) drop entries the current UI asks
for — the black boxes on tech-tree nodes and the misaligned resource bar.

**A widgetui merge is not a recursive union; three things decide it.**
`widgetui.py` merges the mod's GUI over the game's, but:

* the image tables under `AtlasTextures` are keyed by `RefName`. Keying them by
  name alone made the mod's whole older atlas table replace the game's, which
  silently unresolves every icon the patch added;
* an atlas row the game knows says where an image sits in an atlas *the game
  ships*, so the game's row wins (2841 rows restored on this build), while
  rows only the mod has are left exactly as the mod wrote them;
* a mod can carry a placeholder icon name (`TechIconsT094Xxx`) that nothing
  defines. Where the game has a working entry for that id the game's wins (10
  ids on this build), leaving 788 unresolvable — exactly the game's own count,
  so the merge adds none.

**Layout markup must not be merged — it is not a table.** `screentechtree.json`
and `techtreepreviewpanel.json` are widget trees with names, positions and
children. Two versions have the same widget names in different places, so a
merge yields hybrid widgets and duplicated children: a background that no
longer covers the screen (the game-setup screen bleeding into the tech tree)
and every repeated widget drawing twice. They are taken **whole from one
source**, then only the *widget types* are adopted from the game — the
tech-tree description is a `MarkUpTextBox` in the current game and a plain
`TextBox` in the mod's layout, which is why the panel printed
`<b>Unique Unit:<b>` literally (1 widget on this build).

**A data mod cannot deliver `widgetui` at all.** The game activates a dataset
mod when a game *is created*, while the GUI markup is read from the *enabled*
mods at startup. Whatever sits in a dataset mod's `widgetui/` is inert and the
copies the graphics mods ship win instead. The merged layer therefore travels
in a **regular** mod (`--ui-mod-out`) placed above them, and the data mod ships
none (`--no-ui-layer`).

**Civ-slot icon tables belong to the current game.** The `icons.json` sections
keyed by civilization slot number (`CivTechTree`, `CivEmblem`, ...) are stale by
construction in an older mod: a data mod renames the civ *in* a slot, it does
not move it (384 stale entries on this build). The game's entries win; a mod
may only add slots the game has never heard of.

**Some civ icons are asked for by the civilization's *name*, not by its slot.**
Beside the icon ids `icons.json` files, the game composes two row names from a
civilization's own name — the civ selection list draws `<Civ>Icon`, the tech
tree's button draws `IconsMenuTechtree<Civ>` and its `Hover`/`Pressed` states —
and a mod that renames a civilization has to define those rows itself. The
spelling drops the spaces the name may have (`Roman Empire` ->
`RomanEmpireIcon`, `IconsMenuTechtreeRomanEmpire`), which the graphics mod's own
rows show. Where the art such a civ declares is one the *game* already has, the
mod ships the material and no row at all, because it has no image of its own to
ship: Rome at War's Britons slot is its **Iceni** civilization, which declares
the Celts art (`menu_techtree_celts.png`, `civ_emblems_celts.png`), so
`IceniIcon`'s material existed in both official sources while no source defined
the row. That is the one corrupted icon that survived every other fix: the
material named a row no sheet holds, and the civ-list icon was drawn from
whatever an unset box landed on (a striped, distorted patch in the Britons row
of the tech tree's civ list, and only there). The same hole existed for the
button *states* the mod ships art for but declares no row of —
`menu_techtree_syracusans_hover.png`, `..._pressed.png` and
`menu_techtree_carthaginians_hover.png`, whose rows the third-party
`RaW gfx fix` had added by hand.

Two steps fix it, both in `widgetui.py`, and neither touches a sheet:
`alias_borrowed_civ_rows` builds the missing rows for a borrowing civilization
on the *game's* box for the borrowed image (the mod's own box was measured
against the sheet of the patch it was written for — `IceniIcon`'s box is the
Celts icon's box of that older patch, `0.330..0.355` against today's
`0.381..0.406`), and `collect_mod_images` packs the state art the mod ships
from the path the row would record. `restore_base_layout` additionally keeps any
mod row that names a file the game's own sheet already holds, on the game's box,
instead of dropping it. `tools/probe_civ_rows.py` reports the state of a build
or install: on the installed companion every civ has all four rows except Gaia,
which has no art to draw and never appears in these lists.

**The data mod's Phoenicians art path is misspelled, and that is left alone.**
Its `civilizations.json` declares `/resources/civ_emblems/phoencicians.png`
(`phoenicians` transposed) for both emblem fields, so `align_civ_icons` finds no
row for the name it composes and leaves those two `icons.json` entries as the
game has them. The icon the mod ships is reached by the graphics mod's own
`PhoeniciansIcon`/`IconsMenuTechtreePhoenicians` rows, so the screens that draw
the civilization are right; only the slot-keyed ids keep the game's value.

**`RaW gfx fix` is a third-party patch mod, and is now excluded entirely.** 24
files: 18 `egyptian_*.wem` sounds, 5 JSON (4 widgetui + `info.json`) and one
`143_waterwheel.dds`. Its `screentechtree.json` and its `.dds` are
*byte-identical* to the graphics mod's own copies, and its `.wem` files differ
from the graphics mod's same-named ones — so it adds no artwork the mod team
did not already ship, only its own edits. Its widgetui JSON is the graphics
mod's copy plus 5 icon patches (Techs 143/149/150, MapIcons 045/048) and one
material (`TechIconsT143Waterwheel`) with 9 atlas rows, 8 of which are for civ
slots the game wins anyway. The cost of dropping it as a source is measured in
`data/gfx-analysis/gfx_fix_removal_impact.py`: tech 143 (Waterwheel) falls back
to the game's Incendiaries icon, techs 149/150 to the game's
`IconAction076/077`, and MapIcons 045/048 become blank. Its `techtreepreviewpanel.json`
is also a base-game-shaped panel rather than the mod team's, so dropping it
means the companion now ships the mod team's own preview panel.

**Terrain and terrain restrictions follow the game.** The mod adds one terrain
slot (117, walkable shallow water) and one restriction row (32, ships that
cannot enter deep water). `tools/probe_scenario.py` decoded the mod's own maps —
the Rome at War Naval Tutorial (2 maps) and Julius Caesar (7 maps) — and no map
uses any terrain id above 111, so nothing the mod ships depends on its extra
slots. The plan sets both spaces to `target`.

**Two shipped JSON files could not be read at all, and now are.** The tolerant
reader's `repair()` handles four defect shapes (unclosed container, trailing
comma, missing comma, an object closed before its enclosing list's comma) and
returns the file **untouched unless the repaired text parses strictly** — so a
repair can never make the output worse than the input. That is what let
`futuravailableunits.json` (3 defects: an unclosed list, a missing comma, a
trailing comma) and `hotkeys.json` (2 defects) be remapped at all: 7,094 and 46
ids rewritten. For the files that are merely malformed rather than unreadable
(`unitlines.json`, `unitcategories.json`), the reader reports exactly what it
had to tolerate.

**Triaging candidates is a measurement, and its numbers are the evidence for
what is still untested.** `tools/triage_mods.py` runs the equivalent of
`describe`, `lineage`, `audit` and `verify` over a list of candidate folders
with no plan and no output, and writes one JSON report (97 KB - the identity
keys stay in the cache) plus one comparison table. Three properties are worth
keeping: it writes nothing inside a candidate (`Cache.guard` refuses a cache or
report location under one, and `tools/probe_triage_readonly.py` fingerprints
every file before and after a run - 0 added, 0 removed, 0 changed over 494,
979 and 18 files on the mods below); it caches the measurements that need a
parse, keyed by file content, so a run that took ~170 s over 12 data sets takes
~2 s the second time; and it names no mod: a candidate is a folder, a reference
is a folder holding a DAT, and "value as a test case" is derived from which of
the tool's own code paths the measurements show the candidate reaching.

The first real run - five installed candidates (`Dharma Data (Part 1 of 2)`,
`Dharma UI (Part 2 of 2)`, `Sovereigns of South Asia - Data`,
`MODDB_Eternal Civilization`, and our own `raw-datamod-uplifted`) against the
three reference patch levels in `<reference-data>` with the installed 8.9 data as the target - measured this:

| candidate | DAT | source patch | base agree | trees | side data | widgetui | lineage e/i/u | unique paths |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Dharma Data | 7.7 | Pre-Chronicles (inf) | 94% | monolithic | 4/11 | none | 16769/2539/753 | 1 |
| Dharma UI | none | - | - | none | 0/11 | 72 files | - | 3 |
| Sovereigns of South Asia - Data | 8.8 | Patch Chronicles (inf) | 99% | per-civ (4) | 2/11 | none | 28187/241/92 | 1 |
| MODDB_Eternal Civilization | 7.7 | Pre-Chronicles (inf) | 100% | none | 2/11 | none | 18970/2756/112 | 0 |
| raw-datamod-uplifted | 8.9 | Pre-Chronicles (inf) | 92% | per-civ (34) | 8/11 | none | 24308/4147/108 | 0 |

What that says about the test set, which is the point of the exercise:

* **Only `Dharma Data` ships a monolithic `civTechTrees.json`**, so it is the
  one candidate that exercises the split-on-the-way-in path; SoSA and our own
  build ship per-civilization files (4 and 34) and Eternal ships neither.
* **Only `Dharma UI` carries `widgetui/`** (72 files, 13.8 MB of textures), and
  it has no DAT at all - a candidate the runner reports rather than refuses.
* **No candidate ships a scenario, campaign or random map script**, so
  `scenario.py`'s terrain decoding stays untested in this set. The runner lists
  it, with `spaces/terrain-grown`, `spaces/legacy-unit-headers`,
  `verify/out-of-range` and `verify/self-index`, under `untested_paths`.
* All four data sets verify clean (4.3-12.6 M references, zero out of range), so
  **the neutralisation path is not exercised by any of them** - the Rome at War
  uplift needed it because of patch-inherited technologies, not because a
  candidate shipped a bad reference.
* `spaces/restrictions-alone` fires for all four: their terrain-restriction
  entries span the terrain count of the patch each was written for (113, 131,
  134) against today's 200, which is exactly the realignment the uplift has to
  do. None has a *mixed* restriction array, so the desync hazard that
  `allows_mixed=False` guards is untested here.
* **SoSA is the only candidate whose effects use an undeclared command type
  with a non-trivial parameter** (type 255 with a positive `a`), which is the
  gap in `effect_commands.COMMAND_REFS` rather than a mod defect: the type is
  documented as unmapped deliberately, and this is the evidence that some mods
  put values in it.
* Base agreement is not "which patch is this": `raw-datamod-uplifted` is at the
  target's own DAT version (8.9) and still agrees most with Pre-Chronicles
  (92%), because agreement measures shared *content*. The report therefore
  carries the target agreement (67/97/70/66%) and an `at_target_version` flag
  next to the inference, and the lineage column is always the candidate's own
  entries against the target.

**A lift must shift the mod's IDs *around* what the patch added, not over it.**
Reported from the game: the uplifted Rome at War data crashed maps that use the
Three Kingdoms neutral units and trees. The mechanism, measured on the installed
build before the fix (all against the Pre-Chronicles base the mod was built on):
of the 793 units the patch has that the base never had, **215 were empty slots**
in the build and **590 were overwritten** by mod content; the same happened to
1466 of the patch's 5647 new graphics, 376 of its 480 new techs and 238 of its
358 new effects. Two causes, both in the placement engine:

1. `unit` lives inside each civilization, and when the plan hands the mod the
   civilization line-up (`civ: source`, the default for a data mod) the build
   took the *mod's* tables as the output and padded them to the patch's length
   with nothing - so every unit the patch added beyond the mod's own content
   became an empty slot. `_place_units` now takes the *patch's* table for each
   civilization as the destination and places the mod's entries on top of it,
   which is the "slots nothing was placed into keep the patch's entry" rule the
   other spaces already followed.
2. A placement the lineage only *guessed* at - and an unmapped mod entry held at
   its own index - could land on a slot holding content the base never had. The
   mod has never seen what lives there. `introduced_by_patch` now names those
   slots per space and `_place_onto_target` moves such entries into free space
   instead (`_displacement_slots`: slots empty in *every* table of the space,
   then past the end of its longest one - decided once per space so all the
   civilization tables keep one ID layout). A pinned placement is still
   honoured; the report lists every displaced entry per space (`displaced=`).

After the fix, on the installed build: **0 of the patch's 793 new units, 5647
new graphics, 480 new techs, 358 new effects and 111 new sounds are missing or
overwritten**; the unit table grew from 2750 to 3286 IDs to hold both sets, and
the 18 civilizations the patch added are the only entries gone, which is the
plan's own decision (`civ: source`). The three-kingdoms trees and neutrals are
back where maps address them: `CHIEFSYURT` 1870, `Projectile LCHUAN (Rocket)`
1879, `Mesopotamian Stall` 2535, `Peacock` 2537, `GREENOAK` 2567, `GUANACO`
2591, `CONDOR` 2593.

Four details only showed up while making that work, and each one silently
dropped entries until it was right:

* **The protected set has to be worked out before the civilization line-up is
  swapped in.** `introduced_by_patch` asks the *target's* unit tables what the
  patch has; once `civ: source` has replaced `dat.civs` those tables are the
  mod's, and the answer is nonsense (238 units went unplaced that way).
* **The displacement must live in the resolution, not in the placement.** The
  reference rewriting, the side-data remap and the tech-tree map all read
  `ResolvedSpace.mapping`, so `resolve_placement` puts the moved ID *into the
  map*; placing it anywhere else leaves the mod's own references pointing at the
  patch's entry.
* **A space that cannot hold empty slots can only grow by appending**, so its
  displaced entries are placed *before* the mapped ones, in slot order; a gap
  there is not a hole, it is a desync.
* **Free slots are only free if nothing else wants them.** A slot the mapping
  already targets, or that an unmapped entry is held at, is claimed: handing it
  to a displaced entry is what made a mod unit "unplaced" (dropped) and 13
  unit-command headers collide. Excluding both gives a build with `unplaced=0`
  and `collisions=0` for every space except the two graphics and five techs the
  mod itself ships without art.

Two checks came out of it, because nothing in the tool would have caught this:
`apply` now snapshots the patch's own additions before it edits those arrays and
prints `content kept from the patch:` (a build that lost one says so); and
`tools/probe_patch_content.py <build> --based-on <base>` runs the same check
against any built data set, reporting the entries by name and ID. The invariant
is deliberately narrower than "nothing changed" - a total conversion replaces
the base's own content unit for unit - it is "nothing the patch *added* is
missing, and none of it moved".

**What the hand-made `RaW data fix` did, and what the uplift now does instead.**
The fix (sections 1 and 5) is a human rebuild of the Rome at War data on 8.9 -
the same shape of work as an uplift - so its edits are the best available list
of what an uplift has to get right beyond the DAT. Read from both DATs and the
side-data files:

* **Era data.** The fix ships a copy of the game's `eras.json` with the
  `antiquity` era set's **`EraExclusiveTechs` deleted** (the game lists 50 tech
  ids, 1136..1220) and **two** `TechDisplayOverrides` removed (1332, 1333) plus
  one added (1174). That matters because the fix's own `civilizations.json` puts
  25 of its 60 civilizations in `era: antiquity`; for those, the game's
  era-exclusive list excludes technologies the mod needs and the overrides
  relabel the mod's techs. The uplift now does the generic version: a
  mod-shipped `eras.json` is remapped and kept, and when the mod ships none the
  *game's* is pruned - `EraExclusiveTechs` dropped for every era set a mod
  civilization declares, display overrides dropped where the uplift replaced the
  technology - and written only if something had to go. On our build (all civs
  `era: base`) that is 4 overrides dropped and the file written; the 50
  era-exclusive ids stay because no mod civilization uses that set.
* **Worker tasks.** A worker's capabilities are `Unit.bird.tasks`: one row per
  target id or target class ("gather from unit 2170", "hunt unit 2592"). The fix
  hand-added nine `action=110` rows to the villager (its own shellfish at 1955
  and 1958, its own animals 1965/2089/2090/2091, and the patch's **SNAKE 2592,
  CAIMAN 2594, PANTHER 2595**), which is what "villagers can gather from oysters
  now" and "can fight snakes" mean in the data. The uplift now inherits those
  rows: for each worker unit it takes the rows the *game's* own copy has for
  units the patch introduced, keeps only rows carrying a resource
  (`resource_in >= 0` - a gather/hunt row, never attack, repair or build), and
  adds them where the output's worker already does that kind of action. On our
  build: **980 rows over 6 unit ids**, including the villager's SNAKE/CAIMAN/
  PANTHER/TAPIR rows and the class-65 shellfish row the game uses, and the
  hunter's TAPIR row.
* **Object replacement.** The fix ships no `objreplacement.json`, so the game's
  applies; the uplift now prunes the game's copy the same way as the era file
  (our build drops 2 of the 8 entries, whose object it replaced).
* **Cretan/Strogulla fishing.** Hand-authored and experimental: the ships gain
  `action=151` rows (fish, fish trap, and oyster class 63 for the oystering
  variants), `drop_sites` [1813, 13] -> [45], and `resource_capacity` 1 -> 1000
  so a trip can come back with a 0-4 remainder. Not generalisable and not
  attempted by the uplift; the mod's own oystering ships (inherited from the
  patch) carry the working oyster rows.
* **Cothon.** Its own unit data is *identical* between the official mod and the
  fix; what the fix removes are the references into its "Cothon spawn ..."
  helper units (`units.building.head_unit`, `units.blood_unit_id`,
  `effect_commands.a`). The crash came from training through those helpers. The
  healing fix is not visible in the Cothon's own fields (`garrison_heal_rate`
  is 0.0 in both), so it is either the same helper cleanup or a tech effect -
  flagged as not pinned down rather than guessed.
* **Tech trees.** The fix ships `CivTechTrees/` (34 per-civ files, ~136 KB
  each, none byte-identical to the game's), the mod's monolithic
  `civTechTrees.json`, and `eras.json`. The 3K node vocabulary is
  `Node Type` ∈ {Unit, UnitUpgrade, BuildingTech, BuildingNonTech, Research,
  UniqueUnit, UniqueTech, RegionalUnit, RegionalTech}, `Draw Node Type`,
  `Use Type` and `Node Status` - those strings are the "colour codes" the tree
  UI keys on, and "removed regional units from civs without access" shows as
  the fix's BRITONS.json having 0 `RegionalUnit` nodes against the game's 2.
  Our uplift already writes that layout (section 4, the tech-tree work).

**`Civ.tech_tree_id` and `team_bonus_id` index `effects`, and the table said
`tech`.** Found from the AI side: the uplifted datamod's `civs[34]` (Han, a
playable civilization) pointed at effect **1771** while the file has 1738
effects, and the "tech tree" of the civ at id 1167 had **one command** instead
of the 52 the pre-uplift data had. The ids are not garbage - `techs[1771]` is
"Double Herbal Medicine", i.e. the value had been pushed through the *tech* map
- which is exactly what `refs.FIELD_REFS` was doing for both fields. Every
shipped data set says otherwise by content: naming an effect after the
civilization is what the data does (`<Civ> Tech Tree`, `<Civ> Team Bonus` -
the game's Britons are 254 and 399, the official mod's Iceni the same two ids
in its own table), and a tree effect holds tens of commands where the tech at
the same index is unrelated (`techs[37]` is "Cannon Galleon" while
`effects[37]` is "Armenians Tech Tree" with 58 commands).

The mis-mapping was silent because a tech index usually *is* inside the effects
range: `verify` saw no out-of-range reference, and only Han's id happened to
land past the end. Both entries are now `'effect'` in `FIELD_REFS`, and
`verify` gained `civ_effect_indexes` so the failure mode is named rather than
clamped: it reports a civ whose tree/team-bonus id is past the end of the
effects table, or whose *tree* is 0-2 commands (measured: every playable civ's
tree in the game's data and both Rome at War data sets has at least 18; Gaia's
is empty and is skipped, and team bonuses legitimately run 0-2, so size says
nothing there). On the fixed build: Han → `Han Tech Tree` 44 commands, the
civ-33 slot → `Gupta Tech Tree` 52 commands, every civ's team bonus its own, and
`verify` reports no out-of-range reference and no civ-effect problem at all.

**The publish gate found two more of the same family, and both are fixed.**
`tools/validate_build.py` runs nineteen named checks over a built or installed
mod (DAT verify and civ effects, patch content kept at its id, worker rows
inherited, side-data readability and id ranges, tree files, the companion's
files, atlases and civ rows) and fails loudly instead of warning. On its first
run it caught:

* **Worker rows kept by reference instead of by value.** `worker_rows` collected
  the game's `Task` objects themselves, and the reference rewriting then walks
  those same objects in place once they are placed in a civ (`roots.extend(
  dat.civs)` covers inherited units too). By the time a row was added it already
  named its post-remap target, so it was discarded as a duplicate: **315 rows**
  (the herders' `VFHER`/`VMHER` rows for the patch's pasture animals) missing.
  Fixed by copying each collected row; the build now reports **1295 rows over 9
  unit ids**, which is the villagers' 980 plus those 315.
* **`Prerequisite IDs` in a tech-tree node is a unit or a tech**, and the
  sibling `Prerequisite Types` says which. The schema named one space (tech), so
  a unit prerequisite whose value happened to be a mod tech id would be
  rewritten through the wrong map - a silently wrong arrow in the tree.
  `remap_prerequisite_ids` now picks the space per entry (the Incas upgrade
  node's requirement moved from the stale 2466 to the base unit's real slot
  3274).

Two of the gate's first-run findings were *not* the build's fault, and the gate
now says so rather than failing: a `Node ID` of 31101 in the Mayans tree is the
mod's own out-of-range value carried through unchanged (out of range for units
and techs both), and Gaia has no `CivTechTrees` file because the game ships none
either. A third note is the known, benign gap: Gaia has no icon rows, because it
never appears in the civilization lists.

## 5. Open items, in the order I would take them

1. **Look at the rebuilt companion in game (title `2026-09-26.14`).** The one
   bug left after the icon work was the **Britons** row in the tech tree's civ
   list: its icon came from no row at all, because the mod names that
   civilization's rows after the civilization (Iceni) while borrowing the art
   the game already has, and ships the material without a row. It is now built
   on the game's own Celts-art box (`alias_borrowed_civ_rows`), together with
   the two button-state rows the graphics mod ships art for but declares no row
   of. Everything else about the companion is the merge described in section 4:
   two visible things changed when `RaW gfx fix` stopped being a source: the
   pre-game tech-tree preview panel is now the **graphics mod's** copy (the
   Rome at War layout with `ArcheryTechs` / `CavalryTechs` / ... rather than
   the base-game-shaped panel gfx fix shipped), and the tech-tree icons for
   techs 143 / 149 / 150 fall back to the game's own art, with MapIcons 045/048
   blank. Everything else — the in-match tech tree, the bleed fix, the `<b>`
   fix — is unaffected: `screentechtree.json` was byte-identical in all three
   sources. Worth confirming: the in-match tech tree, the pre-game tech tree
   preview, and the resource bar.
   On the data mod (title `2026-09-26.16`), worth confirming alongside it: a
   civilization's Castle no longer offers `Elite Leitis`, `Elite Obuch`,
   `Elite Urumi Swordsman`, `Guecha Warrior Pagoda`, `Herbalism`, `Huaracas`
   and the rest of the 39 that used to name a building — see item 6 and
   `tools/probe_neutralised_techs.py` for the full list of 93.
2. **Decide whether to re-add the one material gfx fix was supplying.**
   `TechIconsT143Waterwheel` is referenced by the mod's *own* `icons.json` (in
   both the datamod and the graphics mod) but defined nowhere the mod team
   ships; its texture, `143_waterwheel.dds`, *is* the graphics mod's own. So
   the material and its one atlas row can be carried over from the graphics
   mod's texture without importing any third-party art. Not done — it is a
   semantic change, and the plan is to discard gfx fix's additions wholesale.
3. **Decide what to do about `RaW gfx fix` in the mod list.** Nothing the tool
   writes depends on it any more. Disabling it also removes its 18 re-authored
   Egyptian voice lines and the waterwheel material from the game, since it is
   the only mod carrying the material — the sound *names* are also shipped by
   the graphics mod, with different file contents.
4. **The review page** (`tools/uplift.py review`) exists and works but has not
   been used for a real authoring pass. It is the intended home for per-record
   placement decisions.
5. **Unplaced records.** 12 are dropped as orphans (graphics 1166 / 2878 /
   10628 / 10629, techs 152 / 733 / 914 / 915 / 916 / 1017 / 1018, effect 158)
   and 3,443 are held at the id they already had (1,806 of them the same record
   as the base, 1,591 shadowing a *different* modern record, 46 collision-free).
   Each is classified with reachability evidence in `migration-report.json`.
   That file lives in `test-mods/raw-datamod-uplift.reports/`.
   Nothing was relocated or deleted automatically beyond what the plan says.
6. **The 20 mod-owned out-of-range `techs.civ` refs are resolved** — plan note,
   `neutralise_owned_civ_refs`. Together with the 73 patch-inherited ones, 93
   records, and `verify` now reports **no** out-of-range reference
   (`refs_checked 4,493,922 / out_of_range {}`). **Re-done 2026-09-26:** the
   first cut wrote `civ = -1` and nothing else, which is not a retirement —
   -1 means *not civ-specific*, so it put all 93 in front of every
   civilization (`Elite Leitis` in every civ's Castle, reported by the user).
   The write now also removes every research location, which is the base
   game's own shape for a technology that cannot be researched anywhere
   (`Spearman (make avail)`, 424 records, `civ = -1` and no location). See
   `tools/probe_neutralised_techs.py`, and the "neutralisation" paragraph in
   section 4.
   **And again 2026-09-26:** the user came back with `Heavy Rocket Cart` in the
   Siege Workshop, which was never in the 93. `civ = -1` there is the *game's*
   value, not the uplift's — the game gates that technology per civilization
   through its `CivTechTrees/` nodes. Two rules for inherited records were
   added on top (see section 4): 10 more retired, 103 in total, title
   `2026-09-26.17`. Still open from the user's side: whether anything else they
   see in a building panel is a third mechanism.
7. **Choosing the next data mod to test against** (the user's own search, 26
   Sep 2026, ahead of the planned rewrite from Python/CLI into a permanent GUI
   app). Coverage only grows from mods that break one of the tool's
   assumptions; another Pre-Chronicles-era mod that appends and ships no side
   data exercises next to nothing. In value order, a candidate is interesting
   when it is:

   * **built on a base patch other than `Pre-Chronicles`** — the Chronicles
     boundary appended (`delta 0` for every pre-existing unit, tech and
     effect), so the lineage has never met real ID drift, and the
     permutation/overlay paths in `uplift.py` are the least-tested part of the
     engine;
   * **already using per-civ `CivTechTrees/`**, so the layout conversion runs
     the other way (Rome at War only ever went monolithic -> folder);
   * **shipping a civ line-up that is not a subset of the base's slots** — the
     source of the whole naming / description / `civ`-and-tree retirement
     story of 26 Sep, and where the tool is thinnest;
   * **carrying its own `widgetui` that replaces files** (the merge and the
     atlas-sheet rules), with a companion case that carries none;
   * **shipping malformed side data** (the tolerant reader's four repair
     shapes) or its own shipped maps/campaigns (`probe_scenario.py`);
   * **depending on its own `terrain` / `terrain_restriction` rows** — those
     two spaces have no usable identity key and follow the target by design, so
     a mod that needs them is the one that would expose that limit;
   * **gating per-civ content through tech-tree nodes rather than `civ`** —
     the class found by `tools/probe_tree_leaks.py`.

   Triage is one command, read only, any number of paths (mod root or `dat`
   folder): `py -3.12 tools/triage_candidates.py <path> [<path> ...]`, which
   prints what the candidate is, how much of it actually *moved* against the
   installed game (the shift histogram - `+0x1870` means a patch that only
   appended), the references `verify` already finds out of range in the mod as
   shipped, and the int fields `audit` says the remapper does not touch. `--fast`
   skips the lineage pass (one parse per candidate instead of two plus
   alignment). `apply` into `data/scratch/` is the real test, and it re-reads
   its own output, so a build that cannot be parsed fails loudly. Cost note: a
   full build is ~170 s and DAT parsing dominates it, so keep one large mod for
   the GUI/atlas paths and prefer small ones to iterate on.

   **Candidates found (26 Sep 2026).** Triaged with `tools/triage_candidates.py`:

   * *Eternal Civilizations* (`mods/local/MODDB_Eternal Civilization`): DAT
     `VER 7.7`, 46 civs, 2,181 units, 15,001 graphics - and **no tech-tree files
     at all** (not monolithic, not per-civ), with only `unitlines.json` and
     `unitcategories.json` beside it. Internally consistent as shipped. Real ID
     drift: graphics `+3553 x1486` and `+916 x799`, units `+807 x55`, techs
     `+512 x15`. This is the strongest lineage test so far, and the first
     candidate to break something: its DAT carries names that are not valid
     UTF-8, which the vendored reader now decodes with `surrogateescape` (so an
     unchanged name still writes back byte-exact).
   * *Sovereigns of South Asia* (`mods/local/Sovereigns of South Asia - Data`,
     the graphics half is the sibling folder without `- Data`): `VER 8.8`, 60
     civs, per-civ `CivTechTrees/` with 4 files, drift graphics `+201 x599`,
     techs `+30 x12`. Exercises the folder layout the Rome at War uplift never
     went through.
   * *Dharma Expansion*: arrives only as an installer
     (`G:/Downloads/Dharma_Expansion.3.exe`, 664.7 MB) - a **FreeArc
     self-extracting archive**: a UPX-packed 85 KB stub, then the `ArC\x01`
     block signature at 84,992 and `lzma:1mb:normal:bt4:32` in the footer. So
     neither `innoextract` (it is not Inno Setup) nor 7-Zip can open it;
     FreeArc's `unarc`/`arc`, or PeaZip, unpack it without running the
     installer. `tools/probe_installer.py` identifies installers like this one
     from signatures alone, without executing anything.
  * `mods/local/MODDB_[SMX]Eternal Civilization` and
    `MODDB_[UI]Eternal Civilization` are **empty folders** (0 entries), so only
    the main Eternal Civilizations half is deployed.

   **The same candidates, measured by the triage runner.** The list above came
   from a hand pass with `tools/triage_candidates.py`; `tools/triage_mods.py`
   reproduces it in one command and adds what that pass did not have (report and
   table in section 4). Two corrections from it: Dharma Expansion is no longer
   only an installer - both halves are deployed in `mods/local` (`Dharma Data
   (Part 1 of 2)`, 494 files, and `Dharma UI (Part 2 of 2)`, 979 files, unpacked
   without running the SFX) - and Eternal Civilizations' 7.7 data set agrees
   100% with the Pre-Chronicles reference, so its lineage is a real 7.7 -> 8.9
   migration rather than a mod-internal one.

## 6. Constraints and gotchas

**The user's rules, which are firm:**
* Never modify their existing mods (`RaW data fix`, `RaW gfx fix`, the two Rome
  at War Graphics mods, `Rome at War AI`, `Rome at War Stock AI Fix`,
  `raw-datamod-uplift`), the official datamod under `mods/subscribed`, or any
  game installation file. My writes go to the workspace, plus the one test mod
  folder I created.
* **One mod, updated in place** — do not create a new folder per version; the
  version lives in `info.json`. Use `update-test-mod.ps1`.
* No speculative semantic changes. Say what is inferred and ask before acting.
* **The mod's own GUI artwork is out of scope for this project** (user, 26 Sep
  2026). `widgetui` atlas sheets can only be used as the game ships them — no
  mod ships `textures/atlas/*.dds` — so drawing Rome at War's own civ art would
  mean re-packing the sheets, and that belongs to the **Rome at War: Empires of
  Asia mod revival + expansion** project instead. Within this project: take the
  game's sheets (header *and* rows), keep the mod's non-atlas textures, and do
  not raise the re-pack as a task here.

**Technical gotchas:**
* `apply` **mutates its inputs in memory** (it adopts the source's civs and
  permutes their unit tables, and replaces the target's civ list). The migration
  analysis re-reads both sides from disk for exactly this reason —
  `context.source.dat` after `build()` is a half-permuted hybrid.
* Sandbox: the workspace is writable; the game's mods folder and the reference
  data are read-only, so installing needs escalation. `apply -o` and
  `--ui-mod-out` must both point inside the workspace.
* `apply` refuses a non-empty output directory without `--force` (a stale
  `civTechTrees.json` next to a converted folder is exactly the thing that ships
  by accident). `--force` clears `resources/` and `widgetui/`.
* A full rebuild is ~170 s (DAT parsing dominates). `tools/run_ui_merge.py` and
  `tools/rebuild_migration_report.py` re-run single stages without it.
* `tempfile` does not work in this sandbox (the temp dir is outside the writable
  roots and cleanup fails); tests create scratch dirs under `data/scratch`.
* `apply_patch` is finicky: multi-line context spanning a comment line, and
  added lines beginning with `<`, can make it fail. Use `@@` with no context
  lines for those edits. Also watch for duplicated `def` lines when inserting a
  function before another one.
* `verify` on the base data: 7,951,926 references, zero out-of-range — that is
  the evidence the declared reference schema is complete for the fields it
  declares. `audit` lists the int fields that are *not* declared.

## 7. Verification status

* 174 unit tests pass (`py -3.12 -m unittest discover -s tests -t .`).
* **Publish gate: green on both the build and the installed copy.**
  `py -3.12 tools/validate_build.py [mod] --companion <dir> --source <mod>`
  reports **16 pass, 9 notes, 0 fail** over 25 checks, twice: once against
  `test-mods/raw-datamod-uplift` + `test-mods/ui-companion`, once against the
  installed `raw-datamod-uplifted` `2026-09-26.29` + `raw-gui-uplifted`
  `2026-09-26.15`. Reports: `data/out/validation.json` and
  `data/out/validation-installed.json` (the console transcripts of the passing
  runs are `data/out/validation-run.txt` and `validation-installed-run.txt`).
  What it measures: `verify` (6,066,163 references, 0 out of range, self-index
  OK), civ effect indexes (0 problems), the DAT's own `VER 8.9`, every string
  id the mod used to name still resolving, patch content (6,940 additions since
  the base, 0 moved or lost), worker rows (11 workers, 0 rows missing), the
  civilization line-up (35/35), the display text (no two civilizations share a
  name or blurb, and every civilization shows the same text the source mod
  did), every source file accounted for in the build or the companion, side
  data (44 files, 69,559 declared ids, 0 out of range), tree files (34 for 35
  civs, none missing that the game has), companion files (4/4), atlases (40
  game sheets untouched, 0 rows moved; the 4 Gaia rows the engine asks for
  exist in the game neither, so they are a note, not a failure).
  The nine notes are the space sizes, the Mayans node id 31101, Gaia's tree
  file and four icon rows, the 286 undeclared int fields, and the 3,159 string
  ids that resolve to nothing - almost all of them ids the game's own data
  leaves dead too, measured rather than assumed (`dat/strings/absolute`).
* **Two defects the gate was extended to catch, both fixed in `2026-09-26.29`.**
  (1) *Civilizations showed another civilization's blurb.* The engine reads a
  civ's name and tech-tree description from the string ids the *vanilla* civ
  holding the slot carries, so `slot_name_overrides` rewrites those ids - and
  the mode datasets reuse one another's ids: Chronicles' Pompeii gives its
  Persian civ the base game's Saracens description id (120158), so the last
  writer won and Judeans showed the Persian text. Base-data ids are now claimed
  first and a mode id that names one of them is dropped with a note; the gate's
  `side/civ-text-unique` and `side/civ-display` fail on any recurrence.
  (2) *Heroes and a unique unit showed no name.* The patch renumbered key-value
  ids (the hero names moved 5xxx -> 21xxx; the Nubians' unique unit "Archer of
  the Eyes" 5568 -> 21323) and the mod's carried-over entries kept the old ids.
  `inherit_string_ids` and the civ-side `moved_string_ids` re-point them, but
  only on evidence: the id must be dead, the text it held on the base patch must
  be held *byte-identically* by exactly one id on this patch, and text the mod
  defines itself is never touched. 13 unit entries (457 fields, one per civ
  copy) and 1 civ field were re-pointed; 25 fields whose ids were dead on the
  base patch too were deliberately left alone, because filling those in would
  invent text rather than restore it.
* The bullets below name the installed title they were run against (`.17`,
  `.20`, `.21`, `.22`); they are earlier passes, not the current install. The
  current one is `.29` and every check above was re-run on it.
* The build re-reads cleanly (`apply` reparses its own output; an in-memory
  structure can be consistent while the bytes are not).
* `verify` on the installed data mod: 4,493,922 references checked, **no**
  out-of-range reference, self-index invariants OK. `verify` on the base data
  (7,951,926 references, zero out-of-range) remains the evidence that the
  declared reference schema is complete for the fields it declares.
* The 103 retired technologies (`civ = -1`, no research location) are checked in
  the *installed* mod with `tools/probe_neutralised.py`: nothing past the end of
  the civ array, and none of them names a research location, so none can appear
  in a building's panel. 93 are the out-of-range ones and 10 the tree-gated
  ones, the latter measured on both sides by `tools/probe_tree_leaks.py`. The
  data mod's installed title is `2026-09-26.17`.
* The civilization *display* checks out against the three data sets:
  `tools/probe_civ_display.py` shows every mod civ's slot reading the id that
  now holds its own description text, and `tools/probe_civ_icons.py` shows the
  companion's atlas sheets carrying the game's `MaxWidth`/`MaxHeight` with the
  game's boxes. Installed titles: data mod `2026-09-26.20`, companion
  `2026-09-26.14`. Not yet confirmed in game by the user.
* The companion's own numbers: `icons.json` leaves 788 icon ids unresolvable —
  exactly the count in the game's own file, so the merge adds none.
* Confirmed **in game** by the user: civilisation names, tech trees, civ
  content, the terrain change, and — on the previous companion build — the GUI
  merge: tech-tree bleed, black-box icons and the literal `<b>` markup. The
  current companion build has not been looked at in game yet; item 1 of
  section 5 is what to check.
* Civ icons, in game: the picker's tiles are drawn from the data mod's
  `tech_tree_image_path` PNGs resolved through the mod list (a lower-priority
  mod that ships `menu_techtree_celts.png` hijacks the Britons/Iceni tile — that
  was the Dharma Expansion pair, installed and since disabled by the user), and
  the tech tree's civ list draws the rows the engine composes from each civ's
  name. With those rows built (`IceniIcon` + its three button states, plus the
  two graphics-mod state rows), `tools/probe_civ_rows.py` on the installed
  companion reports every civ complete except Gaia. Installed titles: data mod
  `2026-09-26.20`, companion `2026-09-26.14`. The user is to confirm the
  Britons row in game; `data/scratch/iceni-row-art.png` shows the four rows
  drawing the Celts roundel the wiki reference uses for that civilization.
* Triage tooling, verified on the real mod set: `data/out/triage-report.json`
  (97 KB) is the report of the five-candidate run in section 4;
  `data/cache/triage` holds 13 MB of cached facts and turns a ~170 s cold run
  into ~2 s (`13 hit, 0 miss, 0 written` on the second run).
  `tools/probe_triage_readonly.py` reports 0 added / 0 removed / 0 changed over
  494 + 979 + 18 files across the three candidates it was pointed at, so the
  read-only claim is measured, not asserted. The report and cache are numbers
  from the installed mods, not yet re-checked after any mod update — re-run
  with `--refresh` for that.
* Patch content, verified on the installed build: `tools/probe_patch_content.py
  "…\raw-datamod-uplifted" --based-on "…\Pre-Chronicles"` reports **0 of the
  patch's 6980 additions missing or moved** (18 of them are civilizations,
  which the plan hands to the mod and the probe allows by default). `apply`
  prints the same check as `content kept from the patch:`. The installed data
  mod is `2026-09-26.20`, rebuilt from the same plan
  (`data/out/plan-follow-game.json`); the GUI companion is untouched at
  `2026-09-26.14`. Not yet confirmed in game — the maps that crashed with the
  Three Kingdoms trees and neutral units are what to try.
* Era, replacement and worker-task work, verified on the installed build
  (`2026-09-26.21`, 2 files added): `apply` reports `content kept: every entry
  of the compared data set is there`, `worker task rows inherited from the
  patch: 980 rows over 6 unit ids`, `eras.json: antiquity: dropped 4 display
  overrides whose technology the uplift replaced` and `objreplacement.json:
  dropped 2 object replacements whose object the uplift replaced`. Read back
  from the file: the built villager carries
  `(action=110, unit=2592/2594/2595, resource=15)` and the class-65 shellfish
  row, the hunter carries `(action=110, unit=2589, resource=15)`, the built
  `eras.json` has `antiquity` with 50 era-exclusive ids and 35 overrides (was
  39), and the built `objreplacement.json` has 6 of the game's 8 objects. The
  installed files are the same bytes the build produced.
* Civ effect indexes, verified on the installed build (`2026-09-26.22`): every
  civ's `tech_tree_id` names its own `<Civ> Tech Tree` effect (Gaia 0 commands
  by design, the rest 38-175) and its `team_bonus_id` its own `<Civ> Team
  Bonus`; `verify` reports no out-of-range reference and `civ_effects` is empty.
  Before the fix the same check named Han (`tech_tree_id` 1771 past the end of
  1738 effects, `team_bonus_id` 1772 likewise) and degenerate trees for the
  Seleucids, Kushan and Gupta slots.

## 7. Units a civilization can train but its tech tree does not name (2026-09-30.38)

Reported from the game: "several civs are able to train units such as Flemish
Militia, Polemarch, some Puru units ... that are outside their tech tree". Two
independent defects, both measured and both fixed; the installed pair now
reports **27 checks, 16 pass, 11 note, 0 fail**.

### The measurements that matter

* `Unit.enabled` / `Unit.disabled` are **inert** in DE: across the game's 2693
  units they only ever hold `0` or `1`, and `disabled` is 0 everywhere. The
  handoff's earlier plan ("point `unit.enabled` at a technology parked on
  Gaia") would have changed nothing. `Unit.civilization` is 0 everywhere too.
* The per-civilization unit tables are effectively identical for these units:
  only 4 slots differ between Gaia's table and any civilization's.
* What actually gates a unit is a **"make avail" technology**: an effect whose
  command is `type 2` (`a` = unit, `b` = 1 enable / 0 disable). `Samurai (make
  avail)` is scoped to the Japanese, `Tarkan (make avail)` to the Huns,
  `Xianbei Raider (make avail)` to the Wei - and the game gives the rest to
  everyone with `civ = -1` while the *tech tree* decides who reaches them
  (`Champi Scout (Make avail)` is `civ = -1` but sits on a Barracks and is
  named by 4 of 62 trees).

### Defect 1 - a mod technology was left running the patch's effect

`_place_space` put the placed entries of a space into `roots` (the objects whose
references get remapped) but **not** the entries held at their own index; the
unit space already rewrote both. So a mod technology the lineage could not place
kept its old `effect_id`, and if the patch had displaced that effect the
technology ran whatever the patch left there: `Strogulla Fishing Ships Enabler`
(Cretans) ended up running `Lou Chuan (make avail)`, `Cult of Zalmoxis Enabler`
(Dacians) ran `Xianbei Raider (make avail)`, `Combined Arms Tactics Enabler`
(Macedonians) ran `Jian Swordsman (make avail)`. **66 of the mod's 1358
technologies** ran the wrong effect; after the fix, 0
(`data/audit/tech_effect_pairing.py`, which pairs on (name, civ) so the base
data's duplicate `New Research` / `Unused` names are not mistaken for
mismatches). `remapped_refs` 87423 -> 87569.

### Defect 2 - patch "make avail" records handed regional units to every civ

`_neutralise_foreign_civ_refs` only considered patch technologies that carry a
research location, and the make-avail records carry none (`-1`), so they were
never examined. Fourteen of them are `civ = -1`, i.e. every civilization: a
Varangian Guard, a Mounted Crossbowman, a Rocket Cart, a Lou Chuan, a Champi
scout and friends became trainable by all 35 mod civilizations. The rule is now
the one already applied to researchable technologies, read off the units: a
patch technology whose enable commands name *only* units the game gates per
civilization (its trees name the unit for fewer civs than it has) that no mod
tech tree names is parked on Gaia. `civ_refs_neutralised` 322 -> 336, and the
new `dat/unit-scope` check reports 0.

### Defect 3 - parking `civ` is not a retirement, and that is why the gold came back

Reported from the game right after `.38` was installed: "how come the infinite
gold bug is back?", plus "Town Centers still offer Flemish Militia". Both are
one cause, and it is the assumption `.31` rested on.

**`civ = 0` does not make a technology inert.** What makes the base data's own
unreachable records inert is that they carry *nothing*: all 87 `New Research`
placeholders and `Wonder Built` point at `effect_id = 0`, an effect with zero
commands, and the one real bonus parked that way (`C-Bonus, Docks garrison`)
has `effect_id = -1`. There is no evidence anywhere in the shipped data that a
`civ = 0` record cannot be granted. The uplift parked 322-336 records there and
left every one of their effects in place, so:

* `C-Bonus, Razing Bounty` (civ parked on 0) still added its 250 of resource
  291 for every player, and the mod's Town Center row
  `(action_type 151, resource_out 3, resource_multiplier 291)` turned that into
  unbounded gold from the first seconds of a match - the `.30` bug, unfixed
  since `.31`;
* `Flemish Militia (make avail)` (civ parked on 0) still enabled
  `FLEMISHPIKEMAN2` for every civilization, and the mod's own copy of that unit
  is trained at its Town Center - hence "Town Centers still offer Flemish
  Militia". The mod's trees name that unit nowhere (0 of 34, and 0 of 62 in the
  game's), so no civilization declared it.

Indexing note: `data/audit/foreign_unit_availability.py` read
`units[location.unit_id]`, and a train location of `-1` wrapped to the *last*
unit in the table, which is where its "trained at `Peltast Dead` /
`NORSEBANNER`" reading came from. Use `data/audit/unit_train_locations.py` or
`name_lookup.py` instead.

**Fix**: a retired record is now pointed at the same empty effect the base
data's own parked records use (`_blank_effect_id` in `uplift.py`), as well as
having its `civ` parked and its research locations stripped. Verified on the
installed `.39`: 0 records parked at civ=0 with no research location carry any
effect commands.

### Gates and tools added

* `dat/unit-scope` in `tools/validate_build.py` (needs `--source`, like
  `dat/civ-scope`): fails when a patch technology only hands out units the
  patch gates per civilization and no tree in the build names. It reports
  separately from `dat/civ-scope`, so the two leak shapes cannot hide behind
  each other.
* `dat/retired-inert` (needs `--source`): fails when a technology the build
  parks at `civ = 0` with no research location, which no tree in the build
  names, still carries an effect. This is the check that would have caught the
  gold bug before `.31` shipped.
* `TechTreeMap` now carries the unit side too (`units_named_by_mod`,
  `units_mentioned_by_game`, `leaks_unit`), built from `Node ID` on every node
  whose `Node Type` is not a research node.
* Read-only probes, all under `data/audit/`: `unit_gating_probe.py`,
  `unit_per_civ_tables.py`, `unit_availability_sources.py`,
  `unit_enable_commands.py` (`--census`, `--enabled-list`), `unit_civ_gate_effect.py`,
  `unit_enable_diff.py`, `unit_leak_candidates.py`, `unit_enabler_retire_plan.py`,
  `mod_tech_effect_integrity.py`, `tech_effect_pairing.py`,
  `effect_placement_check.py`, `tech_civ_histogram.py`, `tree_node_listing.py`,
  `tree_node_types.py`, `tech_detail.py`, `effect_command_census.py`.
  Note: `foreign_unit_availability.py` indexes `units[location.unit_id]`, and a
  train location of `-1` then wraps to the *last* unit in the table - that is
  where its "trained at `Peltast Dead` / `NORSEBANNER`" reading came from, not
  from the data.

### To try in game

The civilizations that were leaking (`Cretans` -> Lou Chuan, `Dacians` ->
Xianbei Raider, `Macedonians` -> Jian Swordsman, `Illyrians` -> Liao Dao, plus
Varangian Guard / Mounted Crossbowman / Rocket Cart in everybody's Barracks or
Dock) should now be back to what the mod's own trees declare, and the mod's own
enablers (Strogulla fishing ships, Cult of Zalmoxis, Thureophoroi, Crenan
Pirates, the Cothon techs) should do what they did before the uplift.

Installed: data mod `2026-09-30.38` (DAT sha256 in
Installed: data mod `2026-09-30.39` (DAT sha256 in
`data/out/update-manifest-raw-datamod-uplifted_20260930-39.json`); companion
untouched at `2026-09-29.18`. Build under repair is
`test-mods/raw-datamod-uplift-repair3`; the gate on the installed pair is
28 checks, 17 pass, 11 note, 0 fail.
### Defect 4 - the map's own objects were the older patch's records (2026-09-30.40)

Reported from the game: **no herdables, no forage bushes and no boars on random
maps at all** - the objects absent, not invisible - while campaigns were fine.

The map scripts scatter those objects **by number**: `resources/_common/drs/
gamedata_x2/*.rms` says `#const SHEEP 594`, `#const BOAR 48`, `#const
BERRY_BUSH 59`, `#const DEER 65`, `#const GOLD_MINE 66`, and so on - 50 such
ids across the shipped scripts. Whatever record the DAT holds at that id is what
the generator creates and validates, and campaigns, which place objects from a
scenario, do not go through that validation.

The uplift was carrying the *mod's* copy of each of those records - i.e. the
older patch's record, since a total conversion inherits the whole patch it was
built on. Measured against the current game, `SHEEPG` differed in 40 fields
(the mod's copy carries a fifth task row the game's herdables do not, and
`bird.tasks[0].search_wait_time` 0.0 against the game's 37161.0), `GOAT` /
`Cows` / `TURKYG` in 38, `BOARX` in 6, `FORAG`/`FORAGM` in 3
(`dead_unit_id = -1` where the game names a stump, `undead_graphic = -1` where
it names a dead plant), and the huntables in 3-4 - including
`terrain_restriction` **row 1** where the current game's deer names **row 7**,
because the mod's row numbering came from its own 35-row table and the build
ships the game's 54-row one (that space is `target` in the plan, so those unit
references are never remapped).

**Fix** (`_adopt_map_object_records`): the ids the shipped scripts place are
read from the game's own scripts (`map_object_ids`), and for each of them the
record the patch ships is used, in every civilization's unit table. Scoping by
the scripts rather than by unit class matters - the class of a huntable also
covers wolves, lions and tigers the mod has every right to have changed, and
"somebody can train it" covers nothing either, because the game gives the
herdables a Town Center train location. Everything else the mod ships is
untouched. Verified: all 50 ids now match the current patch field for field
(`data/audit/food_units_audit.py`), and `dat/map-objects` is a new gate that
fails when any of them is not the current patch's record.

Installed: data mod `2026-09-30.40`; gate on the installed pair is 29 checks,
18 pass, 11 note, 0 fail. Build under repair is
`test-mods/raw-datamod-uplift-repair4`.

