# Release validation — `raw-datamod-uplifted` 2026-09-30.40

**Status: candidate, awaiting runtime verification.** Not certified. Two
critical regressions reported from the game (runaway gold, absent random-map
food objects) are addressed in this candidate and neither has been observed
working in a match yet, so gates F and the runtime matrix below are open.

Anything below marked *measured* was run in this workspace; commands and
evidence paths are given. Nothing here asserts a runtime pass.

## 1. Inputs (hashes recorded 2026-09-30)

| Role | Path | sha256 (first 16) | bytes |
| --- | --- | --- | --- |
| RaW source DAT | `…\mods\subscribed\94764_Rome at War Datamod (Official Version)\resources\_common\dat` | `D3056C7E8375E3E7…` | 6 383 697 |
| Old base (Pre-Chronicles) | `<reference-data>\Pre-Chronicles\…\dat` | `1A49247B8599ED7A…` | 5 836 781 |
| Target game DAT | `<AoE2DE>\resources\_common\dat` | `4AA2F0A719E88E5F…` | 12 023 754 |
| Known-good human rebuild (comparison only) | `…\mods\local\RaW data fix\…\dat` | `A1319BE7E0D4CCF6…` | 10 786 067 |
| Candidate output (installed) | `…\mods\local\raw-datamod-uplifted\…\dat` | `C41FE5AB320FB695…` | 8 777 624 |

Build plan `data/out/plan-follow-game.json`; build under repair
`test-mods/raw-datamod-uplift-repair4`; install manifest
`data/out/update-manifest-raw-datamod-uplifted_20260930-40.json`.
The candidate DAT is byte-identical to the build's (measured).

## 2. Gate table

| Gate | Status | What was actually compared | Evidence |
| --- | --- | --- | --- |
| A — RaW ownership | **PARTIAL** | Retirement set (336 technologies) and the 50 RMS object records are listed with their source identity and destination identity. No complete source→output manifest for every RaW-owned record exists. | `test-mods/raw-datamod-uplift-repair4.reports/uplift-report.json`, `migration-report.json` |
| B — Retained game ownership | **PARTIAL** | `dat/patch-content` (6 940 patch entries, 0 moved), `dat/map-objects` (50 RMS ids, 0 not the current patch's record), `side/ids-in-range` (69 630 ids, 0 out of range). Not yet: an exhaustive retained-record resolved-target comparison for every repurposed slot. | `data/out/validation-installed.json` |
| C — Cross-layer chains | **PARTIAL** | Unit→graphic file existence (`dat/art-files`, 14 open notes); resource-291 producer/consumer audit for the gold class. Not: end-to-end chains for every civ/tech/effect. | `data/audit/*` (`gold_*`, `food_units_audit.py`) |
| D — Structural integrity | **PASS** | `dat/verify` 6 062 779 references, 0 out of range, 0 stale self-index; read-back reparse; 43 side-data files readable. | `data/out/validation-installed.json` |
| E — Resource / automatic-tech semantics | **PARTIAL** | `dat/civ-scope` (0 technologies scoped to everyone that the patch scoped to one), `dat/unit-scope` (0), `dat/retired-inert` (0 parked technologies still carrying an effect). Runtime: **PENDING**. | same |
| F — Terrain and placement | **FAIL (open): 17 units** | RMS objects now carry the current patch's complete records, so their restriction/passability vectors are the patch's. For the units that keep a mod record, `tools/translate_restrictions.py` compares each source row against every destination row **by behaviour, by terrain identity, never by row number**. The comparison covers **111 terrain positions** — 103 unique identities plus 8 positions recovered from duplicate identities where both tables hold the same terrain at the same index with the same record. **4 row-covered positions (source terrains 113–116, the unnamed `('', 'g_grs')` slots) could not be compared** and are declared as unresolved comparison coverage, so every equivalence claim is "on the compared coverage", not on the whole row. 32 of 35 rows have a proven equivalent destination row, 3 have none and carry an explicit translation whose **generated row records a policy for all 134 positions** (4 explicit assignments, 130 inherited from the archetype, 0 accepted divergence), 0 rows unresolved. The build does not yet apply any of it, so the gate fails on 17 units — `XPORT` (row 15 → destination row 3) and 16 `SGT*` units (row 32). | `data/out/restriction-translation.json`, `data/out/ownership-manifest.json` |
| G — Legacy / external consumers | **FAIL (open)** | 593 unit ids were relocated; DAT-side consumers were rewritten and the 50 RMS ids verified. **Unresolved: external consumers of moved ids** — the shipped RMS scripts use numeric constants (checked, 50/50 match) but scenarios/campaigns (`Julius Caesar`, `Rome at War Naval Tutorial`) are binary and unparsed, and no migration or compatibility constraint is declared. | `data/audit/rms_constants.py`, `displaced_names.py` |
| H — GFX/GUI integration | **PARTIAL** | Companion files present (4/4), atlases unrelaid (0), 4 898 GUI textures named, 1 acknowledged. 14 unit animations still name art nothing ships (advisory notes). | `data/out/validation-installed.json` |
| I — Reproducibility and coverage | **PARTIAL** | 187 unit tests pass; new gates `dat/unit-scope`, `dat/retired-inert`, `dat/map-objects`; input/output hashes above. Not re-verified: byte-determinism of two builds from identical inputs. | `py -3.12 -m unittest discover -s tests -t .` |

`dat/map-objects` and `dat/retired-inert` are the two gates added for classes
that shipped broken; both fail on the previous build (`data/out/validation-mapobjects-38.txt`
shows the pre-fix state) and pass on this one.

## 3. Runtime matrix — all rows PENDING

No row below has been run. Exact manual contract, one mod set
(`raw-datamod-uplifted 2026-09-30.40` enabled, companion `raw-gui-uplifted`
enabled, other data mods off):

| Surface | Observable outcome required |
| --- | --- |
| Random-map food placement | On at least two random maps, herdables, forage/fruit bushes and boars are **present on the map** (reveal or editor inspection), with correct graphics. |
| Economy onset | Controlled idle start with two different RaW civs: **no spontaneous gold**, correct food/wood/stone/gold pattern. |
| Intended RaW resource interaction | A civ whose bonus uses an overlapping counter (Phoenician Tyrian Dye at its research) still works. |
| Retired foreign content | No Varangian Guard / Mounted Crossbowman / Chariot-style patch unit trainable by RaW civs; no Flemish Militia in a RaW Town Center. |
| Units and graphics | Representative ordinary and RaW-specific units spawn, die and upgrade with correct art. |
| External content | `Julius Caesar` campaign start: scenario loads, no crash, no unit identity drift. |
| GUI companion | Campaign-selection screen and tech-tree civ rows draw correctly in the installed combination. |

## 4. Open items (named, not waived)

1. **Terrain-restriction class (I-06/§4.3).** Analysis done, resolution not
   applied: 17 units outstanding as listed in the Gate F row. The hierarchy is
   *equivalent destination row* (automatic, proven) → *explicit translation*
   (recorded construction) → *accepted divergence* (manual exception only,
   never automatic); the validator fails on `unresolved` or on an uncompared
   row, so no carry-through can pass silently.

   Coverage the comparison does not reach is now stated rather than glossed: 4
   row-covered positions (source terrains 113–116) have a duplicate identity
   that cannot be matched to the target table, and every generated row records
   a policy per position instead of inheriting values silently from the
   archetype row. The gate fails if a duplicate identity is unclassified or a
   generated-row position has no policy, so removing them from the report is
   not a way to pass.

   **Source-side coverage (added after review).** A generated row proves what
   each *target* value is, not that every source behaviour survived, so every
   position a source row covers now carries `mapped_to_target`,
   `demonstrably_irrelevant` or `accepted_divergence`. Measured: 111 positions
   `mapped_to_target`, 6 `demonstrably_irrelevant` for rows 15/3/32
   (source terrains 26, 37 and 113–116 — none of which any shipped map script
   places on: the scripts place on 38 terrain ids, and the decode of the two
   campaign/scenario files is outstanding), and **one `accepted_divergence` in
   every one of the 35 rows: source terrain 117, `'Water, Shallow - Walkable'`**
   — the terrain the *mod itself adds*, which the plan's `terrain: target`
   policy drops, so its behaviour has no destination to be carried into. That
   is a live ownership decision (`INVARIANTS.md` I-04), not a translation
   question, and the gate fails on it until it is justified or the terrain is
   carried.

   Consequently every "equivalent row" claim is stated as equivalence **on the
   compared coverage**, and row 15 → row 3 is not to be described as fully
   equivalent while terrain 117 is unresolved for it.

   **RaW-owned terrains — decision (owner: user, 2026-10-03):** source terrains
   **26 `Ice Navigable`**, **37 `Ice, Beach`** and **117 `Water, Shallow -
   Walkable`** are preserved as **distinct RaW-owned identities**. New
   destination terrain slots are allocated and every consumer is translated.
   A same-named current-game terrain may replace one only after semantic
   equivalence is proven; name or tag similarity is not enough. Terrain 37 is
   campaign-used content and must not be collapsed speculatively.

   Consumer inventory for those three (measured): **0** unit
   `placement_terrain`/`placement_side_terrain` references in the DAT, **0**
   side-data references, and the mod ships no map scripts. The DAT-side
   consumers are the **restriction-vector positions** (35 rows × 3 = 105
   entries, now classified `raw_owned_pending_migration`). External: the
   campaign containers place on source terrain **37**, in their own mod-numbered
   space and in binary form.

   Format constraint found while planning the migration (measured): the
   destination ships 200 terrains but its restriction vectors are **134** long,
   and the file carries a single `terrains_used` count for the whole table
   (`allows_mixed=False`). There are no unclaimed, unnamed slots inside 0–133,
   and 134–199 are unnamed placeholder slots — so wherever the three new
   terrain records are allocated (134–199 or 200+), they fall **outside** every
   restriction vector, and giving them the mod's passability behaviour means
   extending *all* 35 vectors, i.e. a whole-table change. That choice is
   outstanding before the migration can be implemented.
2. **External consumers of the 593 relocated unit ids (I-07/Gate G).** Either a
   migration for scenarios/campaigns or an explicit compatibility constraint.
3. **Ownership classification (§3).** Produced for every space by
   `tools/classify_ownership.py` → `data/out/ownership-manifest.json`
   (2 522 unit records: 1 `inherited_game_record`, 1 012
   `modified_game_record`, 923 `ambiguous`, 586 `raw_owned`; the same for
   graphics, sounds, technologies, effects, terrains and civilizations). It
   records source/base/game ids, fields compared, the candidate RaW delta per
   field, the policy and the evidence. **The transformation that acts on it is
   not implemented and `.40` does not carry it**; the `.40` RMS modernization
   stands as its first, narrower application.

   Two limits the manifest states itself: the supplied base is the same format
   generation as the mod but not provably the same *revision*, so a field is
   counted against the mod only when its value is neither the base's nor the
   target's; and a difference in a field the target does not have at all is
   recorded `ambiguous` rather than `modified`, because structure cannot be
   settled from that base. That is why `SHEEPG`, the cows, `TURKYG` and
   `LLAMAG` classify `ambiguous` (their extra task rows exist in neither
   counterpart) while the forage bushes, deer, zebra, gazelle, stone and relic
   classify `modified_game_record`.
4. **Gate A/B completeness.** A full source→output semantic manifest for every
   retained record.

## 5. Decision

Shared as a **candidate for testing**, with the unsupported/unverified surfaces
above stated. It is not a certified release; certification waits on the runtime
matrix and on open items 1–3.

## 6. 3b (terrain identity migration) — narrow candidate built, not installed, not runtime-verified

**Candidate:** `test-mods/raw-datamod-uplift-3b` (DAT 8 777 728 bytes, `apply`
verification clean, "content kept: every entry of the compared data set is
there"). Narrowed to **semantic source-row scope** — `--restriction-rows 15,32`
— so the algorithm carries no unit names. Certified against the `.40` build as
the no-3b control with the same frozen inputs and plan:

```
PASS  raw terrains at 134/135/136        Ice Navigable / Ice, Beach / Water, Shallow - Walkable
PASS  terrain cardinality 200
PASS  restriction vector length 134
PASS  XPORT -> destination restriction 3
PASS  every moved source-row-32 reference -> generated row
      700 per-civ records started on row 32: 630 moved to 54, 70 left
PASS  generated row matches its manifest construction (4 overrides, rest = archetype row 21)
PASS  pointer runs match the table (55/55/55)
PASS  only 15->3 and 32->generated changed
PASS  only terrain slots 134-136 changed
PASS  no unit differs beyond terrain_restriction
```

**Gate F status — open by design:** *3b scoped restriction migration complete:
source row 15→3 and source row 32→generated row are resolved; RaW terrain
identities are migrated to 134–136. Gate F remains open for the independently
deferred row 11→8 class and for restriction-vector behavior of terrains 134–136
pending 3a.*

**Residual, stated not glossed:** the 70 records left on row 32 are classified
patch-owned by the transformer's skip rule; confirming that classification needs
the target DAT and is the next verification step. The validator's own Gate F
check still walks civilization 0 only, which is why the wide-scope run
under-reported its delta; fixing that is part of the next step.

**Preserved as a diagnostic artifact:** `test-mods/diag-3b-wide-scope` — the
uncertified wider candidate that established the generic translation pass finds
`11→8`, and exposed the civ-0-only validator bug. The `11→8` class (724 per-civ
records) becomes its own candidate **3c**, with a census of which semantic
object classes those records belong to, before **3a** lengthens every
restriction vector.

## 6b. Earlier state of this section (kept as history)

Policy agreed 2026-10-03 and implemented in the pipeline, but **no 3b candidate
exists** and none is announced:

- `uplift.carry_raw_owned_terrains` appends every mod-added terrain (identity
  absent from the destination table) to new destination slots and records the
  source→destination map; nothing is collapsed onto a same-named destination
  terrain, and nothing is deleted for being unused. Recorded in
  `raw_owned_terrains_carried`.
- `uplift.resolve_restriction_references` re-points the units that kept a mod
  record at the resolved restriction row, and generates the translated row for
  source row 32 (archetype row 21 + its 4 recorded overrides). Recorded in
  `restriction_references_resolved`. Wired through
  `apply --restriction-translation <manifest>`.
- The DE writer asserts the restriction table's two pointer runs
  (`float_ptr_terrain_tables`, `terrain_pass_graphic_pointers`) stay the same
  length as the table, so appending a row appends to both. That was the first
  build attempt's failure and is fixed.

**Blocker:** the second build attempt ran for 13+ minutes of CPU with no output
and was killed; the cost is somewhere in the new work and is not yet located.
Until it is timed and fixed, `apply --restriction-translation` is not usable and
the 3b candidate cannot be built or verified. The repo therefore holds the
implementation plus this known performance defect, and the terrain-identity
and restriction-reference changes are **unverified**.

Also outstanding for 3b: Gate G's two-class split
(`active_external_consumer` vs `legacy_external_consumer_pending_rebuild`) and
the restriction-position class rename to `mapped_identity_behavior_pending`.
