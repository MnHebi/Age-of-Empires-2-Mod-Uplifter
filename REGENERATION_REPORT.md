# Regeneration report — 2026-09-30.40

Companion to `RELEASE_VALIDATION.md` (gate statuses, runtime matrix, open
items). This file records what the pipeline did to produce this candidate.

## 1. Inputs and invocation

Inputs and hashes are listed in `RELEASE_VALIDATION.md` §1. The candidate was
generated from frozen inputs with:

```
py -3.12 tools/uplift.py apply <RaW source dat> <game dat> \
    --based-on <Pre-Chronicles dat> --plan data/out/plan-follow-game.json \
    -o test-mods/raw-datamod-uplift-repair4 --no-ui-layer --force \
    --mod-title raw-datamod-uplifted --mod-version 2026-09-30.40 \
    --report-out test-mods/raw-datamod-uplift-repair4.reports
```

Output: `test-mods/raw-datamod-uplift-repair4` (129 files), reports beside it.
Installed with `tools/update-test-mod.ps1` into
`…\mods\local\raw-datamod-uplifted`, which updated 2 files (DAT, `info.json`)
and removed none.

## 2. Transformations the candidate makes

| Transformation | Scale | Manifest |
| --- | --- | --- |
| Reference rewrite (DAT) | 87 600+ rewritten references | `uplift-report.json: remapped_refs` |
| Entry relocation off patch-introduced slots | 593 units, 3 236 graphics, 238 effects, 378 technologies | `outcomes.*.displaced`, `migration-report.json` |
| Foreign technology retirement (park on an unplayable owner **and** point the record at an effect that carries no commands) | 336 technologies | `civ_refs_neutralised` |
| RMS map objects taken from the current patch | 50 ids | `map_objects_modernised` (field added to the report in this revision; the `.40` build predates the field, the change set is reproduced by `data/audit/food_units_audit.py`) |
| Undrawable animation slots blanked | sheep second idle + 3 hero records | `animations_cleared` |
| Missing sprite re-pointed | Hippeus walk/decay/death | `sprites_repointed` |
| Worker gather rows inherited from the patch | 980 rows over 6 unit ids | `worker_tasks_inherited` |

## 3. What changed in the pipeline for this candidate

Each item below is a rule change, not a hand-edit of the output:

1. `_place_space` now rewrites references in entries held at their own index,
   not only in entries it placed. Before this, a mod technology the lineage
   could not place kept its old `effect_id` and ran whatever the patch left in
   that slot (66 of 1 358 technologies did).
2. `_neutralise_foreign_civ_refs` reads the units a technology's effect turns
   on, so patch "make avail" records that carry no research location are
   covered; it also points every retired record at an empty effect, because
   parking `civ` alone does not stop the engine running it.
3. `_adopt_map_object_records` takes the current patch's record for the ids the
   shipped random-map scripts place (`map_object_ids`, read from
   `resources/_common/drs/gamedata_x2`).

## 4. Verification actually performed

| Check | Result |
| --- | --- |
| `apply` self-check | `verification ok`, `content kept: every entry of the compared data set is there` |
| Installed read-back | candidate DAT byte-identical to the build's |
| Release gate on the installed pair | 29 checks: 18 pass, 11 note, **0 fail** (two gates in the table are open on *coverage*, not on the check itself) |
| Unit tests | 187 tests, OK |
| Whole-record comparison of the 50 RMS ids against the current patch | 0 differing fields (`data/audit/food_units_audit.py`) |

## 5. Reproducibility

The candidate was produced by `tools/uplift.py apply` from the inputs above; no
generated file was edited by hand. Byte-determinism across two builds from
identical inputs has **not** been re-verified for this revision.

## 6. Known divergences carried (owner: aoe2-uplift)

| Divergence | Where | Why | Check |
| --- | --- | --- | --- |
| 14 unit animation slots name art nothing ships | `dat/art-files` notes | the game's own records name it too; advisory, not decidable without the engine's packed art index | `dat/art-files` |
| 3 159 string ids resolve to nothing | `dat/strings/absolute` note | mostly ids the game's own data leaves dead | `dat/strings` |
| `RedBullWololoElReinadoIcon` texture absent | companion | declared by RaW, shipped by nobody, referenced by nothing | `gui/texture-files/acknowledged` |

## 7. Ownership classification (input to the next candidate, not in `.40`)

`tools/classify_ownership.py <base> <source> <target>` emits
`data/out/ownership-manifest.json`: one entry per source record of every space
with a cross-version identity (`unit`, `graphic`, `sound`, `tech`, `effect`,
`terrain`, `civ`), carrying source/base/target ids, the fields compared, the
per-field candidate delta, a classification
(`inherited_game_record` / `modified_game_record` / `raw_owned` / `ambiguous`),
the destination policy and the evidence. It also emits the Gate F worklist of
units whose `terrain_restriction` still needs semantic translation.

`unit_header` is not classified: its identity key is its own position, so there
is nothing to match across data sets. The supplied base is the same format
generation as the mod but not provably the same revision, which the manifest
states and which is why a structural difference is `ambiguous`, not
`modified`.
