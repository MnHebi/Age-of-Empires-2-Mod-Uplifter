# Investigation and diagnostic protocol

Use this when troubleshooting uplift regressions. It prevents speculative variant proliferation and makes a small number of game launches informative. This is an evidence contract and preferred workflow—not a ban on better, justified investigative methods.

## 1. Start with the actual symptom and controls

Record reproducible observations **in the user's words**, including what is affected, what is *not* affected, onset, and environment. Establish a GOOD and BAD comparison under as similar a mod list, load order, patch, map, settings and game version as possible. Freeze hashes and relevant packaging/sidecars. Document mismatches instead of pretending structurally different builds are field-by-field interchangeable.

Examples of high-value constraints: “only gold, not other resources”; “all civs from match start”; “berries/boars/herdables absent in random maps, but present in campaigns”; “objects truly absent, not merely invisible.” An explanation must match **all** confirmed parts of the symptom.

## 2. Enumerate mechanisms before constructing theories

Identify the documented or code-supported mechanisms capable of producing the specific observation, including transitive producers/consumers and external/engine paths. For each, record:

| Field | Question |
| --- | --- |
| Mechanism | What operation actually changes or places the observed object/resource? |
| Activation | What entity/event/prerequisite makes it run? Is it reachable at symptom onset? |
| Inputs | Which fields, tables, scripts, and external references control it? |
| Signature | What else would this mechanism change if it were responsible? |
| GOOD/BAD evidence | Which actual input/activation state differs? |
| Coverage | Which mechanisms could this inventory/parser have missed? |

**Do not claim an exhaustive mechanism list unless the inventory covers the actual engine and all relevant configured content.** Static DAT inventory may omit engine-internal behavior or other mod assets. Check effect opcode argument semantics, not just the numerical resemblance of a parameter to a resource ID.

Gold precedent: the original terminal payout was a TC task producing gold, but the distinguishing defect was an automatically applied foreign technology that globally populated the **counter the task reads**, not a change to the task row. The distinct mechanism predicted **gold only**, not +25 to all four resources.

## 3. Trace complete causal paths

Walk from the observed result backward through the consumer and forward from all plausible producers. Establish reachability at symptom onset, scope (one civ vs all), and every relevant dependency. Do not eliminate a record just because a unit is absent on screen if the engine may still process its definition indirectly; equally, do not treat the mere presence of a record as proof that it executes.

For missing RMS objects: distinguish script selection, terrain suitability, object record, placement checks, creation, removal after creation, and rendering. Successful name/ID resolution alone proves none of the downstream stages. Use targeted static traces before requesting a repeated game launch.

## 4. Rank evidence correctly

- **Observed:** measured in supplied files, logs, or game.
- **Equivalent:** fields/references match at an explicitly stated comparison level.
- **Necessary:** removing this component suppresses the observed symptom; it may be a downstream consumer rather than the defect.
- **Sufficient:** controlled introduction reproduces the symptom in a GOOD baseline.
- **Causal root cause:** the changed operation/reference and full mechanism account for the observation, supported by an appropriate controlled test or runtime trace.
- **Hypothesis:** plausible but untested; say what would falsify it.

A removal-from-BAD test alone rarely identifies root cause. A no-op substitution cannot test a hypothesis. A crash in a gameplay diagnostic gives **no answer** about the intended symptom. If conclusions conflict, re-examine the comparison's scope instead of inventing another story.

## 5. Choose the least costly discriminating test

Before generating a diagnostic, write down the exact **question**, predicted observable signatures, what differs, what remains fixed, and what each outcome can establish. Prefer static comparison/activation trace if it can decide the matter; if an in-game test is needed, make it discriminate between remaining possibilities.

Diagnostic discipline:

1. Confirm the baseline/control round-trips through the same path and (when possible) matches the actual BAD/GOOD behavior; use immutable originals and separate scratch outputs.
2. For a GOOD→BAD introduction, change one **coherent semantic difference-set** and keep structural dimensions/references valid. Record every compatibility adaptation; if it changes another domain, the experiment is not single-variable.
3. For a BAD→GOOD removal, record **what is necessary to produce the symptom**, not what the root cause must be.
4. If a difference-set requires multiple interacting pieces, test them as a coherent dependency closure and state that scope. Do not naively mark interacting halves innocent because neither reproduces independently.
5. Verify all relevant read-back/semantic references **relative to the baseline**; do not silently excuse newly introduced errors merely because old ones already exist. Existing baseline anomalies must remain separately reported.
6. Do not install a diagnostic that fails its own declared safety checks. Do not ask the user to start the game until the exact artifact is actually present.

Do not generate endless variants when a trace of the known writer/consumer or an already-established signature would be more decisive. When two causes would predict different resource patterns, check the pattern before another build.

## 6. Report progress as a test contract

Every meaningful update should say, in compact form:

- **Measured:** what was inspected, at what depth (IDs, names, complete fields, resolved identities, runtime), and the exact finding.
- **Not established:** what that finding does *not* prove; remaining blind spots.
- **Next question:** one discriminating objective, not a list of speculative stories.
- **Artifact state:** existing and installed? hash, exact changes, baseline, validation, or explicitly **nothing built yet**.
- **User action, only if needed:** exact mod name and one acceptance test/expected phenotype.

Never announce a diagnostic version as built before it exists and passes its gate. Never claim “fixed” when only an old build's validator passes. Stop requesting user tests if the result would not change the next engineering decision.

## 7. Escalation path when static work stalls

After confirming the known producer/consumer records and their differences, trace actual activation conditions and, where possible, the runtime writer/event. If needed, prepare minimal instrumentation or a controlled engine watchpoint rather than enlarging hypotheses. If runtime tracing is infeasible, describe the limit and choose one controlled test whose possible outcomes actually partition the remaining causal states.

Maintain an evidence log of failed and informative experiments. Preserve corrections prominently (for example, “attribute-command `b` is class, not resource”); otherwise future agents will resurrect disproved interpretations. Historical audit statements may be superseded by newer causal evidence—mark them as such, not silently erase the investigation history.

## 8. Every reported count comes from an enumerated set

A physical-record count must be produced by enumerating the records and
counting them, never by arithmetic over unrelated aggregates. Two totals that
describe different populations (semantic identities against physical
per-civilization records, for instance) cannot be subtracted to yield a third
one.

Observed case: a row-11 population of **724** was quoted for several turns and
drove a multi-step investigation. It was never measured — it was `741` changed
records minus `17` semantic units. The enumerated set is **41** physical
records, and a validator reporting `44` for its source population was correct
all along (41 moved plus 3 legitimate non-movers). The subtraction produced a
plausible large number, which is exactly why the rule is needed.
