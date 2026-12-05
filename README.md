# aoe2-uplift

Moves an Age of Empires II: Definitive Edition **data mod** forward onto a newer
game patch or expansion, with the author deciding where each unit lands.

The motivating case is lifting a pre-Chronicles mod onto a post-Chronicles game,
where the tech tree moved from one `civTechTrees.json` to a `CivTechTrees/`
folder with a file per civilization, `linkedTechs.json` grew a set of linked
tech groups, and the ID space shifted.

## Why this is not a copy job

A DE data mod ships whole files — a complete `empires2_x2_p1.dat` plus JSON side
data — so when the game patches, the mod's files are simply stale. Two things
break, and only one of them is obvious.

The obvious one is missing content: units, techs and units added by the patch
are absent.

The subtle one is **ID drift**. Every unit, graphic, sound, tech and effect
lives in an array, and its position *is* its ID: a unit's `dead_unit_id`, a
building's `construction_graphic_id`, a tech's `effect_id`, an effect command's
unit reference, a scenario trigger's unit ID all point at positions. When a
patch inserts one entry, every later ID moves by one, and a mod that referred to
`1500` now refers to something else. Nothing errors — the game just behaves
wrongly, often subtly.

`aoe2-uplift` rebuilds the mod on top of the new data: the patch's skeleton is
kept (so new fields and content survive), the mod's entries are placed at the
IDs the author chooses, and every internal reference is rewritten to match.

## What the real patch levels actually changed

Measured from archived reference game versions (`AOE2_REFERENCE_DIR`) with
`tools/compare_versions.py`:

| | Pre-Chronicles<br>18 Jul 2024 | Chronicles patch<br>22 Oct 2024 | Post-Chronicles<br>14 Nov 2024 | Installed<br>now |
| --- | --- | --- | --- | --- |
| DAT format version | `VER 7.8` | `VER 7.8` | `VER 7.8` | `VER 8.9` |
| units | 1901 | 2382 | 2382 | 2750 |
| techs | 981 | 1268 | 1268 | 1510 |
| effects | 981 | 1218 | 1218 | 1500 |
| graphics | 12731 | 15794 | 15794 | 21001 |
| `linkedTechs.json` | absent | 2 KB | 2 KB | 4 KB |
| tech tree | monolithic `civTechTrees.json` | same | same | `CivTechTrees/` folder |

Three things follow, and they change what "uplift" has to mean:

1. **The Chronicles patch itself appended, it did not insert.** Everything that
   existed before kept its ID: the shift histogram for units, techs and effects
   across that boundary is `delta 0` for every pre-existing entry, with 512 new
   units added at the end. The ID-drift problem people fear is real in general
   but it is not what happened here.
2. **What the Chronicles patch added was new files**: `linkedTechs.json`
   appears for the first time, along with `eras.json`, while
   `civTechTrees.json` stayed monolithic and grew.
3. **The format version changed later.** `VER 7.8` became `VER 8.9` after
   November 2024; that is when the per-civilization `CivTechTrees/` folder
   appears, and it is when the unit, task and tech record layouts gain fields.
   A `VER 7.8` mod loaded against a `VER 8.9` game is a *layout* mismatch, not
   just a stale copy.

So a pre-Chronicles mod uplifted to a 2024-era "post-Chronicles" game is mostly
a matter of adding the new side-data files and the new content. Lifting the same
mod to today's game additionally needs the records migrated to the `VER 8.9`
layout and the tech tree converted to per-civilization files.

The official Rome at War datamod is `VER 7.8` with 35 civilizations and 2535
units, and contains 92% of the pre-Chronicles base's units by identity - so
`Pre-Chronicles` is the base it was built on, and its lineage can be computed
exactly rather than guessed.

## Quick start

```
# what is this data set?
py -3.12 tools/uplift.py describe "<data dir>"

# how do the two versions line up, per ID space?
py -3.12 tools/uplift.py lineage "<old data dir>" "<new data dir>" -v

# write the plan the tool proposes, then review and edit it
py -3.12 tools/uplift.py plan "<mod>" "<new game data>" -o uplift-plan.json
py -3.12 tools/uplift.py review "<mod>" "<new game data>" --plan uplift-plan.json

# build the uplifted mod
py -3.12 tools/uplift.py apply "<mod>" "<new game data>" -o out --plan uplift-plan.json

# check any data set for broken references and cross-civ unit type mismatches
py -3.12 tools/uplift.py verify "<data dir>"

# repack companion SD/UHD graphics mods with clean widgetui materials
py -3.12 tools/uplift.py repack-gfx --game "<new game data>" --materials-mode merged -o out-gfx

# uplift a standalone .aoe2scenario, .aoe2campaign, or campaign mod folder
# using the ID maps emitted by `apply` (requires `pip install AoE2ScenarioParser`)
py -3.12 tools/uplift.py uplift-scenarios "<campaign mod or scenario>" -o out-campaign --report out.reports/uplift-report.json
```

Tools and tests auto-discover local AoE2:DE installs, Steam mod folders, and
sibling reference data via `aoe2_uplift.paths`, and accept environment
overrides `AOE2_GAME_DATA`, `AOE2_MODS_DIR`, and `AOE2_REFERENCE_DIR`.

A "data dir" is either a mod folder (containing `resources/_common/dat`) or the
`dat` folder itself.

`apply` writes a ready-to-use mod tree under `out/`. What it decided —
`uplift-report.json` — is written **beside** that tree, in `out.reports/`,
along with `migration-report.json`: the reports name absolute paths, so they
are for the person running the uplift and never travel inside the mod.
`--report-out <dir>` moves them. `apply` refuses to reuse a non-empty output
directory unless given `--force`, because a stale `civTechTrees.json` left next
to a converted `CivTechTrees/` folder is exactly the kind of thing that ships
by accident; `--force` also deletes diagnostics older builds left in the tree.

The output is a **standalone mod folder**: it gets its own `info.json`
(`--mod-title`, `--mod-author`), so it can be dropped into the game's local
mods directory and enabled. It is never written into the mod it came from, nor
into the game's own data.

The mod's GUI layer is a second output, because it cannot live in a data mod.
Pass `--no-ui-layer --ui-mod-out <dir>` and the same run also writes a regular
mod containing only the merged `widgetui` files — see *The GUI layer* below.

## What you need to supply

* the **mod** as it exists today, and
* the **new game data** (`resources/_common/dat` from the patched install).

Strongly recommended:

* the **old base game data** — the `resources/_common/dat` the mod was built
  against, saved before the patch. Lineage between old base and new base is then
  computed for the vanilla line-up, which is exactly what the shift is defined
  on. Without it the tool instead aligns the mod directly against the new base,
  which works well for a mod that keeps the vanilla line-up and degrades for a
  total conversion.

Pass it as `--based-on`:

```
py -3.12 tools/uplift.py apply "<mod>" "<new game data>" \
    --based-on "<old base game data>" -o out
```

The tool reports how much of that base the mod still contains. A low figure
means the mod was not built on that base and the lineage does not describe how
the mod was made, so it says so rather than placing entries by a mapping that
does not apply.

## How the author decides

`review` opens a local page, one tab per ID space. Each row is an entry and the
ID the lineage proposes for it, flagged by how confident that placement is:

| mark | meaning |
| --- | --- |
| unmarked | the entry was matched by identity; the proposal is certain |
| amber | placed by interpolation between two matched anchors — check it |
| red | no destination ID at all |
| green | the author pinned it |

For each row the author can `keep id` (pin the entry at the ID it has), `drop`
it, `move` it to a specific ID, or return to `auto` to accept the lineage. Free
target IDs are listed so there is somewhere obvious to move things to.

Decisions are written to the plan file as they are made, so the plan can live in
the mod's repository and be reviewed as a diff. Every action is a policy or a
per-ID override; **no game data is stored in the plan**.

Plans have three levels:

* `policy` per space — `follow` (use the patch lineage), `source` (keep the
  mod's array as-is) or `target` (take the patch's array).
* `overrides` per ID — a new ID, `"keep"`, or `"drop"`.

Civilizations default to `source`: a data mod defines its own line-up, and
following the patch's would append the patch's civilizations onto the mod.

## How the shift is worked out

1. **Identity keys.** Each space has a stable key — a unit's internal name plus
   its type, a graphic's name, a tech's name
   (`src/aoe2_uplift/identity.py`). Positions are not stable across patches;
   these are.

   Which fields make a *bad* key is as important as which make a good one.
   `language_dll_name` looks identifying but patches renumber string ids: of the
   1838 units that kept their name between July 2024 and today, 83 changed it
   (for example `DWOLF: 5553 -> 21316`). Using it as identity silently loses
   those matches, which showed up as 110 phantom deletions until it was
   removed. `hit_points` and friends are balance data and change by design.
2. **Alignment.** The two arrays are aligned on those keys
   (`difflib.SequenceMatcher`), giving matched anchors plus the insertions and
   deletions between them.
3. **Placement.** Matched entries map exactly. Unmatched entries are placed by
   interpolating between neighbouring anchors and marked *inferred*; a candidate
   that another entry already claimed is left unplaced rather than guessed,
   because a wrong guess that overwrites a real entry is worse than a row the
   author has to look at.
4. **Reference rewriting.** Every declared ID reference is rewritten through the
   final tables, and only inside entries that were moved from the mod. Entries
   inherited from the patch are already in the new ID space, and running an
   old-to-new map over them could alias them onto something else.

## Structural rules the tool encodes

These were derived from the shipped data and are the difference between an
uplift that works and one that looks fine and misbehaves:

* **`unit_headers` is indexed by unit ID.** The legacy per-unit command table
  holds 1701 entries (units run to 2750), and a unit's task list must move with
  the unit. It follows the unit mapping rather than being aligned on its own.
* **`id`, `copy_id` and `base_id` are self-indexing, not references.** They must
  equal the entry's own array position. Verified across the base data, the
  Chronicles mode data and a large total-conversion mod.
* **A space the mod owns is permuted, not overlaid.** When the mod owns an
  array, source and destination are the same list; writing entries to their new
  slots without clearing first leaves every moved entry in two places.
* **Unmapped mod entries are held at the ID they already have** rather than
  dropped, as long as nothing else claimed that slot and the plan did not drop
  them. Silently discarding mod content is the worst outcome for a file the mod
  ships; the report lists every entry this happened to.
* **Content the patch added since the mod's base keeps its ID, and the mod's
  entries move around it.** A mod written for an older patch has never seen the
  units, trees, animals, graphics and techs that patch added, so where the
  lineage can only *guess* at an ID, that guess must not take a slot holding
  patch-introduced content: the game addresses that content by ID (a map places
  its trees and neutral animals by ID), and overwriting it is what crashed maps
  that use the Three Kingdoms trees and neutrals. Such entries are moved into
  free space - slots empty in *every* table of the space, then past the end of
  its longest one - and every table of a space (one unit table per
  civilization) uses the same decision, so the ID layout stays one layout.
  `apply` then checks itself: it writes down what the patch had before it
  starts, and reports anything that is no longer at its ID. A build that lost
  patch content fails that line, and `tools/probe_patch_content.py` runs the
  same check against an installed build.
* **A worker's capabilities are its `bird` task list, and the patch's new
  content needs rows there.** "Villagers can gather from oysters", "can fight
  snakes" — that is one `bird.tasks` row per target unit (or per target class)
  on the villager, the fishing ship or the hunter, and a mod written before the
  patch added those units has no row for them. The uplift collects the rows the
  *game's* own copy of each worker has for units the patch introduced, keeps
  only the ones that carry a resource (a gathering or hunting row, never an
  attack or build row), and adds them to the output's worker where it already
  does that kind of action. `apply` reports the rows it inherited.
* **Spaces whose entries must share one shape are never mixed.** Terrain
  restrictions carry `terrains_used` in a single header field, read from the
  *first* entry and applied to all of them. Keeping one mod entry (118 terrains)
  alongside the patch's 200-terrain entries desyncs every byte after it - while
  the in-memory data still looks perfectly consistent.
* **Effect-command parameters are typed per command type.** See below.

Because of that last point, `apply` **reads its own output back** and verifies
the reparsed file, not only the structure it built in memory.

### Effect commands

Effect commands store three int16 parameters and a float whose meaning depends
on the command type — this is where unit IDs hide. The table in
`src/aoe2_uplift/effect_commands.py` comes from the published GenieTooling
reference and was checked against the shipped 8.9 data. Two entries are worth
calling out because the reference alone would mislead:

* `101`/`103` (tech cost / tech time modifier) take a **tech** ID in `a`, not a
  unit ID, even though the values overlap the unit range.
* `102` ("disable tech") takes the **tech** in `d` and a **unit** in `a`. The
  reference calls `a` a tech id; base data has `a = 1795` (Dromon) alongside
  `d = 903..911` (Hulk, Carrack, Carvel Hull), and every other set `a` resolves
  to a unit (BDGAL, KIPCHAK, ELEITIS, SDGAL, BGCC). Treating it as a tech would
  silently corrupt naval tech disables and several civilization bonuses.

Two civilization fields look like technologies and are not: `Civ.tech_tree_id`
and `Civ.team_bonus_id` both index **`effects`**. The data says so by content -
the effect a civ's `tech_tree_id` names is `<Civ> Tech Tree` (tens of commands),
its `team_bonus_id` effect is `<Civ> Team Bonus`, and the technology at the same
index is unrelated (the game's Britons: effect 254 is "BRITONS TECH TREE", tech
254 is "Light Cavalry"). Remapping them through the tech table left them inside
the effects table often enough to look valid while pointing at somebody else's
record, and `verify` only noticed when one landed past its end.

## Side data

`apply` rewrites the JSON the game reads next to the DAT, and converts the tech
tree layout to match the target:

* `civTechTrees.json` (monolithic) is split into `CivTechTrees/<CIV>.json`;
  `--layout monolithic` converts the other way.
* `linkedTechs.json`, `unitlines.json`, `unitcategories.json`,
  `sharedbuildings.json`, `dropsites.json`, `objreplacement.json` and
  `civilizations.json` have their ID references rewritten.
* `eras.json` names technologies too — a set of era-exclusive technologies and
  per-technology display overrides (name, icon, description). A mod that ships
  its own copy keeps it, rewritten. When it does not, the *game's* copy applies
  to the mod's data, so it is taken from the game and **pruned** rather than
  written whole: the era-exclusive list is dropped for every era set the mod's
  own civilizations declare (it excludes content those civilizations need, and
  that is the "some techs do not work" failure), and display overrides whose
  technology the uplift replaced are dropped instead of labelling the mod's tech
  with the game's name and icon. `objreplacement.json` is treated the same way:
  a replacement naming a unit the uplift replaced is dropped, because the game
  would swap in something the file's author never saw.

Only keys listed in `jsondata.KEY_REFS` are rewritten — path-qualified where a
name like `TechId` means a tech in one file and something else elsewhere. The
side-data files the mod ships that are *not* declared are listed in
`jsondata.NOT_DAT_IDS` with the reason (AI tuning constants, enum values, string
ids, campaign presentation geometry...), and their numbers are still scanned
under an `unknown` space so a reference is never silently unknown.

Files are read leniently, because the game is lenient and shipped data relies on
it. Observed in real files:

* **trailing commas** in objects and arrays — the official Rome at War datamod's
  `hotkeys.json` and `futuravailableunits.json` both have them, so a strict
  parser refuses two files the game loads happily;
* a top-level object **closed early and then continued**, with the following
  members separated by nothing at all (`unitcategories.json`);
* members with no comma between them (`unitlines.json`).

Two of those files are not well formed even for a lenient reader — they have
mismatched closing brackets — and are repaired by `tolerant_json.repair()`
before use. The repair knows four defect shapes (an unclosed container, a
trailing comma, a missing comma, and an object closed before the enclosing
list's comma) and **returns the file untouched unless the repaired text parses
strictly**, so it can never make a file worse than it found it. That is what
made the Rome at War datamod's `futuravailableunits.json` and `hotkeys.json`
rewritable at all — 7,094 and 46 ids — where before they were shipped stale.
For the files that are merely malformed, the reader reports exactly what it had
to tolerate: `tolerated non-standard JSON: 5 x missing comma, 1 x premature
closing brace`.

## The GUI layer

A mod's `widgetui/*.json` **replaces** the game's file of that name, so an older
mod's copy silently drops every entry the patch has added since — that is what
the black boxes on tech-tree nodes and the misaligned resource bar are made of.
`widgetui.py` merges the mod's GUI over the game's instead:

* tables are unioned on their identity key (`Name`, or `RefName` for the image
  tables under `AtlasTextures`), and the mod wins where both define an entry;
* the game's atlas rows win for images the game already knows, because those
  rows describe an atlas *the game* ships; rows only the mod has are left
  exactly as the mod wrote them;
* two kinds of row the game asks for by a civilization's *name* are rebuilt when
  no source defines them: `<Civ>Icon` and `IconsMenuTechtree<Civ>` with its
  `Hover`/`Pressed` states. A civilization that borrows another's artwork
  (Rome at War's Britons slot is its Iceni civilization, declaring the Celts
  art) gets them on the game's own box for that art, and state rows whose
  artwork the mod ships are packed from it — without either, the material names
  a row no sheet holds and the icon is drawn from an unset box;
* an icon id naming artwork nothing provides falls back to the game's entry —
  unless the game has nothing to offer either, in which case it is left alone
  and counted;
* `screentechtree.json` and `techtreepreviewpanel.json` are layout: widget trees
  with positions and children, not tables. They are taken **whole from one
  source**, because merging two versions duplicates widgets and leaves a
  background that no longer covers the screen;
* the widget *types* in those layouts are then adopted from the game, which is
  what makes the tech-tree description render its `<b>` markup instead of
  printing the tags literally.

The merged layer has to travel in its own **regular** mod, not in the data mod:
the game activates a dataset mod when a game is *created*, while `widgetui` is
read from the *enabled* mods at startup, so a copy inside a data mod is inert
and the copies the graphics mods ship win instead.

```
--no-ui-layer                       the data mod ships no widgetui/ at all
--ui-mod-out <dir>                  write the merged layer as its own mod
--ui-mod-title "<title>"            what to call it
--ui-mod-version "<version>"        its build version
--ui-mod-description "<text>"       its Description, verbatim
--ui-from "<mod root>;<mod root>"   extra mods whose widgetui to merge in
```

`--mod-title`, `--mod-version` and `--mod-description` do the same for the data
mod's own `info.json`. Descriptions are written verbatim, and the generated
default names no file-system path — the mod blurb is for the mod manager, while
the build's provenance goes in `uplift-report.json`.

`tools/build_ui_companion.py <dir>` does the same for the Rome at War graphics
mods without rebuilding the DAT.

## Triaging candidates

Choosing the next mod to take on is a measurement, not a guess. The triage
runner reads a list of candidate mod folders and reports, for each one, what
the uplift would face — without a plan, an output, or a write anywhere inside a
candidate:

```
py -3.12 tools/triage_mods.py <mod> [<mod> ...]
py -3.12 tools/triage_mods.py <mod> --based-on "<base data dir>"
py -3.12 tools/triage_mods.py <mod> --based-on "<mod>=<base data dir>"
py -3.12 tools/triage_mods.py <mod> --bases-from "<root of reference patches>"
```

It runs the equivalent of `describe`, `lineage`, `audit` and `verify` per
candidate and writes one JSON report (`data/out/triage-report.json`) plus one
comparison table. Per candidate the report carries the DAT version and the
sizes of the major ID spaces, the declared and inferred source patch, the share
of each reference patch the candidate still contains, the civilization count
and lineup differences, the tech-tree layout (monolithic or per-civilization),
the side-data inventory, the `widgetui` inventory, the scenarios, campaigns and
random map scripts it ships, terrain and terrain-restriction differences,
malformed JSON the tolerant reader had to repair, `verify` failures, the fields
`audit` says the remapper does not touch, and the exact / inferred / unmapped
lineage counts per ID space.

The last column is the one triage exists for: which of the tool's own code
paths a candidate would exercise that nothing else in the run does (per-
civilization versus monolithic tech trees, a GUI layer, scenario terrain,
out-of-range references, undeclared effect commands, ...). `untested_paths`
lists the paths *no* candidate in the run reaches.

Parsing a DAT is the expensive part of every stage (~30 s for a total
conversion), so the measurements that need it are cached under
`data/cache/triage` keyed by file content: a second run over the same mods
parses nothing. `--refresh` ignores the cache. `tools/probe_triage_readonly.py`
is the check that triage really is read only — it fingerprints every file in
each candidate before and after a run and compares.

`tools/triage_candidates.py` remains the print-only prototype of this (same
measurements, no report, lineage shifts per space printed as a histogram).

## What is verified

`verify` walks every declared reference and checks it resolves inside its own
array, and that self-index fields match their positions. On the shipped base
data that is **7,951,926 references with zero out-of-range findings**, which is
the evidence that the reference schema is complete for the fields it declares.

`audit` lists the integer fields that are *not* declared, so a gap is visible
rather than silent:

```
py -3.12 tools/uplift.py audit "<data dir>"
```

`apply` runs the same checks on its own output before writing.

## Held, dropped and collision classification

Every build writes `migration-report.json` into the build's `.reports/` folder
beside the mod tree (never inside it). It exists because the two awkward
decisions an uplift makes are "hold this record at the ID it already has" and
"drop this one", and neither is defensible without evidence.
For each record the report answers:

| question | field |
| --- | --- |
| Is the numeric ID also occupied by a different record in the current base? | `target_record_kind`, `target_record` |
| Does the raw mod's own DAT reference it, and from where? | `raw_mod_dat_refs`, `referenced_by` |
| Does the mod's JSON side data reference it? | `raw_mod_sidecar_refs` |
| Does the generated side data reference it? | `generated_sidecar_refs` |
| Does the current base use that ID, in its DAT or side data? | `current_base_dat_refs`, `current_base_sidecar_refs`, `current_base_slot_used` |

and derives a verdict:

| classification | meaning |
| --- | --- |
| `shadows_base_content` | held at an ID where the current base has a *different* record — modern content is being replaced |
| `collision_free` | held where the base has nothing, or past the end of the base array |
| `same_record_as_base` | held where the base has the same record; no conflict |
| `dropped_but_referenced_by_mod` | dropped while the mod still points at it — needs a decision |
| `orphan_unused` | dropped, unreferenced anywhere |
| `orphan_base_uses_that_id` | dropped and unreferenced by the mod, but the base uses that ID |

Both sides are re-read from disk for this analysis, because the uplift mutates
what it is given: the target's civilization list is replaced, and because the
mod owns its unit tables the source's unit tables are permuted in place. A
report built from the mutated objects would describe a half-permuted mod.

If a side-data file cannot be parsed at all, its key/value pairs are recovered
by pattern scan so reachability is not silently unknown. A hit whose key is not
in a declared schema is recorded under the `unknown` space: evidence that the
number is used, and no evidence about which space it belongs to.

`tools/rebuild_migration_report.py <build>` recomputes this report for an
existing build without redoing the multi-minute DAT rebuild.

## Known limits

* The GUI layer is merged, and civ icons resolve through the game's own
  `widgetui` atlas sheets — no mod ships `textures/atlas/*.dds`, so the tool
  takes those sheets as the game writes them and a mod's own civ artwork is
  not drawn. Authoring or re-packing GUI artwork is out of scope here (it
  belongs to the Rome at War: Empires of Asia mod project).
* The effect-command table covers what the published reference and the shipped
  data agree on. Types not listed carry no references the tool rewrites;
  `audit` and the type inventory in `tools/probe_effect_matrix.py` are the
  starting point for extending it.
* `terrain` and `terrain_restriction` have no usable identity key, and the plan
  takes both from the target. That is a decision, not a fallback: the Rome at
  War mod's own extra slots (one terrain, one restriction row) are used by none
  of the maps it ships, checked with `tools/probe_scenario.py` against the Naval
  Tutorial and the Julius Caesar campaign — no map references a terrain id above
  111.
* When the plan keeps the mod's civilization line-up, patch content inherited
  from civilizations the mod does not have keeps its `civ` reference, which is
  then out of range. Lifting the Rome at War datamod produces 93 such techs: 73
  the patch added and 20 the mod already shipped. The plan neutralises them
  (`neutralise_foreign_civ_refs` and `neutralise_owned_civ_refs`) the way the
  base game itself writes a technology that exists and carries an effect but
  cannot be researched anywhere — `Spearman (make avail)`, `[SCEN] Move
  Huskarl`, 424 records: `civ = -1` **and** no research location. That leaves
  `verify` with no out-of-range reference at all. `civ = -1` on its own is not
  "no civilization" but *not civ-specific* — the base game's 601 common
  technologies all carry it — so writing it without clearing the research
  location does the opposite of retiring the record: it publishes it. Doing
  that put `Elite Leitis` (750 food, 750 gold) in every civilization's Castle,
  which is what `tools/probe_neutralised_techs.py` documents.
* `civ` is not the only gate either. The current game also hands content to
  civilizations through the node lists in `CivTechTrees/`, so a technology can
  carry `civ = -1` and still belong to only some civilizations: `Heavy Rocket
  Cart` is named by 4 of the game's 62, and by none of the mod's own trees —
  which is why every mod civilization could research it in its Siege Workshop.
  When the plan keeps a mod's civilization line-up, the uplift retires any
  inherited technology that names a building, that no mod tech tree names, and
  that the game does not give to every civilization; and any inherited
  technology whose `civ` index names one of the mod's civilizations, because
  that index belongs to a different civilization in the game. Both rules skip
  records the plan claims, so the mod's own content is never touched. Lifting
  Rome at War retires 10 more technologies this way; `tools/probe_tree_leaks.py`
  is the evidence.
* A mod renames the civilization *in* a vanilla slot, and the game reads a
  civ's name, its tech-tree description and its icon from the slot - so those
  three have to be re-pointed at the mod's own data. The name was already
  handled; the tech-tree description was not, and Rome at War's
  `civilizations.json` does not carry `tech_tree_description_string_id` at all,
  so every civilization showed the text of whichever one held its *index*
  (`tools/probe_civ_display.py`). The uplift now writes the mod's own text onto
  the slot's description id and sets the field on the entry.
* Atlas rows are boxes normalized against a sheet, and the sheet that loads is
  the game's - no mod ships `textures/atlas/*.dds`. Taking the game's rows
  while keeping the mod's sheet size denormalizes every box in that sheet
  against the wrong size, and adding the mod's rows to a game sheet re-lays the
  packing, which breaks every box in it too - the civilization emblems were
  garbage while icons in sheets the mod never extended stayed correct.
  `widgetui.restore_base_layout` therefore copies every sheet the game defines
  **byte-identically** - size, rows, boxes - and adds no artwork of its own: a
  mod row placed anywhere in a game sheet samples an image that belongs to
  something else (resizing the sheet re-lays all of it, and free space is not
  the mod's either). What the companion changes is only *which* name each icon
  id points at: `align_civ_icons` uses the art a civilization declares where the
  game has that row, `repair_icon_values` falls back to the game's entry where
  it has one, and **blanks** an id whose artwork cannot be drawn, so nothing
  renders from a region the game is using.
* `Unit.nothing` (AoE2:DE's `trait_piece`, used for transformable units such as
  swappable ships) is a unit-ID reference where `0` is an unused sentinel; it is
  remapped for non-zero values while leaving `0` and `-1` untouched.
* In AoE2:DE every non-empty civilization copy of a unit slot must agree on
  `Unit.type` (mixing e.g. Gaia EyeCandy `type=10` with playable Building
  `type=80` crashes the Scenario Editor on load). `_place_units` clears leftover
  target records in unclaimed civilizations on partial-civ mod slots, and
  `verify.verify_dat` / `tools/validate_build.py` (`dat/unit-types`) fail if any
  cross-civ `Unit.type` mismatch exists.
* `widgetui` supports both `--materials-mode merged` (full `materials.json` for
  current live builds) and `--materials-mode modded` (additive
  `moddedmaterials.json` delta with no base-game atlas sheets for patches that
  load `moddedmaterials.json`).
* Techs and effects named with placeholders (`New Research`, `Non-Tech`) share
  identity keys. Alignment still places them, but they show up as *inferred* and
  are worth reviewing. Supplying the old base data removes most of this.
* There is no automated in-game test. The evidence is structural — the read-back
  check, `verify` (4,493,922 references on the Rome at War uplift, none out of
  range) and `audit` — plus the user's own in-game checks of civilization
  names, tech trees, civ content, the terrain change and the GUI merge.

## Layout

```
src/aoe2_uplift/
  paths.py            auto-discovery and env overrides for game/mod/ref paths
  spaces.py           ID spaces and how to read/write them
  refs.py             every declared ID reference, plus the audit
  effect_commands.py  effect-command parameter roles
  identity.py         stable identity keys per space
  tolerant_json.py    a JSON reader that accepts what the game accepts, plus a
                      bounded repair for the files that are worse than that
  lineage.py          alignment and old -> new mapping
  plan.py             policies, overrides, plan file
  uplift.py           the apply engine
  jsondata.py         JSON side data, layout conversion, repair, schemas
  resources.py        the mod's non-DAT payload (strings, history)
  atlas.py            custom mod atlas builder (DDS)
  widgetui.py         the GUI merge (`merged` / `modded` modes) and standalone GUI mod
  gfxrepack.py        companion SD/UHD graphics mod repacker & validator
  campaign.py         lossless .aoe2campaign (2.00 / 1.00) unpacker & repacker
  scenario.py         reads .aoe2scenario/.aoe2campaign (terrain evidence)
  scenario_uplift.py  remaps units, triggers, options & terrains in scenarios/campaigns
  triage.py           read-only measurement of candidate mods
  reports.py          where a build's diagnostics go (beside the mod)
  verify.py           structural & cross-civ unit-type checks
  migration.py        held/dropped classification
  reach.py            inbound-reference indexes
  review.py           the author's review page
  cli.py              command line
tools/
  uplift.py           run the CLI from a checkout
  build_ui_companion.py  build just the GUI companion mod
  repack_graphics_mods.py  repack SD + UHD graphics packs with clean widgetui
  triage_mods.py      measure several candidates at once (JSON + table)
  validate_build.py   the publish gate for a built or installed mod
  probe_patch_content.py  what a build lost that the patch it lifted onto has
  install-test-mod.ps1 / update-test-mod.ps1  install, or update in place
  compare_versions.py what actually moved between two patch levels
  vendor/genieutils/  vendored DAT reader/writer
  probe_*.py          the probes that produced the tables above
tests/
```

## Tests

```
py -3.12 -m unittest discover -s tests -t . -v
```

Fast tests use synthetic data. The tests that load real DATs read the installed
game data and take about half a minute; they assert that the alignment engine
recovers every position through insertions and deletions, that a moved entry is
never duplicated, that a rejected collision is reported, and that the tolerated
JSON repair works.

## Extending

* Found an ID-bearing field the tool does not rewrite? Add it to
  `refs.FIELD_REFS` (DAT) or `jsondata.KEY_REFS` (JSON), then run `verify` and
  `audit`.
* Effect command semantics can be re-derived with
  `py -3.12 tools/probe_effect_matrix.py`.
