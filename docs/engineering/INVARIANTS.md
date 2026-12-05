# Engineering invariants

These are **outcome constraints**, not a prescribed implementation architecture. Apply them to every relevant transformation and validator. If one cannot be satisfied with available evidence, produce a named unresolved item rather than silently guessing.

## I-01 — References preserve meaning

Every migrated or retained reference must resolve in the output to the **intended semantic target**, or have an explicitly documented, tested translation/retirement rule. The source namespace is part of identity: `(origin, record kind, source ID, disambiguating context)`, not a bare integer or name.

The rule covers units (including per-civ copies), civilizations, unit headers, graphics/deltas, sounds, technology prerequisites, research/train locations, effects and command arguments, tasks, death/successor/projectile/annex units, resources, strings, terrains/restrictions, and external metadata. Track ambiguous same-name records using ownership, civ, effects, role, location, and related references. An in-range foreign object is **a broken reference**, not a passing check.

## I-02 — Table changes trigger dependent-reference review

Replacing/merging/reindexing a table invalidates the assumed meaning of **every old reference into that table**, even where the integer does not change. Maintain an explicit source→destination mapping, or prove that unchanged references have equivalent meaning. Check the full consumer graph, including **retained current-game content**, not just RaW-owned entries.

Example failure class: a patch unit kept graphic ID `1154`, but a different graphic occupied that ID in the merged output. Byte-equality of the patch unit did not preserve its visual behavior. The same applies to patch effects and techs referring into repurposed unit/civ slots.

## I-03 — Data interpretation is version- and context-specific

Verify the destination engine's meaning of sentinels, enums/opcodes, flags, counts, lookup spaces, and cross-version field layout. Keep a table of established mappings and cite the evidence (known engine behavior, parser/format sources, native-game records, controlled runtime tests). An identical record can behave differently when surrounding data changes.

Known regression: `Tech.civ = -1` is **global**, not “retired.” Changing the scope of an automatically granted, repeatable foreign bonus can make it apply to every RaW civ even if research locations are removed. `civ = 0` (Gaia) may be used for retirement only for the technology class and engine/version for which non-player activation has been established; do not extrapolate to unrelated record types. Do not treat `-1` in attribute/effect fields as a safe deletion sentinel without checking opcode semantics.

## I-04 — Preserve both ownership domains deliberately

Protect (a) intentional RaW behavior and (b) current-game records/features that are explicitly retained. Classify each output record as `raw-owned`, `current-game-owned`, `inherited-modified`, `generated/translated`, or `retired`. Resolve overlapping slots with an explicit policy: relocate and rewrite all consumers, replace with an accepted semantic equivalent, or retire coherently. **Never** permit accidental cross-ownership remaps.

An old RaW record matching the *name* of an ordinary base-game object is not necessarily an intentional mod. Distinguish authored modifications from obsolescent copies by comparing the contemporary base, mod source, current game, and documented behavior. Disputed ownership must be reviewed, not guessed.

## I-05 — Full semantic dependencies matter

Preserve intended **behavioral chains**, not merely leaf record bytes. Examples:

- Civ/tech ownership → automatic or researched grant → effect → resource counter → task reading that counter → player resource.
- RMS constant → object ID → per-civ/Gaia unit record → valid terrain restriction/passability → spawn and graphics.
- Unit → target/death/upgrade/projectile object → resulting graphics/tasks/effects.

Known gold regression: a patch bonus wrote **resource 291** globally; RaW's Town Center used that same counter as input for a gold-only payout. Neither the Town Center task nor resource-index bounds was wrong in isolation. Cross-component reachability was wrong. Test both **producers and consumers** of repurposed resource IDs. A command affecting several resources does not explain a verified *gold-only* symptom without further evidence.

## I-06 — Terrain and placement preserve function

When inheriting current-game terrain/restriction tables, do not keep legacy `Unit.terrain_restriction` IDs by position unless equivalence is proven. Compare the actual passability/buildability/damage vectors for affected terrain types and intended unit role. Check **all relevant units**, including RMS-placed food/scenery, building foundations and ordinary RaW units; report intentional differences separately.

A matching ID and present graphics do not prove that the RMS placer can instantiate a boar, bush, or herdable. Where the game behavior is accessible, include focused runtime generation checks. Absence in random maps with presence in scenarios is evidence about the execution path, **not proof of terrain restrictions alone**.

## I-07 — Preserve external consumer consistency

A DAT ID migration includes consumers in RMS, scenarios/campaigns, `CivTechTrees`/`civilizations` and other sidecars, `unitlines.json`, GUI/resources, and other supported mods. Generate a manifest for changed IDs and account for external references or declare the dependency unsupported/blocked. Do not claim an unchanged external file remains correct merely because it still parses. Binary campaign references require a verified migration method or an explicit compatibility constraint.

## I-08 — No functionality disappears silently

A safe uplift is not “delete everything that misbehaves.” Preserve intended civ bonuses, resource paths, gameplay roles, graphics, and mod-specific mechanics unless explicitly retired with rationale and verification. When current-game and RaW semantics conflict, specify policy and expected player-visible behavior. Exceptions require a named reviewer/decision or a documented preexisting contract; unreviewed exceptions are a failed gate.

## I-09 — Claims match evidence

Use these terms precisely:

- **Structural pass:** references parse, serialize, and are in range.
- **Semantic pass:** resolved targets and pertinent field meanings match the intended identity/policy.
- **Runtime pass:** representative behavior was actually observed in the running game or a validated equivalent harness.
- **Causal proof:** a minimal change reproduces and/or removes the relevant behavior with a controlled comparison; distinguish necessity from sufficiency.

Do not infer a runtime pass from a semantic pass. If a validator checked only IDs, say “ID-only.” If record fields were compared but activation/reachability was not, say so.

## I-10 — Reproducibility and honest exceptions

Record hashes of pristine sources, old base, current game, known-good comparative build, candidate output, and relevant sidecars. Generated outputs must be reproducible from documented inputs and process; modify source transformations, not postprocess failures away by hand.

Each tolerated divergence must include: owner; exact source and destination entities/fields; semantic impact; why required; applicable automated check; and (where behavior-sensitive) runtime check. Do not allow “accepted divergence” to become a generic escape hatch.

## I-11 — Table cardinality is a format property, not a writer convenience

Never infer that an array is extensible from the writer alone. Establish whether
the **reader** consumes a length from the file or a fixed compile-time
cardinality, and whether the writer emits a length at all. Appending to a table
the reader sizes from a constant does not merely fail to round-trip: every field
after it shifts, and a shifted 32-bit value read as an array length can turn a
parse into an unbounded allocation. Confirmed case: the terrain table
(`TerrainBlock`) is read with `TERRAIN_COUNT = 200` and written with no length
prefix, so appending three ordinary terrain records made a re-read run for
13+ minutes (the writer's own save stayed at 4.6 s, which is what made the
failure look like a serialization problem rather than a read-side one).

Method that found it, and that these invariants require for similar symptoms:
time save and re-read **separately**, capture a structural fingerprint
(record counts, counts written into the header, pointer-run lengths, block
bytes) either side of the change, and only then read the code on the side that
is actually slow.

Second confirmed case, found by reading the reader before touching anything:
the **restriction vectors**. `DatFile.from_bytes` reads one global
`terrains_used` count and passes it to every row
(`read_class_array_with_param(TerrainRestriction, size, terrains_used_1)`), so
the reader sizes every row from that single number; the writer derives it from
**row 0** (`len(self.terrain_restrictions[0].passable_buildable_dmg_multiplier)`).
A row shorter or longer than row 0 therefore desynchronises the whole file, and
the only safe shape is "every row the same length". Measured: the RaW source has
35 rows of 118 positions, the destination 54 rows of 134 - each internally
uniform, which is why both parse. Extending coverage to the three RaW terrains
at 134-136 (3a) therefore means **all** rows - including the rows the patch owns
and the generated ones - must end up 137 positions long, with
`terrain_pass_graphics` widened in step.

## I-12 — RaW-owned terrains occupy the earliest unclaimed slots beyond coverage

A terrain Rome at War adds is preserved as its own identity: never collapsed
onto a same-named destination terrain without proven semantic equivalence, and
never deleted for being currently unused by decoded content. It takes the
**earliest contiguous unclaimed destination terrain slot immediately beyond the
current restriction-vector coverage** — for the current destination table,
source terrains 26, 37 and 117 take 134, 135 and 136 in source order. Slots
further into the placeholder run would force a later vector extension to cover
positions nobody needs.

Slot allocation is guarded, not assumed: a slot is usable only while it carries
no identity of its own (unnamed, no overlay mask, `slp == -1`, no terrain unit),
the search moves forward if a future game version occupies it, and the
allocation fails rather than overwriting if none is left.

## I-13 — Provenance is generated, not inferred

When a migration changes identity spaces, validators must consume the
**provenance the transformation recorded**, never reconstruct it from the
finished output. Destination names, IDs, types and even resolved semantic
identities are all potentially many-to-one or collision-prone after an uplift,
and a plausible identifier mistaken for identity is this project's central
failure mode.

The authoritative relationship is the one the placement phase used:

```
source civ / unit record
    -> ownership decision (raw | target | generated)
    -> destination civ / unit record
```

So the build must emit it as a first-class artifact — at minimum, per physical
destination record: source civilization and unit id, destination civilization
and unit id, owner, the source record's `terrain_restriction`, the target's
original restriction when the record is target-owned, and the placement or
rewrite reason. Validators may use `(name, type)` for human-readable annotation
only.

Consequence for validation: **`missing_provenance` is a failure**, not a reason
to try another heuristic. Every physical record the uplift emits has a
provenance entry or the build is reporting something it cannot account for.
Observed case: a Gate F that reconstructed provenance by `(name, type)` reported
45 patch-owned records on source restriction row 11 where the transformation's
own test counted 724 RaW-owned records that the wide diagnostic moved to row 8 -
a defect the three-way differential (control, narrow candidate, wide candidate)
exposed.

## I-14 — Equality is not ownership

Byte equality, field equality, matching names, matching IDs and semantic
equivalence must never determine which lineage owns a record. Ownership is a
fact about **which transformation decision produced the record**, and it comes
exclusively from recorded provenance.

Fixture: `SHEEPG` is RaW-owned for every civilization in the build, yet one
civilization's record is byte-identical to the current game's. The restriction
translator used to decide ownership with `theirs == unit`, so that record was
treated as the target's and skipped — a plausible-looking optimisation that
silently changed the meaning of ownership. It now consumes the placement's
recorded decision and contains no equality test in that path at all.

Consequence: any code path that has to tell a RaW record from a target record
must be handed provenance. If it is handed two records and asked to compare
them, the design is wrong.

**Correction (2026-10-04).** An earlier report attributed 108 physical
reference differences between the historical (equality-based) wide artifact and
the current-policy one to this invariant. That was wrong, and the arithmetic
never supported it: the 108 were **105 destination-slot ownership lookup errors
(`(civ, unit.id)` read where the provenance is keyed by destination slot) plus 3
stale provenance records overwritten by map-object adoption** (see I-15). I-14
remains a valid invariant - ownership is still never decided by comparing
records - but it produced **no net semantic divergence** in the corrected
finished artifact: once the slot key and the final-provenance ordering were
fixed, the current-policy wide DAT is byte-identical (compressed and
uncompressed) to the historical wide DAT. Two different ownership-decision
implementations converged on the same game data.

## I-15 — Provenance follows mutations through the complete pipeline

Any transformation that replaces, adopts, synthesizes, drops or materially
changes the ownership of a record must update provenance **at the same
operation**. Provenance captured earlier in the pipeline is not final
provenance: a validator consumes `unit_ownership` to describe the artifact it is
holding, so an entry that predates a later mutation describes a record the
artifact no longer contains.

So ownership state is state, not output. It carries two facts:

```
placement_owner        what the placement decided (lineage)
final_owner            what the finished artifact holds, plus the reason
final_owner_reason     e.g. map_object_adoption
```

Both are kept, because a slot that looks target-owned but was mapped from a
source record is otherwise unexplainable six months later.

Observed case: `_place_units` recorded 13 slots as RaW-owned, then
`_adopt_map_object_records` deliberately replaced 43 physical records in them
with the current patch's (the objects the random-map scripts place *by number*),
and the report still said `raw`. Gate F therefore counted 43 records as
outstanding translation work whose built row was already the patch's. Preserved
as a fixture: `replica-wide-current-fixed` before the fix, `HORSW` slot 884 for
all 35 civilizations plus eight single-civilization huntables.
