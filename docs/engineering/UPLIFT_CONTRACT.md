# Uplift contract: DAT, graphics, and external consumers

This contract defines **what a correct uplift must preserve**. It deliberately does not mandate a particular remapping algorithm, library, or agent workflow. See `INVARIANTS.md` for universal requirements and `RELEASE_REQUIREMENTS.md` for acceptance gates.

## 1. Inputs and provenance

Freeze and record exact hashes/versions of all applicable inputs before a release build:

- Original Rome at War DAT and graphics/GUI sources, plus the contemporary base game that RaW was authored against.
- Current target AoE2 game DAT and graphics, the exact intended game patch/version.
- Relevant sidecar data (`CivTechTrees`, `unitlines.json`, `civilizations.json`, GUI materials/textures, RMS and other external consumers), including load order/overrides.
- Optional known-working human rebuild and older uplifts for **comparison only**. A rebuild with different civ/unit/effect counts is not a universal canonical field-level oracle.

Keep input artifacts immutable. Record which source supplies each output record/field and which exceptions intentionally change it. Avoid positional comparisons between differently shaped datasets without a proven identity correspondence.

## 2. Build an authoritative identity/ownership plan

For every referenced domain, the placement plan must represent at least:

`source origin → source ID + unambiguous semantic identity → output ID → output semantic identity → policy`

Policies: `preserve`, `inherit-current`, `translate`, `relocate`, `retire`, or `explicit-approved-divergence`. Record disambiguating data when names repeat (civ, location, effect, tasks, graphics, ancestry/upgrade chain). All rewrites must receive the reference's **source namespace**, not merely the numeric ID.

The plan must address both directions of collision:

- Old RaW object IDs now occupied by current-game content: move RaW object **and all its consumers**, or adopt a documented compatible preservation policy.
- Current-game objects whose slots RaW repurposes: update or neutralise every **retained** current-game reference that would otherwise resolve to the wrong object.

An unchanged integer with a changed target is an error unless there is an explicitly reviewed translation. “Patch record byte-identical” does not establish “patch behavior preserved.”

## 3. Classify ordinary game objects vs authored RaW changes

For objects with matching semantic identities in old RaW and the target game—especially RMS wildlife, herdables, forage bushes, mines, scenery, relics, and common buildings—compare:

1. the old contemporary base record;
2. RaW's source record;
3. the target game's record;
4. documented or empirically verified intentional RaW changes.

Prefer the target game's complete record for merely inherited, unmodified **game-owned** objects. For intentionally modified objects, start from the current-compatible representation when feasible and reapply only the mod's justified changes. Preserve RaW-exclusive objects and their behavior through explicit translation.

Do not equate “RaW differs from its old base” with “every difference is intentional”—it may be compatibility debris. Equally, do not equate “RMS refers to this ID” with “safe to replace it wholesale”: map scripts can intentionally target RaW-specific variants. Produce a machine-readable classification with evidence and named exceptions. If policy is uncertain, report and isolate the object rather than silently inheriting a different record.

## 4. Rewrite semantics, not just IDs

### 4.1 Units, tasks, upgrades, and resources

Revalidate all nested unit references, including per-civ copies, death/successor targets, transformations, projectiles, construction/stack/annex/pile units, task target units/graphics/sounds, resource storage and costs. Preserve destination-format task semantics; byte-equal legacy rows are not sufficient when surrounding resource counters/techs changed.

Build producer/consumer links for overlapping numeric resource IDs and verify that every active writer/reader has an intended relationship. Example from the gold regression: the old RaW TC uses resource counter **291** to pay **gold**; an inherited foreign bonus wrote to the target game's different resource 291. A globally activated producer turned an intended RaW mechanic into runaway gold. Guard **cross-namespace resource counter collisions**, not only direct `resource_out = 3` rows.

### 4.2 Technology, effect, civilization ownership

Distinguish source-local and destination/global technologies. Verify all `Tech.civ` assignments by **civ identity**, including valid but repurposed indices. Treat automatic/zero-cost, prerequisite-free, location-less, repeatable techs as potentially **reachable** even when there is no manual research button.

A foreign tech being retired must not gain playable/global reachability through the retirement operation. `-1` is global for `Tech.civ`; removing research locations alone is not retirement. The project's documented solution parks appropriate foreign techs on an unplayable owner only where the specific engine behavior is verified. Add checks for effect reachability through team bonuses, civ trees, prerequisites, and automatic grants.

An intentional source-global technology may remain global after a semantic check; do not ban all `civ=-1` entries. Validate effect argument meanings by command **type**; `b=3` in an attribute command is not automatically resource 3. Preserve legitimate authored civ bonuses when retiring incompatible current-game mechanics.

### 4.3 Terrain and restriction tables

When the target terrain/restriction table is selected, compare each affected source restriction's actual terrain passability/buildability/damage behavior against target candidates. Store an explicit remap or a verified same-ID equivalence; unresolved semantic mismatches fail validation. **All relevant units** must be covered, not only a small sample of wildlife.

For RMS-placed objects, also check their appropriate per-civ/Gaia availability and placement constraints against terrain types maps actually request. Successful object lookup, art resolution, and valid restriction indices are each necessary but not sufficient.

### 4.4 Graphics, sounds, strings, and GUI

Follow complete unit→graphics/sound relationships, including nested deltas, damage frames, animation/attack/death/projectile dependencies, icons and assets. A record's graphic number must resolve to the intended *image/animation*, not merely to an existing slot. Inherited GUI assets must point to real destination files with compatible formats; do not copy old `.png` names if the destination ships `.dds` without providing an actual compatible asset. Check material/texture references and atlas metadata together.

String/key-value references require identity/text-aware resolution where IDs were renumbered. Same numeric ID may now label another civilization or unit.

## 5. Account for consumers outside the DAT

Collect and classify external references before relocating any ID: RMS constants/custom files, unit lines, tech-tree and civ sidecars, scripts, standalone scenarios/campaign containers, companion graphics and GUI metadata. Update supported consumers using the **same authoritative placement plan**, or explicitly preserve the necessary legacy identity.

A binary scenario that cannot be parsed/migrated is an **unresolved compatibility dependency**, not a reason to claim the new DAT works with that scenario. Do not patch unknown binary offsets. If the game's own RMS uses fixed unit IDs, prove the output units at those IDs have compatible records and placement behavior. Avoid conflating the presence of a unit in a campaign with random-map-generation behavior.

## 6. Required transformation workflow

1. **Inventory:** freeze sources; enumerate record kinds, sidecars, conflicts, and ownership/identity ambiguities.
2. **Plan:** produce per-namespace placements, conflict resolutions, intentional mod overrides and accepted retirements; flag unresolved collisions before mutation.
3. **Transform:** apply rules using provenance-aware traversal, not global numeric substitution. Keep a change manifest for every affected owner and field.
4. **Self-check:** structural read-back, identity mapping, reference semantics, cross-format fields, cross-layer reachability, external consumers and resource counter collisions.
5. **Regenerate cleanly:** use frozen inputs in a new directory; do not repair generated artifacts by hand.
6. **Certify:** run applicable automated gates and representative runtime verification from `RELEASE_REQUIREMENTS.md`. Preserve hashes and the manifest.

Prefer automated failure over silent defaulting. A transformation may produce an **unresolved** report instead of output when ownership or destination semantics cannot be established.

## 7. Output evidence contract

Each release candidate should ship or reference an auditable machine-readable manifest including:

- Input hashes/versions and output hashes; source ownership of each transformed record.
- Every remapped reference: old source identity/ID, new target identity/ID, rule and status.
- Every intentional replacement/retirement with scope, effect/reachability check and rationale.
- Unresolved/accepted divergences, with field-level evidence and relevant test IDs.
- Checks actually run, failures, outstanding **user-performed runtime** checks, and environment/load-order assumptions.

A zero-error summary is meaningful only if the inventory of checked domains and coverage is explicit. Newly discovered defect classes must become general regression tests in the pipeline before release.
